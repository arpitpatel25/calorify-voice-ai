"""Pure reducer: (state, intent) → (new_state, side_effects).

This is where invariants live. The LLM never mutates state — it only
produces Intents. The reducer:

- Enforces target caps (no phantom extra sets without explicit extend).
- Resets entries on exercise transitions (no carry-over from old current).
- Blocks state-changing intents while a clarification gate is pending.
- Maintains exactly-one ``current_index`` and consistent ``status`` fields.
- Is single-writer: callers must NOT mutate state directly.

Side-effects (TTS hints, timer commands, skipped-exercise events) are
returned alongside the new state, not applied here. The caller (engine)
maps them onto actual TTS / timer service calls.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from typing import Optional

from calorify.voice.workout.intents import (
    EntryData,
    ExerciseRef,
    Intent,
    IntentType,
    MultiSetData,
    RefKind,
    TargetData,
)
from calorify.voice.workout.state import (
    ClarificationState,
    Entry,
    Exercise,
    ExerciseStatus,
    ExerciseTarget,
    Set,
    SetStatus,
    WorkoutState,
)

logger = logging.getLogger(__name__)


@dataclass
class ReducerResult:
    """What the reducer returns for one intent application."""

    state: WorkoutState
    intent_applied: bool = True
    clarification_speak: Optional[str] = None  # bypass-responder TTS
    skipped_exercise: Optional[str] = None     # UI event hint
    skip_auto_rest_once: bool = False
    activity_timer_start: Optional[str] = None  # name to start
    activity_timer_stop: bool = False
    auto_rest_seconds_changed: bool = False    # state.auto_rest_seconds was modified
    note: str = ""                             # one-sentence diagnostic


# ----------------------------------------------------------------------
# Public entry
# ----------------------------------------------------------------------


def apply(state: WorkoutState, intent: Intent) -> ReducerResult:
    """Apply one intent. Returns a NEW state — input is not mutated.

    The caller may swap its state reference for ``result.state`` after a
    successful apply, or keep its old reference if ``intent_applied=False``.
    """
    new_state = copy.deepcopy(state)
    handler = _DISPATCH.get(intent.type)
    if handler is None:
        return ReducerResult(state=new_state, intent_applied=False, note=f"no handler for {intent.type}")

    # Gate check — non-state-changing intents pass through.
    if new_state.awaiting_clarification is not None and intent.type not in _GATE_TRANSPARENT:
        gated = _resolve_through_gate(new_state, intent)
        if gated is not None:
            return gated
        # Fall through: intent resolves the gate implicitly (target_met implicit advance, etc.).
        # Handlers below check awaiting_clarification themselves where relevant.

    return handler(new_state, intent)


# ----------------------------------------------------------------------
# Resolution helpers
# ----------------------------------------------------------------------


def _resolve_exercise_ref(state: WorkoutState, ref: Optional[ExerciseRef]) -> Optional[Exercise]:
    if ref is None:
        return state.current
    if ref.kind == RefKind.CURRENT:
        return state.current
    if ref.kind == RefKind.NEXT:
        return state.next_pending()
    if ref.kind == RefKind.BY_NAME and ref.name:
        return state.find_exercise(ref.name)
    return None


def _entry_from_data(data: Optional[EntryData]) -> Entry:
    if data is None:
        return Entry()
    return Entry(
        reps=data.reps,
        weight_kg=data.weight_kg,
        duration_seconds=data.duration_seconds,
        distance_m=data.distance_m,
        pace=data.pace,
        heart_rate=data.heart_rate,
        power_watts=data.power_watts,
        cadence=data.cadence,
        rpe=data.rpe,
        detail=data.detail,
    )


def _target_from_data(data: TargetData) -> ExerciseTarget:
    return ExerciseTarget(
        set_count=data.set_count,
        reps=data.reps,
        weight_kg=data.weight_kg,
        duration_seconds=data.duration_seconds,
        distance_m=data.distance_m,
        description=data.description,
    )


def _next_set_index(ex: Exercise) -> int:
    return max((s.index for s in ex.sets), default=0) + 1


def _has_in_progress_set(ex: Exercise) -> bool:
    return ex.in_progress_set() is not None


def _maybe_target_met_gate(state: WorkoutState, ex: Exercise) -> Optional[str]:
    """If ``ex`` just hit target, set the clarification gate and return the
    speak string. Otherwise return None.
    """
    if not ex.target_met():
        return None
    candidate = state.next_pending()
    if candidate is None:
        # Last exercise — no advance gate, just acknowledgement
        state.awaiting_clarification = None
        return (
            f"{ex.done_set_count()} set(s) of {ex.name} done — that's the last exercise. "
            "Want to add another, or wrap up?"
        )
    state.awaiting_clarification = ClarificationState(
        type="target_met_advance",
        in_progress_exercise=ex.name,
        candidate_exercise=candidate.name,
        in_progress_set_index=ex.sets[-1].index if ex.sets else 0,
        ask_count=1,
    )
    return (
        f"{ex.done_set_count()} set(s) of {ex.name} done — "
        f"moving on to {candidate.name}, or one more set?"
    )


def _advance_to_next(state: WorkoutState) -> Optional[Exercise]:
    """Mark current as completed and move ``current_index`` to next pending.

    Returns the new current exercise (or None if routine done). Entries
    are NOT touched — completed exercises retain their set history.
    """
    cur = state.current
    if cur is not None:
        cur.status = ExerciseStatus.COMPLETED

    # Find next pending after current
    start = (state.current_index or -1) + 1
    for i, ex in enumerate(state.exercises[start:], start=start):
        if ex.status == ExerciseStatus.PENDING:
            state.current_index = i
            ex.status = ExerciseStatus.PENDING  # still pending until first set starts
            return ex
    state.current_index = None
    return None


# ----------------------------------------------------------------------
# Clarification gate
# ----------------------------------------------------------------------


# Intents that bypass the gate entirely (don't touch exercise state).
_GATE_TRANSPARENT = {
    IntentType.SET_AUTO_REST,
    IntentType.SKIP_AUTO_REST_ONCE,
    IntentType.NO_OP,
    IntentType.END_WORKOUT,
    IntentType.CLARIFICATION_AFFIRMATIVE,
    IntentType.CLARIFICATION_NEGATIVE,
    IntentType.CLARIFICATION_EXTEND,
    IntentType.CLARIFICATION_AMBIGUOUS,
}


def _resolve_through_gate(state: WorkoutState, intent: Intent) -> Optional[ReducerResult]:
    """When a gate is pending and a state-changing intent arrives.

    Returns a ReducerResult if the gate handles the intent (blocks or
    transforms it), or None to fall through to the regular handler
    (implicit advance case).
    """
    gate = state.awaiting_clarification
    assert gate is not None

    # IMPLICIT ADVANCE — utterance pivots to candidate exercise.
    # Detected when the intent references the candidate by name.
    if gate.type == "target_met_advance" and gate.candidate_exercise:
        ref = intent.exercise_ref
        if ref is not None and ref.kind == RefKind.BY_NAME and ref.name:
            if ref.name.casefold() == gate.candidate_exercise.casefold():
                # Auto-advance then fall through to apply the intent on new current.
                _advance_to_next(state)
                state.awaiting_clarification = None
                return None
        # start_new_exercise to the candidate also counts.
        if intent.type == IntentType.START_NEW_EXERCISE and intent.new_exercise_name:
            if intent.new_exercise_name.casefold() == gate.candidate_exercise.casefold():
                _advance_to_next(state)
                state.awaiting_clarification = None
                return None

    # AMBIGUOUS — bump ask_count, re-ask or default.
    if gate.ask_count < 2:
        gate.ask_count += 1
        speak = _re_ask_text(gate)
        return ReducerResult(
            state=state,
            intent_applied=False,
            clarification_speak=speak,
            note=f"gate pending ({gate.type}), re-ask #{gate.ask_count}",
        )

    # ask_count >= 2 — default to stay on current. Clear gate.
    state.awaiting_clarification = None
    return ReducerResult(
        state=state,
        intent_applied=False,
        clarification_speak=_default_text(gate),
        note=f"gate exhausted ({gate.type}), staying on current",
    )


def _re_ask_text(gate: ClarificationState) -> str:
    if gate.type == "target_met_advance":
        return f"Move to {gate.candidate_exercise}, or one more set of {gate.in_progress_exercise}?"
    return (
        f"Skip set {gate.in_progress_set_index} of {gate.in_progress_exercise} "
        f"and switch to {gate.candidate_exercise} — yes or no?"
    )


def _default_text(gate: ClarificationState) -> str:
    if gate.type == "target_met_advance":
        return f"I'll keep you on {gate.in_progress_exercise}. Say 'next' when you're ready to move on."
    return f"I'll keep you on {gate.in_progress_exercise}. Tell me when you're done or want to switch."


# ----------------------------------------------------------------------
# Handlers
# ----------------------------------------------------------------------


def _h_start_set(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None:
        return ReducerResult(state=state, intent_applied=False, note="no current exercise for start_set")

    if ex.status == ExerciseStatus.PENDING:
        ex.status = ExerciseStatus.IN_PROGRESS

    # If a set is already in progress, leave it (idempotent).
    if _has_in_progress_set(ex):
        return ReducerResult(state=state, intent_applied=False, note="set already in progress")

    new_set = Set(
        index=_next_set_index(ex),
        status=SetStatus.IN_PROGRESS,
        entry=_entry_from_data(intent.entry),
    )
    ex.sets.append(new_set)
    return ReducerResult(state=state, note=f"started set {new_set.index} of {ex.name}")


def _h_finish_set(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None:
        return ReducerResult(state=state, intent_applied=False, note="no current exercise for finish_set")

    if ex.status == ExerciseStatus.PENDING:
        ex.status = ExerciseStatus.IN_PROGRESS

    entry = _entry_from_data(intent.entry)

    # If there's an in-progress set, finish it. Else create+finish a new set.
    ip = ex.in_progress_set()
    if ip is not None:
        # Merge entry data (keep existing values where new is None).
        _merge_entry(ip.entry, entry)
        ip.status = SetStatus.DONE
        finished_set = ip
    else:
        new_set = Set(index=_next_set_index(ex), status=SetStatus.DONE, entry=entry)
        ex.sets.append(new_set)
        finished_set = new_set

    # Target-met gate
    speak = _maybe_target_met_gate(state, ex)
    return ReducerResult(
        state=state,
        clarification_speak=speak,
        note=f"finished set {finished_set.index} of {ex.name}",
    )


def _merge_entry(dst: Entry, src: Entry) -> None:
    """In-place merge — non-None src fields overwrite dst."""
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
        "timestamp",
    ):
        v = getattr(src, f)
        if v is not None:
            setattr(dst, f, v)


def _h_mid_set_data(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None:
        return ReducerResult(state=state, intent_applied=False, note="no current exercise for mid_set_data")
    ip = ex.in_progress_set()
    if ip is None:
        # Create one — user might be giving data without saying "starting"
        ip = Set(index=_next_set_index(ex), status=SetStatus.IN_PROGRESS, entry=Entry())
        ex.sets.append(ip)
        if ex.status == ExerciseStatus.PENDING:
            ex.status = ExerciseStatus.IN_PROGRESS
    _merge_entry(ip.entry, _entry_from_data(intent.entry))
    return ReducerResult(state=state, note=f"attached mid-set data to set {ip.index} of {ex.name}")


def _h_multi_set(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None or intent.multi is None:
        return ReducerResult(state=state, intent_applied=False, note="multi_set missing exercise or payload")
    if ex.status == ExerciseStatus.PENDING:
        ex.status = ExerciseStatus.IN_PROGRESS

    entry_data = _entry_from_data(intent.multi.entry)
    base_idx = _next_set_index(ex)
    for i in range(intent.multi.set_count):
        ex.sets.append(
            Set(
                index=base_idx + i,
                status=SetStatus.DONE,
                entry=copy.deepcopy(entry_data),
            )
        )

    speak = _maybe_target_met_gate(state, ex)
    return ReducerResult(
        state=state,
        clarification_speak=speak,
        note=f"logged {intent.multi.set_count} sets of {ex.name}",
    )


def _h_correct_set(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None:
        return ReducerResult(state=state, intent_applied=False, note="no exercise for correct_set")

    target_idx = intent.set_index
    if target_idx is None:
        last = ex.last_done_set()
        if last is None:
            return ReducerResult(state=state, intent_applied=False, note="no set to correct")
        target_idx = last.index

    for s in ex.sets:
        if s.index == target_idx:
            _merge_entry(s.entry, _entry_from_data(intent.entry))
            return ReducerResult(state=state, note=f"corrected set {target_idx} of {ex.name}")
    return ReducerResult(state=state, intent_applied=False, note=f"set {target_idx} not found")


def _h_start_new_exercise(state: WorkoutState, intent: Intent) -> ReducerResult:
    """Switch to a new exercise.

    If the current exercise has an in-progress set AND the user didn't
    explicitly mark it done, raise a mid_set_switch clarification.
    Otherwise complete the current and switch to the new one — entries
    auto-reset because the new exercise is a different object.
    """
    name = intent.new_exercise_name
    if not name:
        # Treat as advance if no name given
        return _h_advance(state, intent)

    cur = state.current
    if cur is not None and _has_in_progress_set(cur):
        # Guardrail clarification — don't lose the in-progress set silently
        state.awaiting_clarification = ClarificationState(
            type="mid_set_switch",
            in_progress_exercise=cur.name,
            candidate_exercise=name,
            in_progress_set_index=cur.in_progress_set().index,  # type: ignore[union-attr]
            ask_count=1,
        )
        speak = (
            f"You still have set {cur.in_progress_set().index} of {cur.name} in progress. "  # type: ignore[union-attr]
            f"Switch to {name} and skip that set, or finish?"
        )
        return ReducerResult(
            state=state,
            intent_applied=False,
            clarification_speak=speak,
            note="raised mid_set_switch gate",
        )

    # Locate or create the target exercise
    target = state.find_exercise(name)
    if target is not None:
        if target.status == ExerciseStatus.COMPLETED:
            return _h_extend_finished_inner(state, target)
        # Already in routine, just move pointer
        if cur is not None:
            cur.status = ExerciseStatus.COMPLETED
        state.current_index = state.index_of(target)
        target.status = ExerciseStatus.IN_PROGRESS if target.sets else ExerciseStatus.PENDING
        return ReducerResult(state=state, note=f"switched to {target.name}")

    # Ad-hoc exercise — append to list
    new_ex = Exercise(
        name=name,
        status=ExerciseStatus.PENDING,
        target=ExerciseTarget.user_added(),
        is_planned=not intent.is_ad_hoc and False,  # ad-hoc by construction here
    )
    new_ex.is_planned = False
    if cur is not None:
        cur.status = ExerciseStatus.COMPLETED
    state.exercises.append(new_ex)
    state.current_index = len(state.exercises) - 1
    return ReducerResult(state=state, note=f"started ad-hoc {name}")


def _h_extend_finished_inner(state: WorkoutState, ex: Exercise) -> ReducerResult:
    """Pull an already-completed exercise back to current with a new set."""
    cur = state.current
    if cur is not None and cur is not ex:
        cur.status = ExerciseStatus.COMPLETED
    ex.status = ExerciseStatus.IN_PROGRESS
    state.current_index = state.index_of(ex)
    new_set = Set(index=_next_set_index(ex), status=SetStatus.IN_PROGRESS)
    ex.sets.append(new_set)
    return ReducerResult(state=state, note=f"extending {ex.name} with set {new_set.index}")


def _h_extend_finished(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None:
        return ReducerResult(state=state, intent_applied=False, note="no target exercise for extend")
    return _h_extend_finished_inner(state, ex)


def _h_skip_exercise(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None:
        return ReducerResult(state=state, intent_applied=False, note="no exercise to skip")
    ex.status = ExerciseStatus.SKIPPED
    # If skipping current, advance to next pending
    if state.current is ex:
        _advance_to_next_after_skip(state)
    return ReducerResult(state=state, skipped_exercise=ex.name, note=f"skipped {ex.name}")


def _advance_to_next_after_skip(state: WorkoutState) -> None:
    start = (state.current_index or -1) + 1
    for i, ex in enumerate(state.exercises[start:], start=start):
        if ex.status == ExerciseStatus.PENDING:
            state.current_index = i
            return
    # Nothing left
    state.current_index = None


def _h_advance(state: WorkoutState, intent: Intent) -> ReducerResult:
    nxt = _advance_to_next(state)
    state.awaiting_clarification = None
    if nxt is None:
        return ReducerResult(state=state, note="routine complete")
    return ReducerResult(state=state, note=f"advanced to {nxt.name}")


def _h_modify_target(state: WorkoutState, intent: Intent) -> ReducerResult:
    ex = _resolve_exercise_ref(state, intent.exercise_ref)
    if ex is None or intent.new_target is None:
        return ReducerResult(state=state, intent_applied=False, note="modify_target missing exercise or target")
    new_t = _target_from_data(intent.new_target)
    # Merge: only non-None new fields overwrite
    for f in ("set_count", "reps", "weight_kg", "duration_seconds", "distance_m", "description"):
        v = getattr(new_t, f)
        if v is not None:
            setattr(ex.target, f, v)
    return ReducerResult(state=state, note=f"modified target on {ex.name}")


def _h_set_auto_rest(state: WorkoutState, intent: Intent) -> ReducerResult:
    if intent.rest_seconds is None:
        return ReducerResult(state=state, intent_applied=False, note="set_auto_rest missing seconds")
    state.auto_rest_seconds = intent.rest_seconds if intent.rest_seconds > 0 else 0
    return ReducerResult(
        state=state,
        auto_rest_seconds_changed=True,
        note=f"auto_rest_seconds={state.auto_rest_seconds}",
    )


def _h_skip_auto_rest_once(state: WorkoutState, intent: Intent) -> ReducerResult:
    return ReducerResult(state=state, skip_auto_rest_once=True, note="skip rest this set only")


def _h_start_activity_timer(state: WorkoutState, intent: Intent) -> ReducerResult:
    name = intent.activity_name or (state.current.name if state.current else None)
    if not name:
        return ReducerResult(state=state, intent_applied=False, note="no activity name")
    return ReducerResult(state=state, activity_timer_start=name, note=f"start activity timer for {name}")


def _h_stop_activity_timer(state: WorkoutState, intent: Intent) -> ReducerResult:
    return ReducerResult(state=state, activity_timer_stop=True, note="stop activity timer")


def _h_clarification_affirmative(state: WorkoutState, intent: Intent) -> ReducerResult:
    gate = state.awaiting_clarification
    if gate is None:
        return ReducerResult(state=state, intent_applied=False, note="affirmative without pending gate")

    if gate.type == "target_met_advance":
        nxt = _advance_to_next(state)
        state.awaiting_clarification = None
        speak = f"Moving on. Next up: {nxt.name}." if nxt else "Workout complete."
        return ReducerResult(state=state, clarification_speak=speak, note="advanced via affirmative")

    # mid_set_switch — skip in-progress set on current, move to candidate
    cur = state.current
    if cur is not None:
        ip = cur.in_progress_set()
        if ip is not None:
            ip.status = SetStatus.SKIPPED
        cur.status = ExerciseStatus.COMPLETED

    candidate = state.find_exercise(gate.candidate_exercise) if gate.candidate_exercise else None
    if candidate is None and gate.candidate_exercise:
        # Ad-hoc target
        candidate = Exercise(
            name=gate.candidate_exercise,
            status=ExerciseStatus.PENDING,
            target=ExerciseTarget.user_added(),
            is_planned=False,
        )
        state.exercises.append(candidate)
    if candidate is not None:
        state.current_index = state.index_of(candidate)
        candidate.status = ExerciseStatus.IN_PROGRESS if candidate.sets else ExerciseStatus.PENDING
    state.awaiting_clarification = None
    return ReducerResult(
        state=state,
        clarification_speak=(
            f"Got it, skipping set {gate.in_progress_set_index} and switching to {gate.candidate_exercise}."
        ),
        note="mid_set_switch affirmed",
    )


def _h_clarification_negative(state: WorkoutState, intent: Intent) -> ReducerResult:
    gate = state.awaiting_clarification
    state.awaiting_clarification = None
    if gate is None:
        return ReducerResult(state=state, intent_applied=False, note="negative without pending gate")
    if gate.type == "mid_set_switch":
        speak = f"Got it, finishing {gate.in_progress_exercise} first."
    else:
        speak = f"I'll keep you on {gate.in_progress_exercise}. Say 'next' when you're ready."
    return ReducerResult(state=state, clarification_speak=speak, note="gate negative")


def _h_clarification_extend(state: WorkoutState, intent: Intent) -> ReducerResult:
    gate = state.awaiting_clarification
    if gate is None or gate.type != "target_met_advance":
        return ReducerResult(state=state, intent_applied=False, note="extend without target_met gate")
    cur = state.current
    if cur is None:
        return ReducerResult(state=state, intent_applied=False, note="no current to extend")
    new_set = Set(index=_next_set_index(cur), status=SetStatus.IN_PROGRESS)
    cur.sets.append(new_set)
    state.awaiting_clarification = None
    return ReducerResult(
        state=state,
        clarification_speak=f"Got it, one more set of {cur.name}.",
        note=f"extended {cur.name} with set {new_set.index}",
    )


def _h_clarification_ambiguous(state: WorkoutState, intent: Intent) -> ReducerResult:
    gate = state.awaiting_clarification
    if gate is None:
        return ReducerResult(state=state, intent_applied=False, note="ambiguous without pending gate")
    if gate.ask_count < 2:
        gate.ask_count += 1
        return ReducerResult(
            state=state,
            intent_applied=False,
            clarification_speak=_re_ask_text(gate),
            note=f"re-ask #{gate.ask_count}",
        )
    state.awaiting_clarification = None
    return ReducerResult(
        state=state,
        intent_applied=False,
        clarification_speak=_default_text(gate),
        note="gate exhausted",
    )


def _h_end_workout(state: WorkoutState, intent: Intent) -> ReducerResult:
    cur = state.current
    if cur is not None and cur.status == ExerciseStatus.IN_PROGRESS:
        cur.status = ExerciseStatus.COMPLETED
    state.current_index = None
    state.awaiting_clarification = None
    return ReducerResult(state=state, note="workout ended")


def _h_no_op(state: WorkoutState, intent: Intent) -> ReducerResult:
    return ReducerResult(state=state, intent_applied=False, note="no-op")


_DISPATCH = {
    IntentType.START_SET: _h_start_set,
    IntentType.FINISH_SET: _h_finish_set,
    IntentType.MID_SET_DATA: _h_mid_set_data,
    IntentType.MULTI_SET: _h_multi_set,
    IntentType.CORRECT_SET: _h_correct_set,
    IntentType.START_NEW_EXERCISE: _h_start_new_exercise,
    IntentType.EXTEND_FINISHED: _h_extend_finished,
    IntentType.SKIP_EXERCISE: _h_skip_exercise,
    IntentType.ADVANCE: _h_advance,
    IntentType.MODIFY_TARGET: _h_modify_target,
    IntentType.SET_AUTO_REST: _h_set_auto_rest,
    IntentType.SKIP_AUTO_REST_ONCE: _h_skip_auto_rest_once,
    IntentType.START_ACTIVITY_TIMER: _h_start_activity_timer,
    IntentType.STOP_ACTIVITY_TIMER: _h_stop_activity_timer,
    IntentType.CLARIFICATION_AFFIRMATIVE: _h_clarification_affirmative,
    IntentType.CLARIFICATION_NEGATIVE: _h_clarification_negative,
    IntentType.CLARIFICATION_EXTEND: _h_clarification_extend,
    IntentType.CLARIFICATION_AMBIGUOUS: _h_clarification_ambiguous,
    IntentType.END_WORKOUT: _h_end_workout,
    IntentType.NO_OP: _h_no_op,
}
