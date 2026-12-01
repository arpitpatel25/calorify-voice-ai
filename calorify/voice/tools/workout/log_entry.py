"""
log_entry — records a set/interval/lap/round for the current exercise.

Used when the user reports completing an activity:
    "10 reps at 60kg"
    "400m in 3:20"
    "5 minute drill"
    "3 sets of 10 at 60kg"  (bulk)
"""

from __future__ import annotations

from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import LiveEntry, WorkoutState
from calorify.voice.tools.executor import register_tool


def handle_log_entry(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Append one or more entries to the current exercise."""
    if workout_state is None:
        return {"error": "No active workout session.", "is_error": True}

    detail = params.get("detail", "")
    if not detail:
        return {"error": "Parameter 'detail' is required.", "is_error": True}

    exercise_name = params.get("exercise_name") or params.get("exercise") or workout_state.current_exercise

    # Coerce string→int (Groq/LLM often sends "7" instead of 7)
    rpe = params.get("rpe")
    if rpe is not None:
        try:
            rpe = int(rpe)
        except (ValueError, TypeError):
            rpe = None
        # Treat 0 as "not provided" — LiveEntry requires rpe >= 1
        if rpe is not None and rpe < 1:
            rpe = None

    bulk_count = params.get("count", 1)
    if bulk_count is not None:
        try:
            bulk_count = int(bulk_count)
        except (ValueError, TypeError):
            bulk_count = 1
    bulk_count = max(bulk_count or 1, 1)

    if not exercise_name:
        return {
            "error": "No current exercise. Use log_exercise_start first.",
            "is_error": True,
        }

    # Find or create the exercise
    target_exercise = None
    for ex in workout_state.exercises:
        if ex.name == exercise_name:
            target_exercise = ex
            break

    if target_exercise is None:
        # Auto-create exercise if LLM didn't call log_exercise_start first
        from calorify.app.conversation.schema import LiveExercise

        target_exercise = LiveExercise(name=exercise_name)
        workout_state.exercises.append(target_exercise)
        workout_state.current_exercise = exercise_name
        workout_state.total_exercises += 1

    # Append entries (bulk support: "3 sets of 10 at 60kg")
    first_entry_number = len(target_exercise.entries) + 1
    for i in range(bulk_count):
        entry = LiveEntry(
            count=first_entry_number + i,
            detail=detail,
            rpe=rpe,
        )
        target_exercise.entries.append(entry)

    workout_state.total_entries += bulk_count

    return {
        "logged": True,
        "exercise": exercise_name,
        "entry_number": first_entry_number + bulk_count - 1,
        "entries_added": bulk_count,
        "total_entries": workout_state.total_entries,
    }


register_tool("log_entry", handle_log_entry)
