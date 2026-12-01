"""
Sleep module question generation.

Checks if last night's sleep has been logged. Almost always relevant
on the first call of the day.
"""

from __future__ import annotations

from typing import Any, Optional

from calorify.voice.question_engine.module_questions import _current_time_minutes
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)


def check_sleep_gaps(
    memory: Optional[Any],
    todays_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check if last night's sleep was logged and nap detection."""
    intents: list[QuestionIntent] = []

    # --- Main sleep check (first call of the day) ---
    if shared_ctx.call_context.is_first_call_today:
        has_sleep = False
        for evt in todays_events:
            if evt.get("nap"):
                continue
            has_sleep = True
            break

        if not has_sleep and "sleep" not in shared_ctx.events_summary.today_modules_logged:
            # Determine framing based on data depth
            framing = IntentFraming.OPEN_ENDED
            hint = None
            if memory and hasattr(memory, "baselines"):
                baselines = memory.baselines
                usual_duration = getattr(baselines, "duration_usual", None)
                if usual_duration and shared_ctx.user_profile.data_history_depth != "new":
                    framing = IntentFraming.CONFIRMATION
                    hint = f"{usual_duration}h"

            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="sleep",
                data_needed="last_night_sleep",
                reason="First call of the day, last night's sleep not logged",
                priority_tier=PriorityTier.CRITICAL,
                framing=framing,
                memory_hint=hint,
            ))

    # --- Nap detection (afternoon/evening) ---
    now_min = _current_time_minutes(shared_ctx)
    if now_min >= 14 * 60:  # After 2pm
        # Check if user naps frequently from baselines
        naps_frequently = False
        if memory and hasattr(memory, "baselines"):
            naps_frequently = getattr(memory.baselines, "naps_frequently", False) or False

        if naps_frequently:
            has_nap_today = any(evt.get("nap") for evt in todays_events)
            if not has_nap_today:
                hint = None
                typical_nap_time = getattr(memory.baselines, "typical_nap_time", None)
                if typical_nap_time:
                    hint = typical_nap_time
                intents.append(QuestionIntent(
                    source=IntentSource.EVENT_GAP,
                    module="sleep",
                    data_needed="nap",
                    reason="Afternoon/evening, user naps frequently",
                    priority_tier=PriorityTier.LOW,
                    framing=IntentFraming.CONFIRMATION if hint else IntentFraming.OPEN_ENDED,
                    memory_hint=hint,
                ))

    return intents
