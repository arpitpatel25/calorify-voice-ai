"""
Caffeine module question generation.

Checks caffeine intake against user's typical times and thresholds
from CaffeineMemory. Skips if module appears inactive.
"""

from __future__ import annotations

from typing import Any, Optional

from calorify.voice.question_engine.module_questions import (
    _current_time_minutes,
    _parse_time_to_minutes,
)
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)


def check_caffeine_gaps(
    memory: Optional[Any],
    todays_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check for caffeine event gaps."""
    # No baseline -> skip entirely (don't assume caffeine habits)
    if not memory:
        return []

    baselines = memory.baselines
    if not hasattr(baselines, "typical_first_caffeine") or not baselines.typical_first_caffeine:
        return []

    # Module inactivity: if no caffeine events in 15+ days, skip
    if hasattr(baselines, "last_calculated") and baselines.last_calculated:
        from datetime import datetime, timezone
        last_calc = baselines.last_calculated
        if last_calc and last_calc.tzinfo is None:
            last_calc = last_calc.replace(tzinfo=timezone.utc)
        days_since = (datetime.now(timezone.utc) - last_calc).days
        if days_since > 15 and not todays_events:
            return []

    intents: list[QuestionIntent] = []
    now_min = _current_time_minutes(shared_ctx)
    has_caffeine_today = "caffeine" in shared_ctx.events_summary.today_modules_logged

    # Morning caffeine check
    typical_first = _parse_time_to_minutes(baselines.typical_first_caffeine)
    if typical_first is not None and now_min > typical_first + 60 and not has_caffeine_today:
        intents.append(QuestionIntent(
            source=IntentSource.EVENT_GAP,
            module="caffeine",
            data_needed="morning_caffeine",
            reason="Past usual first caffeine time and none logged today",
            priority_tier=PriorityTier.MEDIUM,
            framing=IntentFraming.CONFIRMATION,
        ))

    # Afternoon caffeine check
    templates = memory.templates if hasattr(memory, "templates") else None
    if (
        templates
        and hasattr(templates, "afternoon_caffeine")
        and templates.afternoon_caffeine
        and now_min >= 14 * 60  # Past 2pm
    ):
        # Check if afternoon caffeine habit exists and not logged
        has_afternoon = any(
            h.status and (
                h.status.value if hasattr(h.status, "value") else h.status
            ) == "active"
            for h in templates.afternoon_caffeine
        )
        if has_afternoon and not _has_afternoon_caffeine(todays_events):
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="caffeine",
                data_needed="afternoon_caffeine",
                reason="Afternoon caffeine habit active but not logged, past 2pm",
                priority_tier=PriorityTier.MEDIUM,
                framing=IntentFraming.CONFIRMATION,
            ))

    # Evening caffeine check
    if (
        templates
        and hasattr(templates, "evening_caffeine")
        and templates.evening_caffeine
        and now_min >= 17 * 60  # Past 5pm
    ):
        has_evening = any(
            h.status and (
                h.status.value if hasattr(h.status, "value") else h.status
            ) == "active"
            for h in templates.evening_caffeine
        )
        if has_evening and not _has_evening_caffeine(todays_events):
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="caffeine",
                data_needed="evening_caffeine",
                reason="Evening caffeine habit active but not logged, past 5pm",
                priority_tier=PriorityTier.HIGH,
                framing=IntentFraming.CONFIRMATION,
            ))

    return intents


def _has_afternoon_caffeine(events: list[dict[str, Any]]) -> bool:
    """Check if any caffeine event today is in the afternoon (past noon)."""
    for evt in events:
        time_str = evt.get("time_consumed") or evt.get("caffeine_time")
        if time_str:
            minutes = _parse_time_to_minutes(str(time_str))
            if minutes is not None and minutes >= 12 * 60:
                return True
    return False


def _has_evening_caffeine(events: list[dict[str, Any]]) -> bool:
    """Check if any caffeine event today is in the evening (past 5pm)."""
    for evt in events:
        time_str = evt.get("time_consumed") or evt.get("caffeine_time")
        if time_str:
            minutes = _parse_time_to_minutes(str(time_str))
            if minutes is not None and minutes >= 17 * 60:
                return True
    return False
