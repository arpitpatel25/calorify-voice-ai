"""
Onboarding Processing — extracts onboarding answers from conversation
transcripts and updates OnboardingState.

Runs after every conversation (not just onboarding mode) if there are
pending onboarding topics. Checks the transcript for answers to any
unanswered topics and updates the state accordingly.

Also handles:
- Marking onboarding mode as completed (for the first conversation)
- Updating completion flags (general_complete, recovery_complete)
- Triggering RecoveryEngineBaseline creation when recovery is complete
- Updating VoiceAIMemory with extracted profile data
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.app.onboarding.repository import OnboardingStateRepository
from calorify.app.onboarding.schema import OnboardingState, TopicStatus
from calorify.app.onboarding.topics import ONBOARDING_TOPICS, get_topic_by_id
from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.onboarding_extraction import (
    OnboardingExtractionResponse,
    build_onboarding_extraction_prompt,
)
from calorify.workers.prompts.post_conversation.module_identification import (
    flatten_transcript,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result Schema
# ---------------------------------------------------------------------------


class OnboardingProcessingResult(BaseModel):
    """Result of onboarding processing for a conversation."""

    status: str = "skipped"  # skipped, completed, failed
    topics_extracted: int = 0
    topics_newly_completed: list[str] = Field(default_factory=list)
    general_complete: bool = False
    recovery_complete: bool = False
    recovery_complete_changed: bool = False  # Did recovery_complete flip this time?
    all_complete: bool = False
    duration_ms: int = 0
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------


def run_onboarding_processing(
    conversation: Any,
    db: Any,
) -> OnboardingProcessingResult:
    """Process onboarding answers from a conversation.

    Runs after every conversation. Checks if there are pending
    onboarding topics and extracts answers from the transcript.

    Args:
        conversation: The Conversation document.
        db: MongoDB database connection.

    Returns:
        OnboardingProcessingResult with details.
    """
    started_at = time.time()
    result = OnboardingProcessingResult()
    user_id = conversation.user_id

    logger.info(
        "[ONBOARDING] ══ START ══ conversation_id=%s, user_id=%s, mode=%s",
        conversation.id, user_id, conversation.mode,
    )

    try:
        repo = OnboardingStateRepository(db)

        # ----- Get or create onboarding state -----
        state = repo.get_or_create(user_id)
        logger.info(
            "[ONBOARDING] State loaded: user_id=%s, onboarding_mode_completed=%s, "
            "general_complete=%s, recovery_complete=%s, all_complete=%s, conversations_used=%s",
            user_id, state.onboarding_mode_completed, state.general_complete,
            state.recovery_complete, state.all_complete, state.conversations_used,
        )

        # ----- Check if there are pending topics -----
        pending = state.get_pending_topics()
        logger.info("[ONBOARDING] Pending topics: %d — %s",
                    len(pending), [t.topic_id for t in pending])
        if not pending:
            # All topics answered — nothing to do
            result.status = "skipped"
            result.general_complete = state.general_complete
            result.recovery_complete = state.recovery_complete
            result.all_complete = state.all_complete
            result.duration_ms = round((time.time() - started_at) * 1000)
            logger.info("[ONBOARDING] Skipped — no pending topics")
            return result

        # ----- Check for empty transcript -----
        if not conversation.transcript.speech_chunks:
            result.status = "skipped"
            result.duration_ms = round((time.time() - started_at) * 1000)
            logger.info("[ONBOARDING] Skipped — empty transcript")
            return result

        # ----- Mark onboarding mode if this is the first conversation -----
        from calorify.app.conversation.schema import ConversationMode

        logger.info(
            "[ONBOARDING] Mark check: conversation.mode=%s (type=%s), "
            "ConversationMode.ONBOARDING=%s, match=%s, "
            "state.onboarding_mode_completed=%s",
            conversation.mode, type(conversation.mode),
            ConversationMode.ONBOARDING,
            conversation.mode == ConversationMode.ONBOARDING,
            state.onboarding_mode_completed,
        )

        if (
            conversation.mode == ConversationMode.ONBOARDING
            and not state.onboarding_mode_completed
        ):
            logger.info("[ONBOARDING] ✓ Marking onboarding_mode_completed=True for user=%s, conv=%s",
                        user_id, conversation.id)
            repo.mark_onboarding_mode_completed(
                user_id, str(conversation.id),
            )
        else:
            logger.info(
                "[ONBOARDING] ✗ NOT marking onboarding_mode_completed — mode_match=%s, already_completed=%s",
                conversation.mode == ConversationMode.ONBOARDING,
                state.onboarding_mode_completed,
            )

        # ----- Build transcript text -----
        transcript_text = flatten_transcript(
            conversation.transcript.speech_chunks,
        )

        # ----- Get pending topic definitions -----
        pending_topic_defs = []
        for topic_entry in pending:
            topic_def = get_topic_by_id(topic_entry.topic_id)
            if topic_def:
                pending_topic_defs.append(topic_def)

        completed_topic_ids = [
            t.topic_id for t in state.get_completed_topics()
        ]

        # ----- LLM extraction -----
        logger.info(
            "[ONBOARDING] Extracting from conversation %s for user %s "
            "(%d pending topics)",
            conversation.id, user_id, len(pending_topic_defs),
        )

        t0 = time.time()
        llm = get_llm_provider("openai")

        messages, response_model = build_onboarding_extraction_prompt(
            transcript_text=transcript_text,
            pending_topics=pending_topic_defs,
            completed_topics=completed_topic_ids,
        )

        extraction = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(extraction, dict):
            extraction = OnboardingExtractionResponse(**extraction)

        elapsed_llm = (time.time() - t0) * 1000
        logger.info(
            "[ONBOARDING] Extraction completed in %.0fms: %d topics extracted",
            elapsed_llm, len(extraction.topics_extracted),
        )

        # ----- Update topics -----
        was_recovery_complete = state.recovery_complete

        total_events_created = 0

        for extracted in extraction.topics_extracted:
            topic_id = extracted.topic_id

            # Verify this is a valid pending topic
            if topic_id not in [t.topic_id for t in pending]:
                logger.warning(
                    "[ONBOARDING] Extracted topic '%s' is not pending, skipping",
                    topic_id,
                )
                continue

            # Determine status
            status = (
                TopicStatus.COMPLETED.value
                if conversation.mode == ConversationMode.ONBOARDING
                else TopicStatus.INFERRED.value
            )

            # Update the topic in OnboardingState
            repo.update_topic(
                user_id=user_id,
                topic_id=topic_id,
                status=status,
                captured_value={"value": extracted.captured_value},
                raw_user_response=extracted.raw_user_response,
                question_asked=extracted.question_asked,
                confidence=extracted.confidence,
                conversation_id=str(conversation.id),
            )

            result.topics_newly_completed.append(topic_id)
            result.topics_extracted += 1

            # For voice onboarding topics: create real events in the
            # appropriate collections (TrainingEvent, SleepEvent, etc.)
            # with logged_via=ONBOARDING so the recovery engine picks
            # them up immediately.
            from calorify.app.onboarding.topics import VOICE_ONBOARDING_TOPICS

            if topic_id in VOICE_ONBOARDING_TOPICS:
                events = _create_events_from_extraction(
                    db=db,
                    user_id=user_id,
                    extracted=extracted,
                    conversation_id=str(conversation.id),
                )
                total_events_created += events
            else:
                # UI onboarding topics: update VoiceAIMemory profile fields
                _update_voice_ai_memory(
                    db, user_id, topic_id, extracted.captured_value,
                )

            logger.info(
                "[ONBOARDING] Topic '%s' captured: '%s' (confidence: %s)",
                topic_id,
                extracted.captured_value[:50] if extracted.captured_value else "?",
                extracted.confidence,
            )

        if total_events_created:
            logger.info(
                "[ONBOARDING] Created %d events from voice onboarding extraction",
                total_events_created,
            )

        # ----- Recompute completion flags -----
        if result.topics_extracted > 0:
            # Re-fetch state to get updated topics
            updated_state = repo.get_by_user(user_id)
            if updated_state:
                completion = updated_state.check_completion()
                repo.update_completion_flags(
                    user_id,
                    general_complete=completion["general_complete"],
                    recovery_complete=completion["recovery_complete"],
                    all_complete=completion["all_complete"],
                )

                result.general_complete = completion["general_complete"]
                result.recovery_complete = completion["recovery_complete"]
                result.all_complete = completion["all_complete"]

                # Sync legacy VoiceAIMemory.onboarding.completed flag
                if completion["general_complete"]:
                    try:
                        now = datetime.now(timezone.utc)
                        db["VoiceAIMemory"].update_one(
                            {"user_id": user_id},
                            {"$set": {
                                "onboarding.completed": True,
                                "onboarding.completed_at": now,
                            }},
                        )
                    except Exception:
                        logger.warning(
                            "[ONBOARDING] Failed to sync VoiceAIMemory onboarding flag",
                        )

                # Check if recovery_complete just flipped
                if completion["recovery_complete"] and not was_recovery_complete:
                    result.recovery_complete_changed = True
                    _create_recovery_baseline(db, user_id)
                    logger.info(
                        "[ONBOARDING] Recovery onboarding complete for user %s "
                        "— RecoveryEngineBaseline created",
                        user_id,
                    )

                    # Run nightly precompute inline so the recovery
                    # engine can produce an assessment on day 1.
                    # Without this, users wait up to 24h for the
                    # scheduled nightly job to populate pre_computed.
                    try:
                        from calorify.pipeline.nightly_recovery_precompute import (
                            run_recovery_precompute,
                        )

                        precompute_result = run_recovery_precompute(user_id, db)
                        logger.info(
                            "[ONBOARDING] Day-1 recovery precompute: "
                            "status=%s, duration=%dms",
                            precompute_result.status,
                            precompute_result.duration_ms,
                        )
                    except Exception:
                        logger.warning(
                            "[ONBOARDING] Day-1 recovery precompute failed "
                            "for user %s (will retry at nightly job)",
                            user_id,
                            exc_info=True,
                        )

        # Trigger async recompute of check-in context so post-onboarding
        # sessions see fresh questions reflecting the data just captured.
        if total_events_created > 0:
            try:
                from calorify.app.check_in_context import CheckInContextOrchestrator
                CheckInContextOrchestrator().request_recompute(
                    user_id, reason="onboarding_events",
                )
            except Exception:
                logger.debug(
                    "[ONBOARDING] Check-in context recompute trigger failed for %s",
                    user_id, exc_info=True,
                )

        result.status = "completed"

    except Exception as exc:
        logger.exception("[ONBOARDING] Processing failed for user %s", user_id)
        result.status = "failed"
        result.errors.append(f"Failed: {exc}")

    result.duration_ms = round((time.time() - started_at) * 1000)
    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _update_voice_ai_memory(
    db: Any,
    user_id: str,
    topic_id: str,
    captured_value: str,
) -> None:
    """Update VoiceAIMemory with extracted onboarding data.

    Maps topic answers to the appropriate VoiceAIMemory fields.
    Only applies to UI onboarding topics (simple profile values).
    Voice onboarding topics create real events instead — see
    ``_create_events_from_extraction``.
    """
    update_ops: dict[str, Any] = {}

    if topic_id == "name":
        update_ops["user_profile.preferred_name"] = captured_value
        update_ops["user_profile.name"] = captured_value
    elif topic_id == "age":
        try:
            age = int(captured_value)
            update_ops["user_profile.age"] = age
        except (ValueError, TypeError):
            pass
    elif topic_id == "gender":
        update_ops["user_profile.gender"] = captured_value.lower()
    elif topic_id == "sport_type":
        update_ops["preferences.training.training_style"] = captured_value
    elif topic_id == "training_experience":
        try:
            years = float(captured_value.split()[0])
            update_ops["user_profile.training_experience_years"] = years
        except (ValueError, IndexError):
            update_ops["user_profile.training_experience_description"] = captured_value
    elif topic_id == "training_frequency":
        update_ops["preferences.training.sessions_per_week_description"] = captured_value
    elif topic_id == "sleep_habits":
        update_ops["preferences.sleep.typical_hours_description"] = captured_value

    if update_ops:
        now = datetime.now(timezone.utc)
        update_ops["updated_at"] = now

        try:
            db["VoiceAIMemory"].update_one(
                {"user_id": user_id},
                {"$set": update_ops},
            )
        except Exception as exc:
            logger.warning(
                "[ONBOARDING] Failed to update VoiceAIMemory for topic %s: %s",
                topic_id, exc,
            )


def _create_events_from_extraction(
    db: Any,
    user_id: str,
    extracted: Any,
    conversation_id: str,
    user_timezone: str = "UTC",
) -> int:
    """Create real events from voice onboarding extraction data.

    For each voice onboarding topic, creates events in the appropriate
    collections with ``logged_via=ONBOARDING``. Returns the count of
    events created.
    """
    from datetime import timedelta

    from calorify.core.enums import EventSource, ModuleName

    events_created = 0
    now = datetime.now(timezone.utc)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def _resolve_date(date_desc: str) -> datetime:
        """Best-effort date resolution from natural language."""
        desc = date_desc.lower().strip()
        if "today" in desc:
            return today
        if "yesterday" in desc:
            return today - timedelta(days=1)
        if "night before last" in desc or "2 nights ago" in desc or "two nights ago" in desc:
            return today - timedelta(days=2)
        if "3 days ago" in desc or "three days ago" in desc:
            return today - timedelta(days=3)
        if "4 days ago" in desc or "four days ago" in desc:
            return today - timedelta(days=4)
        if "5 days ago" in desc or "five days ago" in desc:
            return today - timedelta(days=5)
        if "6 days ago" in desc or "six days ago" in desc:
            return today - timedelta(days=6)
        if "last week" in desc or "a week ago" in desc or "7 days ago" in desc:
            return today - timedelta(days=7)
        # Day names
        day_map = {
            "monday": 0, "tuesday": 1, "wednesday": 2,
            "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
        }
        for day_name, day_num in day_map.items():
            if day_name in desc:
                current_dow = today.weekday()
                diff = (current_dow - day_num) % 7
                if diff == 0:
                    diff = 7  # "Monday" means last Monday, not today
                return today - timedelta(days=diff)
        # Fallback: yesterday
        return today - timedelta(days=1)

    topic_id = extracted.topic_id

    # ----- recent_training → TrainingEvent(s) -----
    if topic_id == "recent_training" and extracted.training_sessions:
        for session in extracted.training_sessions:
            event_date = _resolve_date(session.date_description)
            doc = {
                "user_id": user_id,
                "module": ModuleName.TRAINING.value,
                "event_date": event_date,
                "timestamp": now,
                "logged_via": EventSource.ONBOARDING.value,
                "conversation_id": conversation_id,
                "deleted": False,
                "processed": False,
                "created_at": now,
                "updated_at": now,
                "training_type": session.training_type or "strength",
                "training_name": session.description,
                "description": session.description,
                "duration_minutes": session.duration_minutes,
                "rpe": session.rpe_estimate,
            }
            try:
                db["TrainingEvent"].insert_one(doc)
                events_created += 1
                logger.info(
                    "[ONBOARDING-EVENTS] Created TrainingEvent: %s, date=%s, rpe=%s",
                    session.description, event_date.date(), session.rpe_estimate,
                )
            except Exception as exc:
                logger.warning("[ONBOARDING-EVENTS] Failed to create TrainingEvent: %s", exc)

    # ----- recent_sleep → SleepEvent(s) -----
    # Goes through SleepService so one-main-sleep-per-day dedup applies.
    elif topic_id == "recent_sleep" and extracted.sleep_nights:
        from calorify.app.sleep.repository import SleepRepository
        from calorify.app.sleep.service import SleepService

        sleep_repo = SleepRepository(db)
        sleep_service = SleepService(sleep_repo)

        for night in extracted.sleep_nights:
            event_date = _resolve_date(night.date_description)
            event_data = {
                "event_date": event_date,
                "conversation_id": conversation_id,
                "duration_hours": night.duration_hours,
                "sleep_quality": night.quality_estimate,
            }
            # Strip None so merge logic sees only explicit values
            event_data = {k: v for k, v in event_data.items() if v is not None}
            event_data["event_date"] = event_date  # always required

            try:
                sleep_service.create(
                    event_data=event_data,
                    user_id=user_id,
                    source=EventSource.ONBOARDING,
                )
                events_created += 1
                logger.info(
                    "[ONBOARDING-EVENTS] Created/merged SleepEvent: date=%s, hours=%s, quality=%s",
                    event_date.date(), night.duration_hours, night.quality_estimate,
                )
            except Exception as exc:
                logger.warning("[ONBOARDING-EVENTS] Failed to create SleepEvent: %s", exc)

    # ----- current_soreness → RecoveryCheckin -----
    elif topic_id == "current_soreness" and (extracted.soreness_areas or extracted.no_items):
        soreness_areas_docs = []
        for area in extracted.soreness_areas:
            soreness_areas_docs.append({
                "body_part": area.body_part,
                "severity": area.severity,
            })
        doc = {
            "user_id": user_id,
            "module": ModuleName.RECOVERY.value,
            "event_date": now,
            "timestamp": now,
            "logged_via": EventSource.ONBOARDING.value,
            "conversation_id": conversation_id,
            "deleted": False,
            "processed": False,
            "created_at": now,
            "updated_at": now,
            "overall_soreness": extracted.overall_soreness or (0 if extracted.no_items else None),
            "soreness_areas": soreness_areas_docs,
        }
        try:
            db["RecoveryCheckin"].insert_one(doc)
            events_created += 1
            logger.info(
                "[ONBOARDING-EVENTS] Created RecoveryCheckin: %d areas, overall=%s",
                len(soreness_areas_docs), extracted.overall_soreness,
            )
        except Exception as exc:
            logger.warning("[ONBOARDING-EVENTS] Failed to create RecoveryCheckin: %s", exc)

    # ----- current_injuries → InjuryEvent(s) -----
    elif topic_id == "current_injuries" and extracted.injuries:
        for injury in extracted.injuries:
            doc = {
                "user_id": user_id,
                "module": ModuleName.INJURY.value,
                "event_date": now,
                "timestamp": now,
                "logged_via": EventSource.ONBOARDING.value,
                "conversation_id": conversation_id,
                "deleted": False,
                "processed": False,
                "created_at": now,
                "updated_at": now,
                "body_part": injury.body_part,
                "side": injury.side,
                "status": "active",
                "pain_level": injury.pain_level,
                "notes": injury.description,
            }
            try:
                db["InjuryEvent"].insert_one(doc)
                events_created += 1
                logger.info(
                    "[ONBOARDING-EVENTS] Created InjuryEvent: %s %s, pain=%s",
                    injury.side or "", injury.body_part, injury.pain_level,
                )
            except Exception as exc:
                logger.warning("[ONBOARDING-EVENTS] Failed to create InjuryEvent: %s", exc)

    # ----- current_wellness → EnergyEvent + MentalStateEvent -----
    elif topic_id == "current_wellness":
        if extracted.energy_level is not None:
            doc = {
                "user_id": user_id,
                "module": ModuleName.ENERGY.value,
                "event_date": now,
                "timestamp": now,
                "logged_via": EventSource.ONBOARDING.value,
                "conversation_id": conversation_id,
                "deleted": False,
                "processed": False,
                "created_at": now,
                "updated_at": now,
                "energy_level": extracted.energy_level,
            }
            try:
                db["EnergyEvent"].insert_one(doc)
                events_created += 1
                logger.info("[ONBOARDING-EVENTS] Created EnergyEvent: level=%s", extracted.energy_level)
            except Exception as exc:
                logger.warning("[ONBOARDING-EVENTS] Failed to create EnergyEvent: %s", exc)

        if extracted.stress_level is not None or extracted.mood is not None:
            doc = {
                "user_id": user_id,
                "module": ModuleName.MENTAL_STATE.value,
                "event_date": now,
                "timestamp": now,
                "logged_via": EventSource.ONBOARDING.value,
                "conversation_id": conversation_id,
                "deleted": False,
                "processed": False,
                "created_at": now,
                "updated_at": now,
                "stress_level": extracted.stress_level,
                "mood": extracted.mood,
            }
            try:
                db["MentalStateEvent"].insert_one(doc)
                events_created += 1
                logger.info(
                    "[ONBOARDING-EVENTS] Created MentalStateEvent: stress=%s, mood=%s",
                    extracted.stress_level, extracted.mood,
                )
            except Exception as exc:
                logger.warning("[ONBOARDING-EVENTS] Failed to create MentalStateEvent: %s", exc)

    # ----- recent_alcohol → AlcoholEvent(s) -----
    elif topic_id == "recent_alcohol" and extracted.alcohol_entries:
        for entry in extracted.alcohol_entries:
            event_date = _resolve_date(entry.date_description)
            doc = {
                "user_id": user_id,
                "module": ModuleName.ALCOHOL.value,
                "event_date": event_date,
                "timestamp": now,
                "logged_via": EventSource.ONBOARDING.value,
                "conversation_id": conversation_id,
                "deleted": False,
                "processed": False,
                "created_at": now,
                "updated_at": now,
                "total_standard_drinks": entry.total_standard_drinks,
            }
            try:
                db["AlcoholEvent"].insert_one(doc)
                events_created += 1
                logger.info(
                    "[ONBOARDING-EVENTS] Created AlcoholEvent: date=%s, drinks=%s",
                    event_date.date(), entry.total_standard_drinks,
                )
            except Exception as exc:
                logger.warning("[ONBOARDING-EVENTS] Failed to create AlcoholEvent: %s", exc)

    return events_created


def _create_recovery_baseline(db: Any, user_id: str) -> None:
    """Create RecoveryEngineBaseline when recovery onboarding is complete.

    Creates the document with onboarding_complete=True and an empty
    fingerprint. The nightly job will run pre-computation and the LLM
    will derive initial fingerprint parameters from available data.
    """
    from calorify.app.recovery_engine.repository import (
        RecoveryEngineBaselineRepository,
    )
    from calorify.app.recovery_engine.schema import (
        RecoveryEngineBaseline,
        RecoveryFingerprint,
    )

    baseline_repo = RecoveryEngineBaselineRepository(db)

    # Don't create if already exists
    if baseline_repo.exists(user_id):
        # Just update onboarding_complete flag
        baseline_repo.update_fingerprint(user_id, {})
        db["RecoveryEngineBaseline"].update_one(
            {"user_id": user_id},
            {"$set": {"onboarding_complete": True}},
        )
        return

    # Gather onboarding answers for reference
    onboarding_repo = OnboardingStateRepository(db)
    state = onboarding_repo.get_by_user(user_id)
    onboarding_answers = {}
    if state:
        for topic in state.get_completed_topics():
            if topic.captured_value:
                onboarding_answers[topic.topic_id] = topic.captured_value

    baseline = RecoveryEngineBaseline(
        user_id=user_id,
        fingerprint=RecoveryFingerprint(
            confidence="cold_start",
        ),
        onboarding_complete=True,
        onboarding_answers=onboarding_answers,
    )

    baseline_repo.create(baseline)
