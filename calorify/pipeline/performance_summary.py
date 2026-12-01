"""
Performance Summary Generation — produces a contextual post-workout
summary capturing what happened, how it compared, and why.

Runs after Flow 4 (Memory Update) for workout conversations.
Reads today's extracted TrainingEvent, historical similar sessions,
pre-workout context, and user comments from the transcript.

Stores the result on the Conversation document as `performance_summary`.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from calorify.app.conversation.schema import Conversation
from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.post_conversation.performance_summary import (
    PerformanceSummaryResponse,
    build_performance_summary_prompt,
)

logger = logging.getLogger(__name__)


def generate_performance_summary(
    conversation: Conversation,
    event_result: Any,
    db: Any,
) -> Optional[str]:
    """Generate a contextual performance summary for a workout session.

    Args:
        conversation: The completed Conversation document.
        event_result: Results from Flow 1 (EventStorageResult).
        db: MongoDB database connection.

    Returns:
        The summary text if generated, None otherwise.
    """
    started_at = time.time()
    user_id = conversation.user_id

    try:
        # ----- Fetch today's training events -----
        today_training = []
        if event_result and event_result.event_ids:
            for eid in event_result.event_ids:
                from bson import ObjectId
                oid = ObjectId(eid) if ObjectId.is_valid(eid) else eid
                doc = db["TrainingEvent"].find_one({"_id": oid})
                if doc:
                    today_training.append(doc)

        if not today_training:
            # Check if training module had events
            if event_result and "training" in (event_result.modules_with_events or []):
                # Try fetching by conversation_id
                today_training = list(db["TrainingEvent"].find(
                    {"conversation_id": str(conversation.id)},
                ))

        if not today_training:
            logger.info(
                "[PERF-SUMMARY] No training events for conversation %s, skipping",
                conversation.id,
            )
            return None

        # ----- Fetch historical similar sessions -----
        # Determine what type of session this was
        session_type = None
        for event in today_training:
            name = event.get("training_name", "")
            training_type = event.get("training_type", "")
            if name:
                session_type = name
                break
            if training_type:
                session_type = training_type

        historical = []
        # 30-day historical window anchored on the user's local today.
        from calorify.core.utils import user_local_day_bounds

        today_start, _ = user_local_day_bounds(user_id, db)
        cutoff = today_start - timedelta(days=30)

        if session_type:
            # Try to find sessions with similar name
            historical = list(db["TrainingEvent"].find(
                {
                    "user_id": user_id,
                    "event_date": {"$gte": cutoff},
                    "conversation_id": {"$ne": str(conversation.id)},
                    "$or": [
                        {"training_name": {"$regex": session_type, "$options": "i"}},
                        {"training_type": session_type},
                    ],
                },
                sort=[("event_date", -1)],
                limit=5,
            ))

        if not historical:
            # Fallback: just get recent training events
            historical = list(db["TrainingEvent"].find(
                {
                    "user_id": user_id,
                    "event_date": {"$gte": cutoff},
                    "conversation_id": {"$ne": str(conversation.id)},
                },
                sort=[("event_date", -1)],
                limit=5,
            ))

        # ----- Fetch pre-workout context -----
        pre_workout = {}

        # Today's sleep
        today_start = (conversation.started_at or datetime.now(timezone.utc)).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        sleep_event = db["SleepEvent"].find_one(
            {"user_id": user_id, "event_date": {"$gte": today_start}},
            sort=[("event_date", -1)],
        )
        if sleep_event:
            pre_workout["sleep"] = {
                "duration": sleep_event.get("duration_hours"),
                "quality": sleep_event.get("sleep_quality"),
            }

        # Today's energy
        energy_event = db["EnergyEvent"].find_one(
            {"user_id": user_id, "event_date": {"$gte": today_start}},
            sort=[("event_date", -1)],
        )
        if energy_event:
            pre_workout["energy"] = f"{energy_event.get('energy_level', '?')}/10"

        # Today's soreness
        recovery_event = db["RecoveryCheckin"].find_one(
            {"user_id": user_id, "event_date": {"$gte": today_start}},
            sort=[("event_date", -1)],
        )
        if recovery_event:
            areas = recovery_event.get("soreness_areas", [])
            if areas:
                area_strs = [
                    f"{a.get('body_part', '?')}: {a.get('severity', '?')}/10"
                    for a in areas
                ]
                pre_workout["soreness"] = ", ".join(area_strs)

        # Today's stress
        mental_event = db["MentalStateEvent"].find_one(
            {"user_id": user_id, "event_date": {"$gte": today_start}},
            sort=[("event_date", -1)],
        )
        if mental_event and mental_event.get("stress_level"):
            pre_workout["stress"] = f"{mental_event['stress_level']}/10"

        # ----- Extract user comments from transcript -----
        user_comments = _extract_user_comments(conversation)

        # ----- Get workout state text -----
        workout_state_text = None
        conv_doc = db["Conversation"].find_one(
            {"_id": conversation.id},
            {"workout_state_text": 1},
        )
        if conv_doc:
            workout_state_text = conv_doc.get("workout_state_text")

        # ----- Get training templates -----
        training_memory = db["TrainingMemory"].find_one(
            {"user_id": user_id},
            {"templates": 1},
        )
        training_templates = None
        if training_memory:
            training_templates = training_memory.get("templates")

        # ----- LLM call -----
        logger.info(
            "[PERF-SUMMARY] Generating summary for conversation %s "
            "(%d training events, %d historical)",
            conversation.id, len(today_training), len(historical),
        )

        t0 = time.time()
        llm = get_llm_provider("openai")

        messages, response_model = build_performance_summary_prompt(
            today_training_events=today_training,
            historical_similar_sessions=historical,
            pre_workout_context=pre_workout,
            user_comments_during_workout=user_comments,
            workout_state_text=workout_state_text,
            training_templates=training_templates,
        )

        response = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(response, dict):
            response = PerformanceSummaryResponse(**response)

        elapsed_llm = (time.time() - t0) * 1000

        # ----- Store on Conversation document -----
        summary_data = {
            "summary": response.summary,
            "session_quality": response.session_quality,
            "volume_vs_baseline": response.volume_vs_baseline,
            "key_observation": response.key_observation,
            "limiting_factors": response.limiting_factors,
            "was_intentional_light": response.was_intentional_light,
            "generated_at": datetime.now(timezone.utc),
        }

        from bson import ObjectId as _ObjId
        conv_oid = _ObjId(conversation.id) if _ObjId.is_valid(str(conversation.id)) else conversation.id

        db["Conversation"].update_one(
            {"_id": conv_oid},
            {"$set": {
                "performance_summary": summary_data,
                "updated_at": datetime.now(timezone.utc),
            }},
        )

        elapsed_total = (time.time() - started_at) * 1000
        logger.info(
            "[PERF-SUMMARY] Generated for conversation %s: quality=%s, "
            "LLM=%.0fms, total=%.0fms",
            conversation.id,
            response.session_quality,
            elapsed_llm,
            elapsed_total,
        )
        logger.info(
            "[PERF-SUMMARY] Summary: %s", response.summary[:150],
        )

        return response.summary

    except Exception as exc:
        elapsed = (time.time() - started_at) * 1000
        logger.error(
            "[PERF-SUMMARY] Failed for conversation %s in %.0fms: %s",
            conversation.id, elapsed, exc,
        )
        return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _extract_user_comments(conversation: Conversation) -> list[str]:
    """Extract user comments about how they felt during the workout.

    Looks for utterances that contain performance/feeling-related keywords.
    """
    comments = []
    feeling_keywords = [
        "felt", "feel", "feeling", "strong", "weak", "heavy", "light",
        "struggled", "easy", "hard", "tough", "great", "terrible",
        "tired", "energetic", "sore", "tight", "pain", "hurt",
        "couldn't", "can't", "pr", "personal record", "best",
        "worst", "grind", "smooth", "crisp", "sluggish",
        "taking it easy", "deload", "light day", "recovery",
    ]

    for chunk in conversation.transcript.speech_chunks:
        # Handle both Pydantic objects and dicts
        speaker = chunk.get("speaker") if isinstance(chunk, dict) else getattr(chunk, "speaker", None)
        text = chunk.get("text", "") if isinstance(chunk, dict) else getattr(chunk, "text", "")

        if speaker == "user" and text:
            if any(kw in text.lower() for kw in feeling_keywords):
                comments.append(text)

    return comments[:10]  # Cap at 10 most relevant
