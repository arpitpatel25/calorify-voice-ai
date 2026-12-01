"""
store_plan — stores the user's stated workout plan for the session.

Used when the user declares what they plan to do:
    "Today is chest and triceps, 4 exercises"
    "Going to do bench, incline, flys, and dips"
    "Just a quick leg day"

Plans are appended (not overwritten) so mid-session revisions are preserved.
"""

from __future__ import annotations

from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import TimestampedNote, WorkoutState
from calorify.voice.tools.executor import register_tool


def handle_store_plan(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Store the user's stated workout plan."""
    if workout_state is None:
        return {"error": "No active workout session.", "is_error": True}

    plan_text = params.get("plan_text", "")
    if not plan_text:
        return {"error": "Parameter 'plan_text' is required.", "is_error": True}

    workout_state.plans.append(TimestampedNote(text=plan_text))

    return {
        "stored": True,
        "plan": plan_text,
    }


register_tool("store_plan", handle_store_plan)
