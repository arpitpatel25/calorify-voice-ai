"""
Menstrual Cycle State — computes current cycle day, phase, and predictions.

Called from two places:
1. Nightly worker (after Job 1 memory refresh) — daily day/phase increment
2. Post-conversation worker — instant update when period_start is logged

Pure math. No LLM. No external calls.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

# Default cycle parameters (used when no history exists)
DEFAULT_CYCLE_LENGTH = 28
DEFAULT_PERIOD_DURATION = 5

# Phase boundaries as fraction of cycle length
# Menstrual: days 1-5 (period)
# Follicular: days 6 to ~day 13
# Ovulation: ~day 13-15 (narrow window)
# Luteal: ~day 16 to end


def update_cycle_state(user_id: str, db: Any, now: Optional[datetime] = None) -> dict:
    """Compute and store the current cycle state.

    Reads MenstrualCycleMemory baselines + recent period_start events,
    calculates current_day, current_phase, next_period_predicted,
    and writes back to MenstrualCycleMemory.current_cycle.

    "Today" is the user's local calendar day — off-by-one errors here
    shift the predicted next-period date on the Flutter cycle card by a
    full day for users in non-UTC timezones.

    Returns a summary dict.
    """
    from calorify.core.utils import user_local_day_bounds

    now = now or datetime.now(timezone.utc)
    # today = start of user's local day, expressed as a UTC instant.
    today, _ = user_local_day_bounds(user_id, db, now)

    # Read current memory
    memory = db["MenstrualCycleMemory"].find_one({"user_id": user_id})

    # Get average cycle length from baselines (or default)
    avg_cycle_length = DEFAULT_CYCLE_LENGTH
    avg_period_duration = DEFAULT_PERIOD_DURATION
    if memory and memory.get("baselines"):
        baselines = memory["baselines"]
        if baselines.get("average_cycle_length"):
            avg_cycle_length = baselines["average_cycle_length"]
        if baselines.get("average_period_duration"):
            avg_period_duration = baselines["average_period_duration"]

    # Find the most recent period_start event
    cycle_start = _find_current_cycle_start(user_id, db, memory)

    if cycle_start is None:
        logger.info(
            "[CYCLE-STATE] No period_start found for user %s, skipping",
            user_id,
        )
        return {"updated": False, "reason": "no_period_start_found"}

    # Ensure timezone-aware
    if cycle_start.tzinfo is None:
        cycle_start = cycle_start.replace(tzinfo=timezone.utc)

    # Calculate current day (1-indexed). Both sides of the subtraction
    # must be anchored on user-local midnight so the day count reflects
    # the user's calendar, not UTC. ``today`` was computed as the user's
    # local day start above; we project ``cycle_start`` to its own local
    # day start the same way.
    cycle_start_local, _ = user_local_day_bounds(user_id, db, cycle_start)
    current_day = (today - cycle_start_local).days + 1

    # If current_day exceeds avg cycle length significantly, the user may have
    # missed logging a new period. Cap at avg_cycle_length + 7 to avoid
    # showing "Day 45" indefinitely.
    if current_day > avg_cycle_length + 7:
        logger.warning(
            "[CYCLE-STATE] User %s: day %d exceeds cycle length %d by >7 days. "
            "Period may be missed.",
            user_id, current_day, avg_cycle_length,
        )

    # Determine current phase
    current_phase = _get_phase(current_day, avg_cycle_length, avg_period_duration)

    # Predict next period
    next_period = cycle_start + timedelta(days=avg_cycle_length)

    # Calculate cycle number (how many cycles we've tracked)
    cycle_number = _count_cycles(user_id, db)

    # Write to MenstrualCycleMemory.current_cycle
    update_data = {
        "current_cycle.started": cycle_start,
        "current_cycle.current_day": current_day,
        "current_cycle.current_phase": current_phase,
        "current_cycle.next_period_predicted": next_period,
        "current_cycle.cycle_number": cycle_number,
        "current_cycle.estimated_end": cycle_start + timedelta(days=avg_cycle_length),
        "updated_at": now,
    }

    if memory:
        db["MenstrualCycleMemory"].update_one(
            {"user_id": user_id},
            {"$set": update_data},
        )
    else:
        # Create memory document if it doesn't exist
        db["MenstrualCycleMemory"].insert_one({
            "user_id": user_id,
            "module": "menstrual_cycle",
            "baselines": {},
            "current_cycle": {
                "started": cycle_start,
                "current_day": current_day,
                "current_phase": current_phase,
                "next_period_predicted": next_period,
                "cycle_number": cycle_number,
                "estimated_end": cycle_start + timedelta(days=avg_cycle_length),
            },
            "created_at": now,
            "updated_at": now,
        })

    from calorify.core.utils import user_local_date_str

    logger.info(
        "[CYCLE-STATE] User %s: day %d, phase=%s, next_period=%s",
        user_id, current_day, current_phase,
        user_local_date_str(user_id, db, next_period),
    )

    return {
        "updated": True,
        "current_day": current_day,
        "current_phase": current_phase,
        "next_period_predicted": user_local_date_str(user_id, db, next_period),
        "cycle_start": user_local_date_str(user_id, db, cycle_start),
    }


def on_period_start(user_id: str, db: Any, event_date: datetime) -> dict:
    """Instant update when a period_start event is logged.

    Resets current_day to 1, phase to menstrual, recalculates prediction,
    and generates a new ``cycle_id`` (UUID) that identifies this cycle.
    Every subsequent menstrual event should be stamped with this cycle_id
    until the next period_start generates a new one.

    Returns the cycle state dict including ``cycle_id`` so callers can
    stamp it on the triggering event.
    """
    from uuid import uuid4

    if event_date.tzinfo is None:
        event_date = event_date.replace(tzinfo=timezone.utc)

    # Read baselines for avg cycle length
    memory = db["MenstrualCycleMemory"].find_one({"user_id": user_id})
    avg_cycle_length = DEFAULT_CYCLE_LENGTH
    if memory and memory.get("baselines", {}).get("average_cycle_length"):
        avg_cycle_length = memory["baselines"]["average_cycle_length"]

    next_period = event_date + timedelta(days=avg_cycle_length)
    cycle_number = _count_cycles(user_id, db)
    cycle_id = str(uuid4())

    update_data = {
        "current_cycle.cycle_id": cycle_id,
        "current_cycle.started": event_date,
        "current_cycle.current_day": 1,
        "current_cycle.current_phase": "menstrual",
        "current_cycle.next_period_predicted": next_period,
        "current_cycle.cycle_number": cycle_number,
        "current_cycle.estimated_end": event_date + timedelta(days=avg_cycle_length),
        "updated_at": datetime.now(timezone.utc),
    }

    db["MenstrualCycleMemory"].update_one(
        {"user_id": user_id},
        {"$set": update_data},
        upsert=True,
    )

    from calorify.core.utils import user_local_date_str

    logger.info(
        "[CYCLE-STATE] Period started for user %s on %s, cycle_id=%s, next predicted: %s",
        user_id,
        user_local_date_str(user_id, db, event_date),
        cycle_id,
        user_local_date_str(user_id, db, next_period),
    )

    return {
        "updated": True,
        "cycle_id": cycle_id,
        "current_day": 1,
        "current_phase": "menstrual",
        "next_period_predicted": user_local_date_str(user_id, db, next_period),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _find_current_cycle_start(
    user_id: str, db: Any, memory: Optional[dict],
) -> Optional[datetime]:
    """Find the start date of the current cycle.

    First checks memory.current_cycle.started, then falls back to
    the most recent period_start event.
    """
    # Check memory first
    if memory and memory.get("current_cycle", {}).get("started"):
        return memory["current_cycle"]["started"]

    # Fallback: find most recent period_start event
    event = db["MenstrualCycleEvent"].find_one(
        {
            "user_id": user_id,
            "event_type": "period_start",
            "deleted": {"$ne": True},
        },
        sort=[("event_date", -1)],
    )

    if event:
        return event.get("event_date")

    return None


def _get_phase(
    current_day: int, avg_cycle_length: int, period_duration: int,
) -> str:
    """Determine cycle phase from current day.

    Phases:
    - Menstrual: day 1 to period_duration (typically 1-5)
    - Follicular: period_duration+1 to ~mid cycle
    - Ovulation: ~mid cycle (2-3 day window)
    - Luteal: after ovulation to end of cycle
    """
    if current_day <= period_duration:
        return "menstrual"

    # Ovulation typically happens ~14 days before the END of the cycle
    ovulation_day = avg_cycle_length - 14
    follicular_end = ovulation_day - 1
    ovulation_end = ovulation_day + 2  # 3-day ovulation window

    if current_day <= follicular_end:
        return "follicular"
    if current_day <= ovulation_end:
        return "ovulation"
    return "luteal"


def _count_cycles(user_id: str, db: Any) -> int:
    """Count total period_start events for this user (= number of tracked cycles)."""
    return db["MenstrualCycleEvent"].count_documents(
        {
            "user_id": user_id,
            "event_type": "period_start",
            "deleted": {"$ne": True},
        },
    )
