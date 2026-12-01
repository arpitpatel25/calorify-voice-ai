"""
Routine module schemas — Pydantic models for the ``Routine`` MongoDB collection.

A routine is a reusable workout template: an ordered sequence of exercises
grouped into blocks (warm-up, main, cooldown, etc.).  Routines are the
foundation of assist mode and can represent any training type.

Collection: ``Routine``

See: ``19_ROUTINE_SCHEMA.md`` for the full specification.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class PersonalRecord(BaseModel):
    """Denormalised personal record for a routine step.

    Cached on the step for quick access during voice sessions.
    Source of truth is the referenced ``TrainingEvent``.
    """

    value_weight: Optional[str] = None       # "100kg"
    value_reps: Optional[int] = None         # 8
    value_duration: Optional[str] = None     # "22:30", "3m 20s"
    value_distance: Optional[str] = None     # "5km"
    value_pace: Optional[str] = None         # "4:30/km"
    achieved_at: Optional[datetime] = None
    training_event_id: Optional[str] = None  # ObjectId as string
    conversation_id: Optional[str] = None    # nullable — manual logs won't have this


class RoutineStep(BaseModel):
    """A single exercise or activity within a routine block.

    Target fields are strings (not numbers) because users describe targets
    naturally: "8-12 reps", "bodyweight", "easy pace".  Structured numeric
    data is extracted into ``TrainingEvent`` at session end.
    """

    # Identity
    step_id: str = Field(default_factory=lambda: __import__('uuid').uuid4().hex[:8])
    exercise_name: str                         # "Bench Press", "400m Freestyle"
    order: int = 0                             # execution order within block

    # Targets — populate whichever apply, leave the rest None
    sets: Optional[int] = None                 # number of sets/rounds/intervals
    reps: Optional[str] = None                 # "8", "8-12", "to failure", "AMRAP"
    weight: Optional[str] = None               # "80kg", "bodyweight", "light band"
    duration: Optional[str] = None             # "5 min", "30s", "45 min"
    distance: Optional[str] = None             # "400m", "5km", "1 mile"
    pace: Optional[str] = None                 # "4:30/km", "easy", "race pace"
    rest_between_sets: Optional[str] = None    # "90s", "2 min" — rest between sets of SAME exercise
    rest_after_exercise: Optional[str] = None  # "2 min" — rest AFTER all sets, before next exercise
    intensity: Optional[str] = None            # "easy", "moderate", "hard", "max effort"
    notes: Optional[str] = None                # "keep elbows tucked", "easy freestyle"

    # Grouping
    superset_group: Optional[str] = None       # e.g. "A" — back-to-back with no rest

    # Personal record (denormalised)
    pr: Optional[PersonalRecord] = None


class RoutineBlock(BaseModel):
    """An ordered group of steps within a routine.

    Maps directly to ``LiveBlock`` in ``WorkoutState`` at session start.
    """

    name: str                                  # "Warm-up", "Main", "Cooldown"
    order: int = 0                             # execution order
    steps: list[RoutineStep] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main document
# ---------------------------------------------------------------------------


class Routine(BaseModel):
    """A user-created workout routine stored in the ``Routine`` collection.

    Follows the CRUD-only pattern (like Conversation), not the event module
    pattern.  Routines are not events — they are reusable templates.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    # Core identification
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # Routine metadata
    name: str
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)

    # Blocks — ordered groups of steps
    blocks: list[RoutineBlock] = Field(default_factory=list)

    # Usage tracking
    times_completed: int = 0
    last_used_at: Optional[datetime] = None

    # Soft delete
    is_archived: bool = False

    # Timestamps
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    # ------------------------------------------------------------------
    # MongoDB serialisation
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict."""
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct from a raw MongoDB document."""
        if doc is None:
            raise ValueError("Cannot construct Routine from None document")

        data = dict(doc)

        # ObjectId → str
        if "_id" in data:
            data["_id"] = str(data["_id"])
        if "user_id" in data and isinstance(data["user_id"], ObjectId):
            data["user_id"] = str(data["user_id"])

        return cls.model_validate(data)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @property
    def total_steps(self) -> int:
        """Total number of steps across all blocks."""
        return sum(len(block.steps) for block in self.blocks)

    def get_step_by_id(self, step_id: str) -> Optional[RoutineStep]:
        """Find a step by its step_id across all blocks."""
        for block in self.blocks:
            for step in block.steps:
                if step.step_id == step_id:
                    return step
        return None
