"""
Flow 3: Pattern Update — updates all currently tracking pattern instances
with data from today's conversation.

Reads tracking instances from UserActivePatterns, sends them to the LLM
along with newly stored events and the conversation transcript, then
applies the returned updates (daily logs, sequence progress, surfacing,
status changes) via UserActivePatternsRepository.

Input: Conversation + EventStorageResult (from Flow 1)
Output: PatternUpdateResult
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from calorify.app.conversation.schema import (
    Conversation,
    EventStorageResult,
    PatternReaction,
    PatternUpdateResult,
    PostProcessingStatus,
)
from calorify.app.patterns.active_patterns_repository import UserActivePatternsRepository
from calorify.app.patterns.active_patterns_schema import (
    ActivePatternStatus,
    DayStatus,
    SurfacingHistoryEntry,
    UserReactionType,
)
from calorify.app.patterns.repository import PatternRepository
from calorify.app.patterns.schema import Pattern
from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.post_conversation.pattern_update import (
    PatternUpdateLLMResponse,
    build_pattern_update_prompt,
    format_events_for_prompt,
    format_pre_conv_questions,
    format_transcript_for_prompt,
)

logger = logging.getLogger(__name__)

# Map of string reactions to UserReactionType enum
_REACTION_MAP = {
    "acknowledged": UserReactionType.ACKNOWLEDGED,
    "dismissed": UserReactionType.DISMISSED,
    "followed_guidance": UserReactionType.FOLLOWED_GUIDANCE,
    "ignored": UserReactionType.IGNORED,
}


def run_pattern_update(
    conversation: Conversation,
    event_result: EventStorageResult,
    db: Any,
) -> PatternUpdateResult:
    """Execute Flow 3: Pattern Update.

    Args:
        conversation: The completed Conversation document.
        event_result: Results from Flow 1 (stored events).
        db: MongoDB database connection.

    Returns:
        PatternUpdateResult with update details.
    """
    started_at = time.time()
    result = PatternUpdateResult(status=PostProcessingStatus.PENDING)
    errors: list[str] = []
    user_id = conversation.user_id

    try:
        # ----- Step 1: Fetch tracking instances -----

        active_repo = UserActivePatternsRepository(db)
        user_active = active_repo.get_by_user(user_id)

        if user_active is None:
            logger.info("[PATTERN-UPDATE] No UserActivePatterns doc for user %s", user_id)
            result.status = PostProcessingStatus.SKIPPED
            result.completed_at = datetime.now(timezone.utc)
            return result

        tracking_instances = user_active.get_tracking_instances()

        if not tracking_instances:
            logger.info("[PATTERN-UPDATE] No tracking instances for user %s", user_id)
            result.status = PostProcessingStatus.SKIPPED
            result.completed_at = datetime.now(timezone.utc)
            return result

        logger.info(
            "[PATTERN-UPDATE] Found %d tracking instances for user %s",
            len(tracking_instances),
            user_id,
        )

        # ----- Step 2: Fetch pattern definitions -----

        pattern_repo = PatternRepository(db)
        pattern_map: dict[str, Pattern] = {}

        for inst in tracking_instances:
            if inst.pattern_id not in pattern_map:
                try:
                    # Try fetching by pattern_object_id first (the _id)
                    if inst.pattern_object_id:
                        pattern = pattern_repo.get_by_id(inst.pattern_object_id)
                        if pattern:
                            pattern_map[inst.pattern_id] = pattern
                            continue
                except Exception:
                    pass

                # Fallback: search active patterns by user
                # Pattern definitions should already be in the user's active patterns
                logger.warning(
                    "[PATTERN-UPDATE] Could not fetch pattern def for %s, "
                    "instance will have limited context",
                    inst.pattern_id,
                )

        # ----- Step 3: Prepare context -----

        event_summary = format_events_for_prompt(event_result)
        transcript_text = format_transcript_for_prompt(conversation)

        pre_conv_questions = []
        if conversation.pre_conversation_context:
            pre_conv_questions = conversation.pre_conversation_context.questions_generated
        pre_conv_questions_text = format_pre_conv_questions(pre_conv_questions)

        today = datetime.now(timezone.utc)
        user_timezone = conversation.user_timezone or "UTC"

        # ----- Step 4: Call LLM -----

        t0 = time.time()
        llm = get_llm_provider("openai")

        messages, response_model = build_pattern_update_prompt(
            instances=tracking_instances,
            pattern_map=pattern_map,
            event_summary=event_summary,
            transcript_text=transcript_text,
            pre_conv_questions_text=pre_conv_questions_text,
            today=today,
            user_timezone=user_timezone,
        )

        update_response = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(update_response, dict):
            update_response = PatternUpdateLLMResponse(**update_response)

        logger.info(
            "[PATTERN-UPDATE] LLM evaluation: %.0fms, %d update results",
            (time.time() - t0) * 1000,
            len(update_response.updates),
        )

        # ----- Step 5: Validate and apply updates -----

        instance_map = {inst.instance_id: inst for inst in tracking_instances}
        instances_updated = 0
        user_reactions: list[PatternReaction] = []
        patterns_surfaced = 0

        for update in update_response.updates:
            # Validate instance_id
            instance = instance_map.get(update.instance_id)
            if instance is None:
                logger.warning(
                    "[PATTERN-UPDATE] LLM returned unknown instance_id: %s",
                    update.instance_id,
                )
                errors.append(f"Unknown instance_id: {update.instance_id}")
                continue

            if not update.updated:
                logger.debug(
                    "[PATTERN-UPDATE] Instance %s not updated: %s",
                    update.instance_id,
                    update.update_reasoning,
                )
                continue

            try:
                _apply_instance_update(
                    active_repo=active_repo,
                    user_id=user_id,
                    instance=instance,
                    update=update,
                    conversation_id=conversation.id,
                    today=today,
                )
                instances_updated += 1

                # Track surfacing
                if update.surfacing:
                    patterns_surfaced += 1

                    reaction_str = update.surfacing.user_reaction
                    if reaction_str:
                        user_reactions.append(
                            PatternReaction(
                                pattern_id=instance.pattern_id,
                                reaction=reaction_str,
                                guidance_surfaced=update.surfacing.text_surfaced,
                            )
                        )

                logger.info(
                    "[PATTERN-UPDATE] Updated instance %s (status_change=%s)",
                    update.instance_id,
                    update.status_change or "none",
                )

            except Exception as upd_err:
                logger.error(
                    "[PATTERN-UPDATE] Failed to apply update for %s: %s",
                    update.instance_id,
                    upd_err,
                )
                errors.append(f"Update failed for {update.instance_id}: {upd_err}")

        # Build result
        result.status = PostProcessingStatus.COMPLETED
        result.completed_at = datetime.now(timezone.utc)
        result.patterns_surfaced = patterns_surfaced
        result.user_reactions = user_reactions
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        logger.info(
            "[PATTERN-UPDATE] Complete: %d/%d instances updated, "
            "%d surfaced, %.0fms total",
            instances_updated,
            len(tracking_instances),
            patterns_surfaced,
            elapsed,
        )

    except Exception as exc:
        logger.exception("[PATTERN-UPDATE] Flow failed")
        result.status = PostProcessingStatus.FAILED
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Flow failed: {exc}"]

    return result


# ---------------------------------------------------------------------------
# Apply Updates
# ---------------------------------------------------------------------------


def _apply_instance_update(
    active_repo: UserActivePatternsRepository,
    user_id: str,
    instance: Any,
    update: Any,
    conversation_id: str | None,
    today: datetime,
) -> None:
    """Apply a single instance update to the database.

    Handles daily log append, sequence progress, status change, and surfacing.
    """
    instance_id = update.instance_id

    # 1. Append daily log entry
    if update.new_daily_log_entry is not None:
        log_dict = update.new_daily_log_entry.model_dump()
        # Ensure day_status is serialised as string
        if hasattr(log_dict.get("day_status"), "value"):
            log_dict["day_status"] = log_dict["day_status"].value
        active_repo.push_daily_log(user_id, instance_id, log_dict)

    # 2. Build $set updates for other fields
    set_updates: dict[str, Any] = {}

    # Sequence progress
    if update.sequence_step_completed and instance.sequence_progress:
        sp = instance.sequence_progress
        new_steps_completed = sp.steps_completed + 1
        new_current_step = sp.current_step + 1
        set_updates["sequence_progress.steps_completed"] = new_steps_completed
        set_updates["sequence_progress.current_step"] = new_current_step

    # Relevance window current_day
    if instance.relevance_window:
        # Ensure both datetimes are timezone-aware for subtraction
        start = instance.relevance_window.start_date
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        days_elapsed = (today - start).days + 1
        set_updates["relevance_window.current_day"] = max(
            days_elapsed, instance.relevance_window.current_day,
        )

    # Status change (only "broken" allowed)
    if update.status_change == "broken":
        set_updates["status"] = ActivePatternStatus.BROKEN.value
        set_updates["completion_reason"] = "sequence_broken"
        set_updates["completed_at"] = today
        if update.broken_reason:
            if instance.sequence_progress:
                set_updates["sequence_progress.sequence_intact"] = False
                set_updates["sequence_progress.deviation_reason"] = update.broken_reason
    elif update.status_change and update.status_change != "broken":
        # Reject any non-broken status change
        logger.warning(
            "[PATTERN-UPDATE] Rejected status_change '%s' for %s — only 'broken' allowed",
            update.status_change,
            instance_id,
        )

    # Surfacing history
    if update.surfacing:
        reaction_enum = _REACTION_MAP.get(update.surfacing.user_reaction or "")
        surfacing_entry = SurfacingHistoryEntry(
            surfaced_at=today,
            text_surfaced=update.surfacing.text_surfaced,
            user_reaction=reaction_enum,
            guidance_followed=update.surfacing.guidance_followed,
            conversation_id=conversation_id,
        )
        surfacing_dict = surfacing_entry.model_dump()
        # Serialise enum
        if surfacing_dict.get("user_reaction") and hasattr(surfacing_dict["user_reaction"], "value"):
            surfacing_dict["user_reaction"] = surfacing_dict["user_reaction"].value

        # Push surfacing entry via a separate update since we need $push
        # We'll handle it as part of set_updates by incrementing counter
        set_updates["total_times_surfaced"] = instance.total_times_surfaced + 1
        if update.surfacing.guidance_followed is not None:
            set_updates["user_followed_guidance"] = update.surfacing.guidance_followed

        # Push the surfacing history entry
        _push_surfacing_entry(active_repo, user_id, instance_id, surfacing_dict)

    # Apply set updates if any
    if set_updates:
        active_repo.update_instance(user_id, instance_id, set_updates)


def _push_surfacing_entry(
    active_repo: UserActivePatternsRepository,
    user_id: str,
    instance_id: str,
    entry_dict: dict[str, Any],
) -> None:
    """Push a surfacing history entry to the instance's surfacing_history array."""
    now = datetime.now(timezone.utc)
    try:
        active_repo.collection.update_one(
            {
                "user_id": user_id,
                "active_patterns.instance_id": instance_id,
            },
            {
                "$push": {"active_patterns.$.surfacing_history": entry_dict},
                "$set": {
                    "active_patterns.$.last_updated": now,
                    "metadata.last_updated": now,
                    "updated_at": now,
                },
            },
        )
    except Exception:
        logger.exception(
            "[PATTERN-UPDATE] Failed to push surfacing entry for %s",
            instance_id,
        )
