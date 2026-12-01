"""Workout-state intents — the LLM's only structured output.

The intent-extractor LLM produces one ``Intent`` per user utterance. The
reducer consumes it and mutates ``WorkoutState`` deterministically.

Design notes:
- Flat schema, optional fields. Keeps OpenAI structured-output simple and
  the LLM's job small.
- Exercise references are symbolic (``kind="current"`` / ``"next"`` /
  ``"by_name"``). The reducer resolves them against the live state — the
  LLM never has to know which exercise is currently active.
- The intent menu is bounded; everything a user can do to workout state
  maps to one of these. New intents are added explicitly (finite work),
  not invented at runtime.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class IntentType(str, Enum):
    # Set lifecycle
    START_SET = "start_set"
    FINISH_SET = "finish_set"
    MID_SET_DATA = "mid_set_data"
    MULTI_SET = "multi_set"
    CORRECT_SET = "correct_set"

    # Exercise lifecycle
    START_NEW_EXERCISE = "start_new_exercise"
    EXTEND_FINISHED = "extend_finished"
    SKIP_EXERCISE = "skip_exercise"
    ADVANCE = "advance"  # "move on / next" — affirmative answer to target-met gate

    # Targets
    MODIFY_TARGET = "modify_target"

    # Rest
    SET_AUTO_REST = "set_auto_rest"  # global preference
    SKIP_AUTO_REST_ONCE = "skip_auto_rest_once"  # one-shot

    # Activity timer (duration-based exercises)
    START_ACTIVITY_TIMER = "start_activity_timer"
    STOP_ACTIVITY_TIMER = "stop_activity_timer"

    # Clarification answers
    CLARIFICATION_AFFIRMATIVE = "clarification_affirmative"
    CLARIFICATION_NEGATIVE = "clarification_negative"
    CLARIFICATION_EXTEND = "clarification_extend"  # "one more set"
    CLARIFICATION_AMBIGUOUS = "clarification_ambiguous"

    # Workout lifecycle
    END_WORKOUT = "end_workout"

    # Anything that doesn't change state
    NO_OP = "no_op"


class RefKind(str, Enum):
    CURRENT = "current"
    NEXT = "next"
    BY_NAME = "by_name"


class ExerciseRef(BaseModel):
    """How the user pointed at an exercise.

    The reducer resolves this against live state — the LLM never has to
    know the active exercise's name. Use BY_NAME only when the user
    explicitly named one.
    """

    kind: RefKind = Field(description="How to interpret this reference")
    name: Optional[str] = Field(
        None, description="Exercise name when kind=by_name. Title-cased."
    )


class EntryData(BaseModel):
    """Numeric data extracted from the utterance. Mirrors state.Entry but
    as a Pydantic model so OpenAI can return it as structured output."""

    reps: Optional[int] = None
    weight_kg: Optional[float] = Field(
        None,
        description="Weight in kilograms. Convert lb if user spoke lb (1 lb = 0.4536 kg).",
    )
    duration_seconds: Optional[float] = None
    distance_m: Optional[float] = Field(
        None, description="Distance in meters. Convert km/mi if needed."
    )
    pace: Optional[str] = Field(None, description="Pace string e.g. '4:30/km'")
    heart_rate: Optional[int] = None
    power_watts: Optional[int] = None
    cadence: Optional[int] = None
    rpe: Optional[float] = Field(None, description="Rate of perceived exertion, 1-10")
    detail: Optional[str] = Field(
        None, description="Free-text overflow when no numeric field fits"
    )


class TargetData(BaseModel):
    """Modified target for MODIFY_TARGET intent."""

    set_count: Optional[int] = None
    reps: Optional[int] = None
    weight_kg: Optional[float] = None
    duration_seconds: Optional[float] = None
    distance_m: Optional[float] = None
    description: Optional[str] = None


class MultiSetData(BaseModel):
    """N identical sets reported in one utterance."""

    set_count: int = Field(ge=1, description="Number of sets reported")
    entry: EntryData = Field(description="Data common to all sets")


class Intent(BaseModel):
    """One classification of a user utterance.

    Most fields are optional and only used by certain intent types. The
    reducer asserts the required fields per type — the LLM is told what
    to fill where in the system prompt.
    """

    type: IntentType
    reason: str = Field(
        description="One sentence: what the LLM understood from the utterance. For debug + eval."
    )

    # Exercise / set targeting (used by most state-changing intents)
    exercise_ref: Optional[ExerciseRef] = None
    set_index: Optional[int] = Field(
        None,
        ge=1,
        description="1-based set index, when the user referenced a specific set.",
    )

    # Data payload (start_set / finish_set / mid_set_data / correct_set)
    entry: Optional[EntryData] = None

    # Multi-set (one utterance, several sets)
    multi: Optional[MultiSetData] = None

    # Target modification (modify_target)
    new_target: Optional[TargetData] = None

    # Rest preference (set_auto_rest)
    rest_seconds: Optional[int] = Field(
        None,
        ge=0,
        description="Seconds for auto-rest. 0 = disable.",
    )

    # New-exercise specifics (start_new_exercise — when the new one is ad-hoc)
    new_exercise_name: Optional[str] = Field(
        None, description="Name when starting an off-routine exercise."
    )
    is_ad_hoc: bool = Field(
        False, description="True if the new exercise is not in the original routine."
    )

    # Activity timer (start_activity_timer)
    activity_name: Optional[str] = Field(
        None, description="Display name for a duration-based activity."
    )
