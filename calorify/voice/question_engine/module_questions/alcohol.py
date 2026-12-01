"""
Alcohol module question generation.

Only generates questions on typical drinking days in the evening.
Respects the drinks_alcohol flag -- entirely inactive if false.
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


def check_alcohol_gaps(
    memory: Optional[Any],
    todays_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check for alcohol event gaps."""
    if not memory:
        return []

    baselines = memory.baselines
    if not hasattr(baselines, "drinks_alcohol"):
        return []

    # Hard skip if drinks_alcohol is False or None
    if not baselines.drinks_alcohol:
        return []

    # Module inactivity: if no alcohol events in 15+ days, skip
    if hasattr(baselines, "last_calculated") and baselines.last_calculated:
        from datetime import datetime, timezone
        last_calc = baselines.last_calculated
        if last_calc and last_calc.tzinfo is None:
            last_calc = last_calc.replace(tzinfo=timezone.utc)
        days_since = (datetime.now(timezone.utc) - last_calc).days
        if days_since > 15 and not todays_events:
            return []

    # Only on typical days
    typical_days = getattr(baselines, "typical_days", [])
    if not typical_days:
        return []

    day_name = shared_ctx.time_session.day_name.lower()
    if day_name not in [d.lower() for d in typical_days]:
        return []

    # Only in the evening (17:00+)
    now_min = _current_time_minutes(shared_ctx)
    if now_min < 17 * 60:
        return []

    # Already logged today -> skip
    if "alcohol" in shared_ctx.events_summary.today_modules_logged:
        return []

    return [QuestionIntent(
        source=IntentSource.EVENT_GAP,
        module="alcohol",
        data_needed="alcohol_intake",
        reason=f"Typical drinking day ({day_name}) in the evening, not logged",
        priority_tier=PriorityTier.LOW,
        framing=IntentFraming.OPEN_ENDED,
    )]
