"""
Per-module question generation -- Phase 1.

Each file handles one schedule-based module's gap detection logic.
Takes the module's memory + today's events + shared context and
returns a list of QuestionIntents.
"""

from __future__ import annotations

from typing import Any, Optional


def _parse_time_to_minutes(time_str: Optional[str]) -> Optional[int]:
    """Convert a time string to minutes since midnight.

    Supports: "9:00am", "13:00", "8:30pm", "21:00", "9am".
    Returns None on parse failure.
    """
    if not time_str:
        return None

    s = time_str.strip().lower()
    is_pm = "pm" in s
    is_am = "am" in s
    s = s.replace("am", "").replace("pm", "").strip()

    try:
        parts = s.split(":")
        hour = int(parts[0])
        minute = int(parts[1]) if len(parts) > 1 else 0

        if is_pm and hour != 12:
            hour += 12
        elif is_am and hour == 12:
            hour = 0

        return hour * 60 + minute
    except (ValueError, IndexError):
        return None


def _current_time_minutes(shared_ctx: Any) -> int:
    """Extract current time in minutes since midnight from shared context."""
    return shared_ctx.time_session.minutes_since_midnight


def _has_event_with_field(
    events: list[dict[str, Any]],
    field: str,
    value: Any,
) -> bool:
    """Check if any event in the list has field == value."""
    for evt in events:
        if evt.get(field) == value:
            return True
    return False


def _determine_framing(
    frequency_14d: Optional[int],
    status: Optional[str],
) -> str:
    """Determine intent framing based on template frequency and status.

    CONFIRMATION if freq >= 10 and status is established, else OPEN_ENDED.
    """
    from calorify.voice.question_engine.question_intents import IntentFraming

    if (
        frequency_14d is not None
        and frequency_14d >= 10
        and status in ("established", None)
    ):
        return IntentFraming.CONFIRMATION
    return IntentFraming.OPEN_ENDED
