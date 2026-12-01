"""Render canonical WorkoutState into the text forms the rest of the
voice pipeline still expects.

This is back-compat scaffolding. The classifier and responder consume
text representations of current/finished/pending. Until those are
migrated to read from the canonical state directly, the reducer renders
out matching strings on every state change.
"""

from __future__ import annotations

from typing import Optional

from calorify.voice.workout.state import (
    Entry,
    Exercise,
    ExerciseStatus,
    ExerciseTarget,
    Set,
    SetStatus,
    WorkoutState,
)


def _target_phrase(t: ExerciseTarget) -> str:
    if t.description:
        return t.description
    bits: list[str] = []
    if t.set_count is not None:
        bits.append(f"{t.set_count} sets")
    if t.reps is not None:
        bits.append(f"of {t.reps}")
    if t.weight_kg is not None:
        bits.append(f"@ {t.weight_kg:g}kg")
    if t.duration_seconds is not None:
        bits.append(f"{t.duration_seconds:g}s")
    if t.distance_m is not None:
        bits.append(f"{t.distance_m:g}m")
    return " ".join(bits) if bits else "(no target)"


def _format_entry(e: Entry) -> str:
    """Render the per-set data shown inside per-set progress lines."""
    bits: list[str] = []
    if e.reps is not None:
        bits.append(f"{e.reps} reps")
    if e.weight_kg is not None:
        bits.append(f"@ {e.weight_kg:g}kg")
    if e.duration_seconds is not None:
        bits.append(f"{e.duration_seconds:g}s")
    if e.distance_m is not None:
        bits.append(f"{e.distance_m:g}m")
    if e.pace:
        bits.append(e.pace)
    if e.rpe is not None:
        bits.append(f"RPE {e.rpe:g}")
    if not bits and e.detail:
        bits.append(e.detail)
    return " ".join(bits)


def _format_set(s: Set) -> str:
    if s.status == SetStatus.IN_PROGRESS:
        body = _format_entry(s.entry)
        return f"set {s.index}: {body} (in progress)" if body else f"set {s.index}: in progress"
    if s.status == SetStatus.SKIPPED:
        return f"set {s.index}: (skipped)"
    body = _format_entry(s.entry)
    return f"set {s.index}: {body} (done)" if body else f"set {s.index}: done"


def render_current(ex: Optional[Exercise]) -> str:
    """The 'current_exercise' text block."""
    if ex is None:
        return "(no exercise)"
    target = _target_phrase(ex.target)
    if not ex.sets:
        return f"{ex.name} — target: {target} — not started yet"
    parts = [_format_set(s) for s in ex.sets]
    return f"{ex.name} — target: {target} — " + ", ".join(parts)


def render_finished(state: WorkoutState) -> str:
    """The 'finished' text block."""
    lines: list[str] = []
    for ex in state.exercises:
        if ex.status not in (ExerciseStatus.COMPLETED, ExerciseStatus.SKIPPED):
            continue
        if ex.status == ExerciseStatus.SKIPPED and not ex.sets:
            lines.append(f"{ex.name} — (skipped)")
            continue
        done_sets = [s for s in ex.sets if s.status == SetStatus.DONE]
        if done_sets:
            data_bits = ", ".join(_format_entry(s.entry) for s in done_sets if not s.entry.is_empty())
            lines.append(
                f"{ex.name} — {len(done_sets)} sets"
                + (f" ({data_bits})" if data_bits else "")
            )
        else:
            lines.append(f"{ex.name} — (skipped)")
    return "\n".join(lines) if lines else "(none yet)"


def render_pending(state: WorkoutState) -> str:
    """The 'pending' text block."""
    lines: list[str] = []
    for ex in state.exercises:
        if ex.status != ExerciseStatus.PENDING:
            continue
        # Skip the one that's already current
        if state.current is ex:
            continue
        lines.append(f"{ex.name} — {_target_phrase(ex.target)}")
    return "\n".join(lines) if lines else "(none)"


def render_routine(state: WorkoutState) -> str:
    """Full routine reference (read-only) — every exercise in order."""
    lines: list[str] = []
    for ex in state.exercises:
        if not ex.is_planned:
            continue
        lines.append(f"{ex.name} — {_target_phrase(ex.target)}")
    return "\n".join(lines) if lines else "(no routine)"
