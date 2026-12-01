"""
Supplements module question generation.

Checks each usual supplement against what's been logged today,
using typical_timing, frequency, and status from UsualSupplement entries.
Skips if user has no supplement routine.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from calorify.voice.question_engine.module_questions import _current_time_minutes
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)

# Timing -> (minimum minutes since midnight, data_needed label)
_TIMING_GATES = {
    "morning": 10 * 60,       # 10am
    "afternoon": 13 * 60,     # 1pm
    "evening": 17 * 60,       # 5pm
    "with_meal": 10 * 60,     # 10am (at least one meal expected)
    "pre_workout": None,      # gated by training, not time
    "post_workout": None,     # gated by training, not time
}


def check_supplements_gaps(
    memory: Optional[Any],
    todays_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check for supplement event gaps using usual_supplements."""
    if not memory:
        return []

    templates = memory.templates if hasattr(memory, "templates") else None
    if not templates:
        return []

    usual = getattr(templates, "usual_supplements", [])
    if not usual:
        return []

    now_min = _current_time_minutes(shared_ctx)
    logged = _get_logged_supplement_names(todays_events)
    has_training = "training" in shared_ctx.events_summary.today_modules_logged
    workout_expected = _is_workout_expected_today(shared_ctx)

    # Group missing supplements by timing for grouped intents
    missing_by_timing: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for supp in usual:
        name = supp.supplement_name if hasattr(supp, "supplement_name") else supp.get("supplement_name", "")
        if not name:
            continue

        # Skip if already logged today
        if name.lower() in logged:
            continue

        # Skip lapsed supplements
        status = _get_status(supp)
        if status == "lapsed":
            continue

        timing = _get_timing(supp)
        if not timing:
            timing = "morning"  # default if unspecified

        # Time gate check
        if not _passes_time_gate(timing, now_min, has_training, workout_expected):
            continue

        freq = _get_frequency(supp)
        missing_by_timing[timing].append({
            "name": name,
            "status": status,
            "frequency_14d": freq,
        })

    # Build one intent per timing group
    intents: list[QuestionIntent] = []
    for timing, supplements in missing_by_timing.items():
        names = [s["name"] for s in supplements]
        # Use highest frequency in the group for priority/framing
        max_freq = max((s["frequency_14d"] or 0) for s in supplements)
        any_active = any(s["status"] == "active" for s in supplements)

        if any_active and max_freq >= 10:
            priority = PriorityTier.MEDIUM
            framing = IntentFraming.CONFIRMATION
        elif any_active:
            priority = PriorityTier.MEDIUM
            framing = IntentFraming.OPEN_ENDED
        else:
            priority = PriorityTier.LOW
            framing = IntentFraming.OPEN_ENDED

        intents.append(QuestionIntent(
            source=IntentSource.EVENT_GAP,
            module="supplements",
            data_needed=f"{timing}_supplements",
            reason=f"{timing.replace('_', ' ').capitalize()} supplements not logged: {', '.join(names)}",
            priority_tier=priority,
            framing=framing,
            memory_hint=", ".join(names),
        ))

    return intents


def _passes_time_gate(
    timing: str, now_min: int, has_training: bool, workout_expected: bool
) -> bool:
    """Check if the current time/context allows asking about this timing."""
    if timing in ("pre_workout", "post_workout"):
        return has_training or workout_expected
    min_time = _TIMING_GATES.get(timing)
    if min_time is not None:
        return now_min >= min_time
    return True


def _get_status(supp: Any) -> str:
    """Extract status string from a supplement entry."""
    status = getattr(supp, "status", None) if hasattr(supp, "status") else supp.get("status")
    if status and hasattr(status, "value"):
        return status.value
    return str(status) if status else "active"


def _get_timing(supp: Any) -> Optional[str]:
    """Extract typical_timing string from a supplement entry."""
    timing = getattr(supp, "typical_timing", None) if hasattr(supp, "typical_timing") else supp.get("typical_timing")
    if timing and hasattr(timing, "value"):
        return timing.value
    return str(timing) if timing else None


def _get_frequency(supp: Any) -> Optional[int]:
    """Extract frequency_14d from a supplement entry."""
    if hasattr(supp, "frequency_14d"):
        return supp.frequency_14d
    return supp.get("frequency_14d") if isinstance(supp, dict) else None


def _is_workout_expected_today(shared_ctx: Any) -> bool:
    """Check if a workout is expected today."""
    if shared_ctx.recent_workout and shared_ctx.recent_workout.minutes_ago is not None:
        return True
    return False


def _get_logged_supplement_names(events: list[dict[str, Any]]) -> set[str]:
    """Extract supplement names from today's events (lowercased)."""
    names: set[str] = set()
    for evt in events:
        name = evt.get("supplement_name") or evt.get("name")
        if name:
            names.add(name.lower())
        # Also check nested supplements_taken list
        for item in evt.get("supplements_taken", []):
            item_name = item.get("supplement_name") if isinstance(item, dict) else getattr(item, "supplement_name", None)
            if item_name:
                names.add(item_name.lower())
    return names
