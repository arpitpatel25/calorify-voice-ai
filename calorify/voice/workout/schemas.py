"""Pydantic schemas for workout engine LLM responses.

Every LLM call in the workout engine returns structured output.
These schemas define the expected response shapes.

All models use explicit field types with descriptions — no dict[str, Any]
anywhere. This ensures OpenAI's structured output enforces the schema
recursively and the LLM cannot hallucinate invalid field values.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, List, Optional

from pydantic import BaseModel, Field


# ------------------------------------------------------------------
# Classifier
# ------------------------------------------------------------------


class ClassificationType(str, Enum):
    """Utterance classification types."""

    SILENT_LOG = "silent_log"
    NEEDS_LLM = "needs_llm"
    IGNORE = "ignore"


class ClassifierResult(BaseModel):
    """Response from the utterance classifier LLM."""

    classes: List[ClassificationType] = Field(description="One or more classification types")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence score 0-1")
    reasoning: str = Field(description="Brief explanation for debugging")


# ------------------------------------------------------------------
# Logging LLM (SILENT_LOG path) — proper nested models
# ------------------------------------------------------------------


class LLMEntry(BaseModel):
    """A single logged entry in the workout state (LLM response format)."""

    detail: Optional[str] = Field(None, description="Free-text description or overflow")
    reps: Optional[int] = Field(None, description="Number of reps")
    weight: Optional[str] = Field(None, description="Weight used, e.g. '80kg', 'bodyweight'")
    duration_seconds: Optional[float] = Field(None, description="Duration in seconds")
    distance: Optional[str] = Field(None, description="Distance, e.g. '400m', '5km'")
    pace: Optional[str] = Field(None, description="Pace, e.g. '4:30/km'")
    heart_rate: Optional[int] = Field(None, description="Heart rate in bpm")
    power_watts: Optional[int] = Field(None, description="Power in watts")
    cadence: Optional[int] = Field(None, description="Cadence in rpm or spm")
    rpe: Optional[float] = Field(None, description="Rate of perceived exertion 1-10")
    timestamp: Optional[str] = Field(None, description="ISO timestamp string")


class LLMExercise(BaseModel):
    """An exercise in the workout state (LLM response format)."""

    name: str = Field(description="Exercise name")
    entries: List[LLMEntry] = Field(default_factory=list, description="Logged entries for this exercise")
    notes: Optional[str] = Field(None, description="Exercise-level observations")
    routine_step_id: Optional[str] = Field(None, description="Links to routine template step")
    is_planned: bool = Field(True, description="Whether this exercise was in the routine")
    skipped: bool = Field(False, description="Whether user skipped this exercise")
    superset_group: Optional[str] = Field(None, description="Superset group label")
    target_description: Optional[str] = Field(None, description="Target from routine")


class BlockStatus(str, Enum):
    """Status of a workout block."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class LLMBlock(BaseModel):
    """A workout block (LLM response format)."""

    name: str = Field(description="Block name, e.g. 'Warm-up', 'Main', 'Cooldown'")
    status: BlockStatus = Field(description="Block status")
    exercises: List[LLMExercise] = Field(default_factory=list, description="Exercises in this block")


class LoggingLLMResult(BaseModel):
    """Response from the Logging LLM.

    Contains the full updated workout state as proper nested objects
    (not a JSON string). OpenAI enforces the schema recursively so
    every field is guaranteed to be valid.

    Fields that the engine manages (active_timer, active_stopwatch,
    tool_log, phase, end_trigger) are excluded — the LLM only updates
    workout progress fields.
    """

    blocks: List[LLMBlock] = Field(description="All workout blocks with exercises and entries")
    current_exercise: Optional[str] = Field(None, description="Name of the current exercise")
    current_block_index: int = Field(0, description="Index of the active block")
    current_exercise_index: int = Field(0, description="Index of the current exercise within the block")
    total_entries: int = Field(0, description="Total entries logged across all exercises")
    total_exercises: int = Field(0, description="Total exercises started")
    response_text: Optional[str] = Field(None, description="Spoken text for transitions, null for beep only")


# ------------------------------------------------------------------
# Service Actions (LLM-routed)
# ------------------------------------------------------------------


class ServiceActionType(str, Enum):
    """Actions the LLM can trigger on workout services."""

    START_TIMER = "start_timer"
    CANCEL_TIMER = "cancel_timer"
    START_STOPWATCH = "start_stopwatch"
    STOP_STOPWATCH = "stop_stopwatch"


class ServiceActionRequest(BaseModel):
    """A service action requested by the LLM alongside its spoken response."""

    action: ServiceActionType = Field(description="The service action to execute")
    seconds: Optional[int] = Field(
        None, description="Duration in seconds (for start_timer only)"
    )
