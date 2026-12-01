"""Pre-workout handoff schema.

Structured data that flows from the Conversation Engine (pre-workout)
to the Workout Engine.  This is the boundary between the two modules.

The Conversation Engine produces this when pre-workout is done.
The Workout Engine consumes it at startup.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class PreWorkoutHandoff(BaseModel):
    """Structured data flowing from Conversation Engine to Workout Engine."""

    # Routine selection (one of three scenarios):
    # 1. User selected via UI before call → routine_id set
    # 2. User mentioned during pre-workout → routine_id resolved
    # 3. Nothing selected → routine_id is None, workout starts in ambient mode
    routine_id: Optional[str] = None

    # Context gathered during pre-workout conversation
    context_notes: list[str] = Field(default_factory=list)  # injuries, preferences, focus areas
    readiness: dict[str, Any] = Field(default_factory=dict)  # energy level, sleep quality, soreness

    # Raw pre-workout summary (for optional LLM context seeding)
    summary: Optional[str] = None  # 1-2 sentence summary of pre-workout chat
