"""
Flow 2: Pattern Activation — checks if newly extracted events trigger
any pattern definitions and creates tracking instances.

Heavy code pre-filtering reduces the LLM's work:
1. Fetch active pattern definitions for the user
2. Filter to patterns whose modules overlap with new events
3. Remove patterns that already have a tracking instance
4. Send only remaining candidates to the LLM

Input: EventStorageResult (from Flow 1) + Conversation
Output: PatternActivationResult
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from calorify.app.conversation.schema import (
    Conversation,
    EventStorageResult,
    PatternActivationResult,
    PostProcessingStatus,
)
from calorify.app.patterns.active_patterns_repository import UserActivePatternsRepository
from calorify.app.patterns.active_patterns_schema import (
    ActivePatternInstance,
    ActivePatternStatus,
    DailyLogEntry,
    DayStatus,
    RelevanceWindow,
    SequenceProgress,
)
from calorify.app.patterns.repository import PatternRepository
from calorify.app.patterns.schema import Pattern
from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.post_conversation.pattern_activation import (
    PatternActivationLLMResponse,
    build_pattern_activation_prompt,
    format_events_for_prompt,
)

logger = logging.getLogger(__name__)

# Default relevance window for pattern types (in days)
DEFAULT_RELEVANCE_DAYS = {
    "simple_direct": 3,
    "multi_day_sequence": 7,  # overridden by sequence total_days
    "cyclical": 14,
    "long_term_trend": 30,
}


def run_pattern_activation(
    conversation: Conversation,
    event_result: EventStorageResult,
    db: Any,
) -> PatternActivationResult:
    """Execute Flow 2: Pattern Activation.

    Args:
        conversation: The completed Conversation document.
        event_result: Results from Flow 1 (stored events).
        db: MongoDB database connection.

    Returns:
        PatternActivationResult with activation details.
    """
    started_at = time.time()
    result = PatternActivationResult(status=PostProcessingStatus.PENDING)
    errors: list[str] = []
    user_id = conversation.user_id

    try:
        # ----- Pre-filtering (code) -----

        # 1. Fetch all activatable pattern definitions
        pattern_repo = PatternRepository(db)
        all_patterns = pattern_repo.get_active_by_user(user_id)

        if not all_patterns:
            logger.info("[PATTERN-ACTIVATION] No active patterns for user %s", user_id)
            result.status = PostProcessingStatus.SKIPPED
            result.completed_at = datetime.now(timezone.utc)
            return result

        # 2. Filter to patterns whose modules overlap with new events
        new_event_modules = set(event_result.modules_with_events)
        candidates = [
            p for p in all_patterns
            if set(p.modules_involved) & new_event_modules
        ]

        if not candidates:
            logger.info(
                "[PATTERN-ACTIVATION] No patterns match event modules %s",
                new_event_modules,
            )
            result.status = PostProcessingStatus.SKIPPED
            result.completed_at = datetime.now(timezone.utc)
            result.patterns_checked = len(all_patterns)
            return result

        # 3. Remove patterns that already have a tracking instance
        active_repo = UserActivePatternsRepository(db)
        user_active = active_repo.get_by_user(user_id)

        if user_active:
            tracking_ids = {
                inst.pattern_id
                for inst in user_active.active_patterns
                if inst.status == ActivePatternStatus.TRACKING
            }
            candidates = [
                p for p in candidates
                if p.pattern_id not in tracking_ids
            ]

        if not candidates:
            logger.info(
                "[PATTERN-ACTIVATION] All matching patterns already have tracking instances",
            )
            result.status = PostProcessingStatus.SKIPPED
            result.completed_at = datetime.now(timezone.utc)
            result.patterns_checked = len(all_patterns)
            return result

        logger.info(
            "[PATTERN-ACTIVATION] %d candidate patterns after filtering "
            "(from %d total, %d matched modules)",
            len(candidates),
            len(all_patterns),
            len(candidates),
        )

        # ----- LLM Evaluation -----

        t0 = time.time()
        llm = get_llm_provider("openai")

        event_summary = format_events_for_prompt(event_result, db)
        today = datetime.now(timezone.utc)
        user_timezone = conversation.user_timezone or "UTC"

        messages, response_model = build_pattern_activation_prompt(
            event_summary=event_summary,
            candidates=candidates,
            today=today,
            user_timezone=user_timezone,
        )

        activation_response = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(activation_response, dict):
            activation_response = PatternActivationLLMResponse(**activation_response)

        logger.info(
            "[PATTERN-ACTIVATION] LLM evaluation: %.0fms, %d results",
            (time.time() - t0) * 1000,
            len(activation_response.activations),
        )

        # ----- Create Instances -----

        triggered_pattern_ids: list[str] = []
        candidate_map = {p.pattern_id: p for p in candidates}

        for match in activation_response.activations:
            if not match.triggered:
                continue

            # Validate pattern_id
            pattern = candidate_map.get(match.pattern_id)
            if pattern is None:
                logger.warning(
                    "[PATTERN-ACTIVATION] LLM returned unknown pattern_id: %s",
                    match.pattern_id,
                )
                errors.append(f"Unknown pattern_id: {match.pattern_id}")
                continue

            try:
                # Create the instance
                instance = _create_instance(
                    pattern=pattern,
                    triggering_event_ids=match.triggering_event_ids,
                    reasoning=match.reasoning,
                    today=today,
                )

                # Save to UserActivePatterns
                active_repo.add_instance(user_id, instance)

                # Update Pattern statistics
                pattern_repo.update(pattern.id, {
                    "statistics.times_detected": pattern.statistics.times_detected + 1,
                    "statistics.last_detected": today,
                })

                triggered_pattern_ids.append(match.pattern_id)
                logger.info(
                    "[PATTERN-ACTIVATION] Activated pattern '%s' → instance %s",
                    pattern.pattern_name,
                    instance.instance_id,
                )

            except Exception as inst_err:
                logger.error(
                    "[PATTERN-ACTIVATION] Failed to create instance for %s: %s",
                    match.pattern_id,
                    inst_err,
                )
                errors.append(f"Instance creation failed for {match.pattern_id}: {inst_err}")

        # Build result
        result.status = PostProcessingStatus.COMPLETED
        result.completed_at = datetime.now(timezone.utc)
        result.patterns_checked = len(all_patterns)
        result.patterns_triggered = len(triggered_pattern_ids)
        result.triggered_pattern_ids = triggered_pattern_ids
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        logger.info(
            "[PATTERN-ACTIVATION] Complete: %d/%d patterns triggered, %.0fms total",
            len(triggered_pattern_ids),
            len(candidates),
            elapsed,
        )

    except Exception as exc:
        logger.exception("[PATTERN-ACTIVATION] Flow failed")
        result.status = PostProcessingStatus.FAILED
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Flow failed: {exc}"]

    return result


# ---------------------------------------------------------------------------
# Instance Creation
# ---------------------------------------------------------------------------


def _create_instance(
    pattern: Pattern,
    triggering_event_ids: list[str],
    reasoning: str,
    today: datetime,
) -> ActivePatternInstance:
    """Create an ActivePatternInstance from a triggered pattern."""
    today_str = today.strftime("%Y%m%d")
    instance_id = f"{pattern.pattern_id}_{today_str}"

    # Determine relevance window
    pattern_type = pattern.pattern_type.value
    if (
        pattern_type == "multi_day_sequence"
        and pattern.multi_day_sequence_data
        and pattern.multi_day_sequence_data.total_days > 0
    ):
        relevance_days = pattern.multi_day_sequence_data.total_days + 2  # buffer
    else:
        relevance_days = DEFAULT_RELEVANCE_DAYS.get(pattern_type, 7)

    relevance_window = RelevanceWindow(
        start_date=today,
        end_date=today + timedelta(days=relevance_days),
        total_days=relevance_days,
        current_day=1,
    )

    # Sequence progress (multi_day_sequence only)
    sequence_progress = None
    if pattern_type == "multi_day_sequence" and pattern.multi_day_sequence_data:
        seq_data = pattern.multi_day_sequence_data
        sequence_progress = SequenceProgress(
            steps_total=len(seq_data.sequence_steps),
            steps_completed=1,  # trigger step is step 1
            current_step=1,
            sequence_intact=True,
        )

    # Initial daily log
    day_1 = DailyLogEntry(
        day_number=1,
        calendar_date=today,
        relevant_event_ids=triggering_event_ids,
        day_status=DayStatus.ON_TRACK,
        notes=reasoning,
    )

    return ActivePatternInstance(
        pattern_id=pattern.pattern_id,
        pattern_object_id=pattern.id or "",
        instance_id=instance_id,
        triggering_events=triggering_event_ids,
        daily_logs=[day_1],
        relevance_window=relevance_window,
        sequence_progress=sequence_progress,
        expires_at=today + timedelta(days=relevance_days + 2),
    )
