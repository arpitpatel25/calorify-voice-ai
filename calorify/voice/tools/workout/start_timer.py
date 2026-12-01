"""
start_timer — starts a countdown rest timer.

Used when the user requests a timed rest:
    "2 minute rest"
    "90 seconds"
    "Timer for 3 minutes"

The actual async countdown (15-sec warning, timer-done alert) is handled
by the Timer Service in the voice pipeline.  This tool only updates the
workout state — the pipeline reads the state and manages the countdown.
"""

from __future__ import annotations

from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import TimerState, WorkoutState
from calorify.voice.tools.executor import register_tool

_MAX_TIMER_SECONDS = 600  # 10 minutes max


def handle_start_timer(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Start a countdown rest timer."""
    if workout_state is None:
        return {"error": "No active workout session.", "is_error": True}

    seconds = params.get("seconds", 0)
    # Coerce string→int (LLM often sends "30" instead of 30)
    try:
        seconds = int(seconds)
    except (ValueError, TypeError):
        return {"error": "Parameter 'seconds' must be a number.", "is_error": True}
    if seconds <= 0:
        return {"error": "Parameter 'seconds' must be a positive integer.", "is_error": True}

    seconds = min(seconds, _MAX_TIMER_SECONDS)

    # If a timer is already running, it gets replaced (old one cancelled)
    workout_state.active_timer = TimerState(seconds=seconds)

    return {
        "started": True,
        "seconds": seconds,
    }


register_tool("start_timer", handle_start_timer)
