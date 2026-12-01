"""
Post-workout TrainingMemory updater — maintains the PR records dict + streak.

Called from post_conversation_worker after a TrainingEvent is extracted
from a voice conversation, and from the manual create path in the
auto-CRUD route. Cheap: only touches the extracted event's exercises +
the TrainingMemory doc — no full-history scan.

The nightly job (nightly_memory_refresh or similar) should still recompute
these from scratch periodically to heal any drift (e.g., if a post-workout
update was skipped due to an exception).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.training.schema import (
    PRRecord,
    StreakSnapshot,
    TrainingEvent,
)

logger = logging.getLogger(__name__)

MEMORY_COLLECTION = "TrainingMemory"


# ---------------------------------------------------------------------------
# Normalization helper — used for PR dict keys so "Bench Press" and
# "bench press" and " Bench Press " all map to the same PR entry.
# ---------------------------------------------------------------------------


def _normalize_exercise_name(name: str) -> str:
    return (name or "").strip().lower()


# ---------------------------------------------------------------------------
# PR detection — scans the exercises in THIS TrainingEvent only, compares
# to cached PR records, upserts the new PR if any set beats the cached best.
# ---------------------------------------------------------------------------


def _extract_best_sets(event: TrainingEvent) -> dict[str, dict]:
    """For each exercise in this event, compute the best set by volume
    (weight × reps). Bodyweight-only sets (no weight) are ignored for
    PR tracking since a 10-rep bodyweight squat and a 50-rep bodyweight
    squat can't be meaningfully compared as "PRs" without more context.

    Returns: {normalized_name: {display_name, weight_kg, reps, volume, ...}}
    """
    best: dict[str, dict] = {}

    if event.strength_data is None or not event.strength_data.exercises:
        return best

    for exercise in event.strength_data.exercises:
        display_name = exercise.exercise_name or ""
        normalized = _normalize_exercise_name(display_name)
        if not normalized:
            continue

        best_for_this_exercise: Optional[dict] = None
        for s in exercise.sets or []:
            weight = s.weight_kg
            reps = s.reps
            # Skip sets without weight + reps — can't compute volume
            if not weight or not reps:
                continue
            volume = weight * reps
            if best_for_this_exercise is None or volume > best_for_this_exercise["volume"]:
                best_for_this_exercise = {
                    "display_name": display_name,
                    "weight_kg": float(weight),
                    "reps": int(reps),
                    "volume": float(volume),
                    "estimated_1rm": float(weight) * (1 + int(reps) / 30.0),
                }

        if best_for_this_exercise:
            best[normalized] = best_for_this_exercise

    return best


def update_pr_records_from_event(
    db: Database,
    user_id: str,
    event: TrainingEvent,
    event_id: Optional[str] = None,
) -> list[str]:
    """Compare this event's best sets against the cached PR records, upsert
    any new PRs.

    Returns the list of exercise names (display form) where a new PR was
    set — useful for downstream notifications.
    """
    best_per_exercise = _extract_best_sets(event)
    if not best_per_exercise:
        return []

    # Read existing PR records
    mem_doc = db[MEMORY_COLLECTION].find_one(
        {"user_id": user_id},
        {"pr_records": 1},
    )
    existing: dict = (mem_doc or {}).get("pr_records", {}) or {}

    new_prs: list[str] = []
    updates: dict[str, Any] = {}

    for normalized, candidate in best_per_exercise.items():
        prev = existing.get(normalized)
        is_new_pr = False

        if prev is None:
            # First time this exercise is logged with a measurable set
            is_new_pr = True
        else:
            prev_volume = float(prev.get("volume") or 0)
            if candidate["volume"] > prev_volume:
                is_new_pr = True

        if is_new_pr:
            pr_record = PRRecord(
                exercise_name=candidate["display_name"],
                weight_kg=candidate["weight_kg"],
                reps=candidate["reps"],
                volume=candidate["volume"],
                estimated_1rm=candidate["estimated_1rm"],
                achieved_at=event.event_date,
                training_event_id=event_id,
            )
            updates[f"pr_records.{normalized}"] = pr_record.model_dump(mode="json")
            new_prs.append(candidate["display_name"])

    if updates:
        updates["updated_at"] = datetime.now(timezone.utc)
        db[MEMORY_COLLECTION].update_one(
            {"user_id": user_id},
            {
                "$set": updates,
                "$setOnInsert": {
                    "user_id": user_id,
                    "module": "training",
                    "created_at": datetime.now(timezone.utc),
                },
            },
            upsert=True,
        )
        logger.info(
            "[TRAINING-MEMORY] Updated %d PR(s) for user %s: %s",
            len(new_prs), user_id, ", ".join(new_prs),
        )

    return new_prs


# ---------------------------------------------------------------------------
# Streak update — compares event_date to last_session_date.
# ---------------------------------------------------------------------------


def update_streak_from_event(
    db: Database,
    user_id: str,
    event: TrainingEvent,
) -> StreakSnapshot:
    """Increment/reset the streak based on the event's date.

    Rules:
    - Same day as last_session_date → no change (don't double-count same day)
    - Exactly next day → increment streak
    - Gap of 2+ days → reset streak to 1, new start = event_date
    - No prior session → streak = 1

    Uses user-local day boundaries so an IST user logging a workout at
    01:00 local (the next local day) correctly advances the streak even
    though UTC date would be the same as the prior session's UTC date.
    """
    from calorify.core.utils import user_local_date_str

    # Read current streak state
    mem_doc = db[MEMORY_COLLECTION].find_one(
        {"user_id": user_id}, {"streak": 1},
    )
    streak_raw = (mem_doc or {}).get("streak") or {}
    prev = StreakSnapshot(**streak_raw) if streak_raw else StreakSnapshot()

    event_local_date_str = user_local_date_str(user_id, db, event.event_date)

    if prev.last_session_date is None:
        # First ever session
        new_current = 1
        new_start = event.event_date
    else:
        prev_local_date_str = user_local_date_str(
            user_id, db, prev.last_session_date,
        )
        if prev_local_date_str == event_local_date_str:
            # Same local day — no change
            return prev
        # Compute the day-diff between the two local dates
        try:
            from datetime import date as date_type
            prev_d = date_type.fromisoformat(prev_local_date_str)
            curr_d = date_type.fromisoformat(event_local_date_str)
            delta_days = (curr_d - prev_d).days
        except ValueError:
            delta_days = 0

        if delta_days == 1:
            new_current = prev.current_streak + 1
            new_start = prev.current_streak_start_date or event.event_date
        elif delta_days <= 0:
            # Out-of-order event (logging a past workout) — don't break
            # the existing streak, just don't extend it.
            return prev
        else:
            # Gap of 2+ days — reset streak
            new_current = 1
            new_start = event.event_date

    # Update longest if beaten
    new_longest = prev.longest_streak
    new_longest_start = prev.longest_streak_start_date
    new_longest_end = prev.longest_streak_end_date
    if new_current > prev.longest_streak:
        new_longest = new_current
        new_longest_start = new_start
        new_longest_end = event.event_date

    snap = StreakSnapshot(
        current_streak=new_current,
        current_streak_start_date=new_start,
        longest_streak=new_longest,
        longest_streak_start_date=new_longest_start,
        longest_streak_end_date=new_longest_end,
        last_session_date=event.event_date,
    )

    db[MEMORY_COLLECTION].update_one(
        {"user_id": user_id},
        {
            "$set": {
                "streak": snap.model_dump(mode="json"),
                "updated_at": datetime.now(timezone.utc),
            },
            "$setOnInsert": {
                "user_id": user_id,
                "module": "training",
                "created_at": datetime.now(timezone.utc),
            },
        },
        upsert=True,
    )

    logger.info(
        "[TRAINING-MEMORY] Streak for user %s: current=%d (%s), longest=%d",
        user_id, snap.current_streak,
        new_start.date() if new_start else "?",
        snap.longest_streak,
    )

    return snap


# ---------------------------------------------------------------------------
# Routine completion counter — when the TrainingEvent came from a
# routine-driven voice session, bump Routine.times_completed.
# ---------------------------------------------------------------------------


def increment_routine_completion(
    db: Database,
    user_id: str,
    routine_id: str,
) -> None:
    """Increment the times_completed counter on a Routine and set
    last_used_at to now. Safe to call multiple times — Mongo $inc is
    atomic.
    """
    try:
        from bson import ObjectId
        oid = ObjectId(routine_id) if ObjectId.is_valid(routine_id) else routine_id

        result = db["Routine"].update_one(
            {"_id": oid, "user_id": user_id},
            {
                "$inc": {"times_completed": 1},
                "$set": {
                    "last_used_at": datetime.now(timezone.utc),
                    "updated_at": datetime.now(timezone.utc),
                },
            },
        )
        if result.matched_count > 0:
            logger.info(
                "[TRAINING-MEMORY] Incremented Routine %s completion for %s",
                routine_id, user_id,
            )
    except Exception:
        logger.warning(
            "[TRAINING-MEMORY] Failed to increment routine completion for %s/%s",
            user_id, routine_id, exc_info=True,
        )


# ---------------------------------------------------------------------------
# Public entry point — called after a TrainingEvent is created.
# ---------------------------------------------------------------------------


def on_training_event_created(
    db: Database,
    user_id: str,
    event: TrainingEvent,
    event_id: Optional[str] = None,
) -> dict[str, Any]:
    """Update all TrainingMemory-side caches after a new TrainingEvent.

    Returns a dict with the updates applied (for logging/response).
    Wrapped in try/except so any failure is non-fatal — the event is
    already stored, memory drift can be healed by the nightly job.
    """
    result: dict[str, Any] = {"prs": [], "streak": None, "routine_logged": False}

    try:
        new_prs = update_pr_records_from_event(db, user_id, event, event_id)
        result["prs"] = new_prs
    except Exception:
        logger.warning(
            "[TRAINING-MEMORY] PR update failed for user %s (non-fatal)",
            user_id, exc_info=True,
        )

    try:
        snap = update_streak_from_event(db, user_id, event)
        result["streak"] = {
            "current_streak": snap.current_streak,
            "longest_streak": snap.longest_streak,
        }
    except Exception:
        logger.warning(
            "[TRAINING-MEMORY] Streak update failed for user %s (non-fatal)",
            user_id, exc_info=True,
        )

    if event.routine_id:
        try:
            increment_routine_completion(db, user_id, event.routine_id)
            result["routine_logged"] = True
        except Exception:
            logger.warning(
                "[TRAINING-MEMORY] Routine increment failed for %s/%s (non-fatal)",
                user_id, event.routine_id, exc_info=True,
            )

    return result
