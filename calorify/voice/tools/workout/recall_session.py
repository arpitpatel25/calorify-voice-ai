"""
recall_session — returns a formatted summary of the current workout session.

Used when the user asks about their progress:
    "What did I do so far?"
    "How many sets?"
    "How many exercises?"
    "What's left?"  (compared to stored plan)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import WorkoutState
from calorify.voice.tools.executor import register_tool


def handle_recall_session(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Build a summary of the current workout session."""
    if workout_state is None:
        return {"error": "No active workout session.", "is_error": True}

    include_plan = params.get("include_plan", False)

    # Calculate session duration
    duration_minutes = 0
    if workout_state.all_exercises:
        first_start = workout_state.all_exercises[0].started_at
        if first_start.tzinfo is None:
            first_start = first_start.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - first_start).total_seconds()
        duration_minutes = int(elapsed / 60)

    # Build exercise summaries
    exercise_lines: list[str] = []
    for i, ex in enumerate(workout_state.all_exercises, 1):
        entries_summary = []
        for entry in ex.entries:
            rpe_str = f", RPE {entry.rpe}" if entry.rpe else ""
            entries_summary.append(f"{entry.detail}{rpe_str}")

        entries_text = ", ".join(entries_summary) if entries_summary else "no entries"
        exercise_lines.append(
            f"{i}. {ex.name} — {len(ex.entries)} entries ({entries_text})"
        )

    summary_parts = [
        f"{workout_state.total_exercises} exercises, "
        f"{workout_state.total_entries} total entries, "
        f"{duration_minutes} minutes in.",
    ]

    if exercise_lines:
        summary_parts.append("")
        summary_parts.extend(exercise_lines)

    # Include plan comparison if requested
    if include_plan and workout_state.plans:
        latest_plan = workout_state.plans[-1].text
        summary_parts.append("")
        summary_parts.append(f'Plan: "{latest_plan}"')

    return {
        "summary": "\n".join(summary_parts),
        "total_exercises": workout_state.total_exercises,
        "total_entries": workout_state.total_entries,
        "duration_minutes": duration_minutes,
    }


register_tool("recall_session", handle_recall_session)
