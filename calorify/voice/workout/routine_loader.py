"""Build a canonical WorkoutState from a Routine.

The Routine schema uses string targets ("8-12", "bodyweight", "5 min") for
natural authoring. This module parses what it can into numeric fields and
preserves the original string as ``description`` for the rest.
"""

from __future__ import annotations

import re
from typing import Optional

from calorify.app.routine.schema import Routine, RoutineStep

from calorify.voice.workout.state import (
    Exercise,
    ExerciseStatus,
    ExerciseTarget,
    WorkoutState,
)


_REPS_INT_RE = re.compile(r"^\s*(\d+)\s*$")
_REPS_RANGE_RE = re.compile(r"^\s*(\d+)\s*-\s*\d+\s*$")
_WEIGHT_KG_RE = re.compile(r"^\s*([\d.]+)\s*kg\s*$", re.IGNORECASE)
_WEIGHT_LB_RE = re.compile(r"^\s*([\d.]+)\s*lb\s*$", re.IGNORECASE)
_DURATION_MIN_RE = re.compile(r"^\s*([\d.]+)\s*min", re.IGNORECASE)
_DURATION_SEC_RE = re.compile(r"^\s*([\d.]+)\s*s(ec)?", re.IGNORECASE)
_DISTANCE_M_RE = re.compile(r"^\s*([\d.]+)\s*m\s*$", re.IGNORECASE)
_DISTANCE_KM_RE = re.compile(r"^\s*([\d.]+)\s*km\s*$", re.IGNORECASE)
_DISTANCE_MI_RE = re.compile(r"^\s*([\d.]+)\s*mi(le)?s?\s*$", re.IGNORECASE)


def _parse_reps(s: Optional[str]) -> Optional[int]:
    """Best-effort: '8' → 8, '8-12' → 8, anything else → None."""
    if not s:
        return None
    m = _REPS_INT_RE.match(s) or _REPS_RANGE_RE.match(s)
    return int(m.group(1)) if m else None


def _parse_weight_kg(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    m = _WEIGHT_KG_RE.match(s)
    if m:
        return float(m.group(1))
    m = _WEIGHT_LB_RE.match(s)
    if m:
        return round(float(m.group(1)) * 0.4536, 2)
    return None


def _parse_duration_seconds(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    m = _DURATION_MIN_RE.match(s)
    if m:
        return float(m.group(1)) * 60.0
    m = _DURATION_SEC_RE.match(s)
    if m:
        return float(m.group(1))
    return None


def _parse_distance_m(s: Optional[str]) -> Optional[float]:
    if not s:
        return None
    m = _DISTANCE_M_RE.match(s)
    if m:
        return float(m.group(1))
    m = _DISTANCE_KM_RE.match(s)
    if m:
        return float(m.group(1)) * 1000.0
    m = _DISTANCE_MI_RE.match(s)
    if m:
        return float(m.group(1)) * 1609.344
    return None


def _step_target(step: RoutineStep) -> ExerciseTarget:
    """Convert a routine step into a typed target, preserving the prose."""
    bits: list[str] = []
    if step.sets is not None:
        bits.append(f"{step.sets} sets")
    if step.reps:
        bits.append(f"of {step.reps}")
    if step.weight:
        bits.append(f"@ {step.weight}")
    if step.duration:
        bits.append(step.duration)
    if step.distance:
        bits.append(step.distance)
    if step.pace:
        bits.append(f"({step.pace})")
    description = " ".join(bits) if bits else None

    return ExerciseTarget(
        set_count=step.sets,
        reps=_parse_reps(step.reps),
        weight_kg=_parse_weight_kg(step.weight),
        duration_seconds=_parse_duration_seconds(step.duration),
        distance_m=_parse_distance_m(step.distance),
        description=description,
    )


def state_from_routine(routine: Optional[Routine]) -> WorkoutState:
    """Build the initial WorkoutState for a session.

    ``current_index`` is set to 0 (the first exercise) when the routine
    has at least one exercise, else None.
    """
    if routine is None:
        return WorkoutState()

    exercises: list[Exercise] = []
    for block in routine.blocks:
        for step in block.steps:
            exercises.append(
                Exercise(
                    name=step.exercise_name,
                    status=ExerciseStatus.PENDING,
                    target=_step_target(step),
                    routine_step_id=step.step_id,
                    notes=step.notes,
                    superset_group=step.superset_group,
                    is_planned=True,
                )
            )

    current_index = 0 if exercises else None
    if current_index is not None:
        exercises[0].status = ExerciseStatus.PENDING  # not started yet
    return WorkoutState(exercises=exercises, current_index=current_index)
