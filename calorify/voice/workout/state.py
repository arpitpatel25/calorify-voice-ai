"""Canonical workout state — the source of truth.

Replaces the string-blob approach (current_exercise / finished / pending text)
with a typed object the reducer can mutate deterministically. The LLM never
rewrites this directly; it emits Intents, code applies them.

Design notes:
- A single ``exercises`` list holds everything in routine order. Status on
  each exercise tells you whether it's pending, in-progress, completed, or
  skipped. There are no parallel "finished" / "pending" lists — those are
  derived views.
- Set numbering is structural: ``len(sets)`` is the truth, not parsed from
  a string. Set indices are 1-based to match how users speak.
- Ad-hoc exercises (not in the original routine) are appended to the same
  list with ``is_planned=False``.
- Targets are typed where possible (set_count, reps, weight_kg) with a
  human-readable ``description`` fallback for non-numeric targets like
  "bodyweight" or "to failure".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Iterator, Literal, Optional


class SetStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    DONE = "done"
    SKIPPED = "skipped"


class ExerciseStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


@dataclass
class Entry:
    """Numeric data attached to a set. All fields optional — set what's known."""

    reps: Optional[int] = None
    weight_kg: Optional[float] = None
    duration_seconds: Optional[float] = None
    distance_m: Optional[float] = None
    pace: Optional[str] = None
    heart_rate: Optional[int] = None
    power_watts: Optional[int] = None
    cadence: Optional[int] = None
    rpe: Optional[float] = None
    detail: Optional[str] = None
    timestamp: Optional[datetime] = None

    def is_empty(self) -> bool:
        return all(
            getattr(self, f) is None
            for f in (
                "reps",
                "weight_kg",
                "duration_seconds",
                "distance_m",
                "pace",
                "heart_rate",
                "power_watts",
                "cadence",
                "rpe",
                "detail",
            )
        )


@dataclass
class Set:
    """One set within an exercise. ``index`` is 1-based."""

    index: int
    status: SetStatus
    entry: Entry = field(default_factory=Entry)

    def __post_init__(self) -> None:
        if self.index < 1:
            raise ValueError(f"Set.index must be 1-based, got {self.index}")


@dataclass
class ExerciseTarget:
    """Planned target for an exercise.

    ``description`` is the human-readable form ("bodyweight", "to failure",
    "5km in under 25min"). Numeric fields are populated where parseable.
    """

    set_count: Optional[int] = None
    reps: Optional[int] = None
    weight_kg: Optional[float] = None
    duration_seconds: Optional[float] = None
    distance_m: Optional[float] = None
    description: Optional[str] = None

    @classmethod
    def user_added(cls) -> "ExerciseTarget":
        return cls(description="(user-added)")


@dataclass
class Exercise:
    name: str
    status: ExerciseStatus = ExerciseStatus.PENDING
    target: ExerciseTarget = field(default_factory=ExerciseTarget)
    sets: list[Set] = field(default_factory=list)
    is_planned: bool = True
    routine_step_id: Optional[str] = None
    notes: Optional[str] = None
    superset_group: Optional[str] = None

    # ---------- derived views ----------

    def done_set_count(self) -> int:
        return sum(1 for s in self.sets if s.status == SetStatus.DONE)

    def in_progress_set(self) -> Optional[Set]:
        for s in self.sets:
            if s.status == SetStatus.IN_PROGRESS:
                return s
        return None

    def last_done_set(self) -> Optional[Set]:
        done = [s for s in self.sets if s.status == SetStatus.DONE]
        return done[-1] if done else None

    def target_met(self) -> bool:
        """True iff the routine target set-count has been hit."""
        if self.target.set_count is None:
            return False
        return self.done_set_count() >= self.target.set_count


ClarificationType = Literal["target_met_advance", "mid_set_switch"]


@dataclass
class ClarificationState:
    """Outstanding yes/no question waiting on the user.

    Mirrors the existing prompt protocol but lives as structured state in
    code, not as a hint to the LLM.
    """

    type: ClarificationType
    in_progress_exercise: str
    candidate_exercise: Optional[str]
    in_progress_set_index: int
    ask_count: int = 1


@dataclass
class WorkoutState:
    """The canonical workout-session state.

    A single ordered list of exercises plus a pointer to the current one.
    Everything else (finished, pending) is a derived view.
    """

    exercises: list[Exercise] = field(default_factory=list)
    current_index: Optional[int] = None
    auto_rest_seconds: Optional[int] = None
    awaiting_clarification: Optional[ClarificationState] = None

    # ---------- derived views ----------

    @property
    def current(self) -> Optional[Exercise]:
        if self.current_index is None:
            return None
        if 0 <= self.current_index < len(self.exercises):
            return self.exercises[self.current_index]
        return None

    def finished(self) -> list[Exercise]:
        return [e for e in self.exercises if e.status == ExerciseStatus.COMPLETED]

    def pending(self) -> list[Exercise]:
        return [e for e in self.exercises if e.status == ExerciseStatus.PENDING]

    def next_pending(self) -> Optional[Exercise]:
        """The first pending exercise after the current index, in routine order."""
        start = (self.current_index or -1) + 1
        for ex in self.exercises[start:]:
            if ex.status == ExerciseStatus.PENDING:
                return ex
        # Fall back: any pending anywhere (in case current_index is past the end).
        for ex in self.exercises:
            if ex.status == ExerciseStatus.PENDING:
                return ex
        return None

    def find_exercise(self, name: str) -> Optional[Exercise]:
        """Case-insensitive name lookup. Returns the first match."""
        needle = name.strip().casefold()
        for ex in self.exercises:
            if ex.name.casefold() == needle:
                return ex
        return None

    def index_of(self, exercise: Exercise) -> int:
        """Index of ``exercise`` in ``exercises``. Identity-based."""
        for i, ex in enumerate(self.exercises):
            if ex is exercise:
                return i
        raise ValueError(f"Exercise {exercise.name!r} not found in state")

    def iter_in_order(self) -> Iterator[Exercise]:
        return iter(self.exercises)
