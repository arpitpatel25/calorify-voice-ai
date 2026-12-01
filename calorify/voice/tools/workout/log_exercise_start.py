"""
log_exercise_start — marks the start of a new exercise or activity.

Used when the user switches to a new exercise:
    "Moving to squats"
    "Starting butterfly drills"
    "Bench press next"

In assist mode, matches against planned exercises in the current block
before creating new unplanned entries.
"""

from __future__ import annotations

from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import LiveExercise, WorkoutMode, WorkoutState
from calorify.voice.tools.executor import register_tool


def _find_planned_exercise(
    workout_state: WorkoutState,
    exercise_name: str,
) -> Optional[LiveExercise]:
    """Search the current block for a planned exercise matching the name.

    Matching priority:
      1. Exact match (case-insensitive)
      2. One name fully contains the other, but only when the shorter string
         is at least 4 characters (avoids false positives like "IM" matching
         "Treadmill Walk")

    Returns the first matching planned exercise, or None if no match.
    """
    block = workout_state.active_block
    if block is None:
        return None

    exercise_lower = exercise_name.lower().strip()

    # Pass 1: exact match
    for ex in block.exercises:
        if not ex.is_planned or ex.skipped:
            continue
        if exercise_lower == ex.name.lower():
            return ex

    # Pass 2: containment match (min 4-char overlap to avoid false positives)
    min_match_len = 4
    if len(exercise_lower) >= min_match_len:
        for ex in block.exercises:
            if not ex.is_planned or ex.skipped:
                continue
            planned_lower = ex.name.lower()
            if len(planned_lower) < min_match_len:
                continue
            if exercise_lower in planned_lower or planned_lower in exercise_lower:
                return ex

    return None


def handle_log_exercise_start(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Create a new exercise entry in the workout state."""
    if workout_state is None:
        return {"error": "No active workout session.", "is_error": True}

    exercise = params.get("exercise", "")
    if not exercise:
        return {"error": "Parameter 'exercise' is required.", "is_error": True}

    # Assist mode: match against planned exercises in the current block
    if workout_state.workout_mode == WorkoutMode.ASSIST:
        planned_ex = _find_planned_exercise(workout_state, exercise)

        if planned_ex is not None:
            # Found a matching planned exercise — set it as current
            workout_state.current_exercise = planned_ex.name
            workout_state.total_exercises += 1

            # Advance current_exercise_index to this exercise's position
            block = workout_state.active_block
            if block:
                for idx, ex in enumerate(block.exercises):
                    if ex is planned_ex:
                        workout_state.current_exercise_index = idx
                        break

            return {
                "exercise": planned_ex.name,
                "exercise_number": workout_state.total_exercises,
                "matched_planned": True,
                "routine_step_id": planned_ex.routine_step_id,
            }
        else:
            # No match — create unplanned exercise
            new_exercise = LiveExercise(name=exercise, is_planned=False)
            workout_state.exercises.append(new_exercise)
            workout_state.current_exercise = exercise
            workout_state.total_exercises += 1

            return {
                "exercise": exercise,
                "exercise_number": workout_state.total_exercises,
                "matched_planned": False,
            }

    # Ambient mode: always create a new exercise
    new_exercise = LiveExercise(name=exercise)
    workout_state.exercises.append(new_exercise)
    workout_state.current_exercise = exercise
    workout_state.total_exercises += 1

    return {
        "exercise": exercise,
        "exercise_number": workout_state.total_exercises,
    }


register_tool("log_exercise_start", handle_log_exercise_start)
