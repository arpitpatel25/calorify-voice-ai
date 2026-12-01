"""
correct_entry — corrects a previous entry or exercise in the live session state.

Used when the user corrects themselves:
    "Actually that was 60kg not 50"
    "That was 12 reps on that last set"
    "Wait, that was incline not flat bench"
"""

from __future__ import annotations

from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import WorkoutState
from calorify.voice.tools.executor import register_tool


def handle_correct_entry(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Correct a field on a recent entry or exercise."""
    if workout_state is None:
        return {"error": "No active workout session.", "is_error": True}

    field = params.get("field", "")
    value = params.get("value", "")
    target = params.get("target", "last entry")

    if not field or not value:
        return {"error": "Both 'field' and 'value' are required.", "is_error": True}

    # Handle exercise name correction
    if field == "exercise_name":
        return _correct_exercise_name(workout_state, value, target)

    # Handle entry field corrections (detail, rpe)
    if field in ("detail", "rpe"):
        return _correct_entry_field(workout_state, field, value, target)

    return {
        "error": f"Unknown field: '{field}'. Use 'detail', 'rpe', or 'exercise_name'.",
        "is_error": True,
    }


def _correct_exercise_name(
    ws: WorkoutState,
    new_name: str,
    target: str,
) -> dict[str, Any]:
    """Correct an exercise name."""
    # Default: correct the current (most recent) exercise
    if not ws.exercises:
        return {"error": "No exercises to correct.", "is_error": True}

    exercise = ws.exercises[-1]  # Most recent
    old_name = exercise.name
    exercise.name = new_name

    # Update current_exercise if it was pointing to the old name
    if ws.current_exercise == old_name:
        ws.current_exercise = new_name

    return {
        "corrected": True,
        "field": "exercise_name",
        "old_value": old_name,
        "new_value": new_name,
        "target": f"exercise: {old_name}",
    }


def _correct_entry_field(
    ws: WorkoutState,
    field: str,
    value: Any,
    target: str,
) -> dict[str, Any]:
    """Correct a field on an entry (detail or rpe)."""
    # Find the most recent exercise with entries
    for exercise in reversed(ws.exercises):
        if exercise.entries:
            entry = exercise.entries[-1]  # Most recent entry
            old_value = getattr(entry, field)

            if field == "rpe":
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    return {"error": "RPE must be an integer (1-10).", "is_error": True}

            setattr(entry, field, value)

            return {
                "corrected": True,
                "field": field,
                "old_value": old_value,
                "new_value": value,
                "target": f"{exercise.name} entry {entry.count}",
            }

    return {"error": "No entries to correct.", "is_error": True}


register_tool("correct_entry", handle_correct_entry)
