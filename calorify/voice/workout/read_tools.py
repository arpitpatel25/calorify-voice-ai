"""Read-only tools for the Conversation LLM (NEEDS_LLM path).

Three tools that query the database for historical data:
- query_history: past session data for an exercise
- query_pr: personal record for any exercise
- compare_sessions: compare current vs past performance

These are the only tools in the workout pipeline. They never mutate state.
All return dicts that get JSON-serialized and fed back to the LLM.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.database import Database

logger = logging.getLogger(__name__)

# Common exercise name aliases for fuzzy matching
_EXERCISE_ALIASES: dict[str, list[str]] = {
    "bench press": ["bench", "flat bench", "barbell bench press", "flat barbell bench press", "bb bench"],
    "squat": ["back squat", "barbell squat", "bb squat", "squats"],
    "deadlift": ["conventional deadlift", "dl", "deadlifts"],
    "overhead press": ["ohp", "shoulder press", "military press", "standing press"],
    "pull-ups": ["pull ups", "pullups", "chin-ups", "chin ups", "chinups"],
    "romanian deadlift": ["rdl", "stiff leg deadlift", "sldl"],
    "incline bench": ["incline bench press", "incline dumbbell press", "incline db press"],
    "cable flies": ["cable flyes", "cable fly", "cable crossover"],
    "tricep pushdowns": ["tricep pushdown", "pushdowns", "tri pushdowns"],
    "barbell curls": ["bb curls", "barbell curl", "standing curls"],
}


def _build_fuzzy_pattern(exercise_name: str) -> str:
    """Build a regex pattern that matches the exercise name and common aliases."""
    name_lower = exercise_name.lower().strip()

    # Collect all patterns to match
    patterns = [re.escape(name_lower)]

    # Check if the input matches any alias group
    for canonical, aliases in _EXERCISE_ALIASES.items():
        all_names = [canonical] + aliases
        if name_lower in [n.lower() for n in all_names]:
            patterns.extend(re.escape(n) for n in all_names)
            break

    return "|".join(patterns)


def _fuzzy_match(query: str, candidate: str) -> bool:
    """Check if query fuzzy-matches candidate exercise name."""
    q = query.lower().strip()
    c = candidate.lower().strip()

    # Exact match
    if q == c:
        return True

    # Containment (min 4 chars to avoid false positives)
    if len(q) >= 4 and (q in c or c in q):
        return True

    # Alias match
    for canonical, aliases in _EXERCISE_ALIASES.items():
        all_names = [n.lower() for n in [canonical] + aliases]
        if q in all_names and c in all_names:
            return True

    return False


async def execute_read_tool(
    name: str,
    args: dict[str, Any],
    *,
    db: Database,
    user_id: str,
) -> dict[str, Any]:
    """Execute a read-only tool by name.

    This is the tool_executor callable passed to WorkoutConversationLLM.
    All DB queries run in a thread via asyncio.to_thread to avoid
    blocking the event loop (PyMongo is synchronous).

    Args:
        name: Tool name (query_history, query_pr, compare_sessions).
        args: Tool arguments from the LLM.
        db: MongoDB database instance.
        user_id: Current user ID.

    Returns:
        Result dict to be fed back to the LLM.
    """
    import asyncio

    handlers = {
        "query_history": _query_history,
        "query_pr": _query_pr,
        "compare_sessions": _compare_sessions,
    }

    handler = handlers.get(name)
    if handler is None:
        logger.warning("[READ-TOOLS] Unknown tool: %s", name)
        return {"error": f"Unknown tool: {name}"}

    try:
        return await asyncio.to_thread(handler, db=db, user_id=user_id, **args)
    except Exception:
        logger.exception("[READ-TOOLS] Tool execution failed: %s", name)
        return {"error": f"Failed to execute {name}"}


def _query_history(
    *,
    db: Database,
    user_id: str,
    exercise_name: str,
    lookback_days: int = 30,
) -> dict[str, Any]:
    """Look up past training session data for an exercise.

    Queries TrainingEvent collection for events containing the exercise,
    returns the most recent entries with dates and performance data.
    """
    # Anchor the lookback on the user's local today so "last 30 days"
    # means 30 user-local days, not 30 UTC days (30d × 14h drift can
    # otherwise include/exclude events at the boundary).
    from calorify.core.utils import user_local_day_bounds

    today_start, _ = user_local_day_bounds(user_id, db)
    cutoff = today_start - timedelta(days=min(lookback_days, 90))

    try:
        # Query training events that mention this exercise (with fuzzy matching)
        fuzzy_pattern = _build_fuzzy_pattern(exercise_name)
        pipeline = [
            {
                "$match": {
                    "user_id": user_id,
                    "event_date": {"$gte": cutoff},
                    "$or": [
                        {"strength_data.exercises.exercise_name": {
                            "$regex": fuzzy_pattern, "$options": "i"
                        }},
                        {"training_name": {
                            "$regex": fuzzy_pattern, "$options": "i"
                        }},
                        {"description": {
                            "$regex": fuzzy_pattern, "$options": "i"
                        }},
                    ],
                }
            },
            {"$sort": {"event_date": -1}},
            {"$limit": 10},
            {"$project": {
                "_id": 0,
                "event_date": 1,
                "training_type": 1,
                "training_name": 1,
                "rpe": 1,
                "duration_minutes": 1,
                "strength_data": 1,
                "cardio_data": 1,
                "sport_specific_data": 1,
            }},
        ]

        results = list(db["TrainingEvent"].aggregate(pipeline))

        # Convert datetimes to strings
        for doc in results:
            for key, val in doc.items():
                if isinstance(val, datetime):
                    doc[key] = val.isoformat()

        return {
            "exercise": exercise_name,
            "lookback_days": lookback_days,
            "sessions_found": len(results),
            "sessions": results,
        }

    except Exception:
        logger.exception("[READ-TOOLS] query_history failed for %s", exercise_name)
        return {"error": f"Failed to query history for {exercise_name}"}


def _query_pr(
    *,
    db: Database,
    user_id: str,
    exercise_name: str,
) -> dict[str, Any]:
    """Look up personal record for an exercise.

    Checks two sources:
    1. Routine PR fields (if the exercise is in a routine)
    2. Training memory (TrainingMemory collection)
    3. Historical training events (find the best performance)
    """
    pr_data: dict[str, Any] = {
        "exercise": exercise_name,
        "pr_found": False,
    }

    try:
        # Source 1: Check routines for PR data
        routine = db["Routine"].find_one(
            {
                "user_id": user_id,
                "blocks.steps.exercise_name": {"$regex": exercise_name, "$options": "i"},
            },
            {"blocks.steps.$": 1},
        )
        if routine:
            for block in routine.get("blocks", []):
                for step in block.get("steps", []):
                    if (
                        step.get("exercise_name", "").lower()
                        == exercise_name.lower()
                        and step.get("pr")
                    ):
                        pr_data["source"] = "routine"
                        pr_data["pr_found"] = True
                        pr_data.update(step["pr"])
                        # Convert datetimes
                        for key, val in pr_data.items():
                            if isinstance(val, datetime):
                                pr_data[key] = val.isoformat()
                        return pr_data

        # Source 2: Check training memory
        training_memory = db["TrainingMemory"].find_one(
            {"user_id": user_id},
            {"_id": 0},
        )
        if training_memory:
            # Search through templates for exercise PRs
            templates = training_memory.get("templates", {})
            for day_key, day_templates in templates.items():
                if not isinstance(day_templates, list):
                    continue
                for template in day_templates:
                    for ex in template.get("exercises", []):
                        if exercise_name.lower() in ex.get("exercise_name", "").lower():
                            if ex.get("typical_weight_kg"):
                                pr_data["source"] = "training_memory"
                                pr_data["pr_found"] = True
                                pr_data["typical_weight_kg"] = ex["typical_weight_kg"]
                                pr_data["typical_reps"] = ex.get("typical_reps")
                                return pr_data

        # Source 3: Find all-time best from historical events
        # Search ALL matching events and find the heaviest set across all of them
        matching_events = list(db["TrainingEvent"].find(
            {
                "user_id": user_id,
                "strength_data.exercises.exercise_name": {
                    "$regex": _build_fuzzy_pattern(exercise_name), "$options": "i"
                },
            },
            {"_id": 0, "event_date": 1, "strength_data": 1},
        ))

        if matching_events:
            best_weight = 0.0
            best_reps = 0
            best_date = None
            best_duration = None

            for event_doc in matching_events:
                event_date = event_doc.get("event_date")
                for ex in event_doc.get("strength_data", {}).get("exercises", []):
                    if not _fuzzy_match(exercise_name, ex.get("exercise_name", "")):
                        continue
                    for s in ex.get("sets", []):
                        w = s.get("weight_kg") or 0
                        r = s.get("reps") or 0
                        d = s.get("duration_seconds")
                        if w > best_weight or (w == best_weight and r > best_reps):
                            best_weight = w
                            best_reps = r
                            best_date = event_date
                        if d and (best_duration is None or d > best_duration):
                            best_duration = d

            if best_weight > 0 or best_duration:
                pr_data["source"] = "training_history"
                pr_data["pr_found"] = True
                if best_weight > 0:
                    pr_data["best_weight_kg"] = best_weight
                    pr_data["best_reps"] = best_reps
                if best_duration:
                    pr_data["best_duration_seconds"] = best_duration
                if best_date:
                    pr_data["achieved_at"] = (
                        best_date.isoformat()
                        if isinstance(best_date, datetime)
                        else str(best_date)
                    )

        return pr_data

    except Exception:
        logger.exception("[READ-TOOLS] query_pr failed for %s", exercise_name)
        return {"error": f"Failed to query PR for {exercise_name}"}


def _compare_sessions(
    *,
    db: Database,
    user_id: str,
    exercise_name: str,
    lookback_days: int = 30,
) -> dict[str, Any]:
    """Compare current session to past sessions for an exercise.

    Returns recent session data so the LLM can generate a comparison.
    The LLM has the current WorkoutState in context, so it only needs
    the historical data to compare against.
    """
    history = _query_history(
        db=db,
        user_id=user_id,
        exercise_name=exercise_name,
        lookback_days=lookback_days,
    )

    if history.get("error"):
        return history

    return {
        "exercise": exercise_name,
        "comparison_data": history.get("sessions", []),
        "sessions_compared": history.get("sessions_found", 0),
        "note": "Current session data is in WorkoutState context. Compare these historical sessions against it.",
    }
