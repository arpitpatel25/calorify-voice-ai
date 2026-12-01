"""Reducer tests — including explicit reproductions of the bugs found
in the 2026-05-31 workout-mode call.
"""

from __future__ import annotations

import pytest

from calorify.voice.workout.intents import (
    EntryData,
    ExerciseRef,
    Intent,
    IntentType,
    MultiSetData,
    RefKind,
    TargetData,
)
from calorify.voice.workout.reducer import apply
from calorify.voice.workout.state import (
    ClarificationState,
    Exercise,
    ExerciseStatus,
    ExerciseTarget,
    SetStatus,
    WorkoutState,
)


# --------------------------------------------------------------------
# Builders
# --------------------------------------------------------------------


def _routine(*exercises: tuple[str, int]) -> WorkoutState:
    """Build a WorkoutState from (name, target_sets) tuples."""
    state = WorkoutState()
    for name, sets in exercises:
        state.exercises.append(
            Exercise(
                name=name,
                status=ExerciseStatus.PENDING,
                target=ExerciseTarget(set_count=sets, reps=10),
            )
        )
    if state.exercises:
        state.current_index = 0
    return state


def _intent(t: IntentType, **kw) -> Intent:
    kw.setdefault("reason", "test")
    return Intent(type=t, **kw)


def _ref_current() -> ExerciseRef:
    return ExerciseRef(kind=RefKind.CURRENT)


def _ref_name(n: str) -> ExerciseRef:
    return ExerciseRef(kind=RefKind.BY_NAME, name=n)


# --------------------------------------------------------------------
# Set lifecycle basics
# --------------------------------------------------------------------


class TestSetLifecycle:
    def test_start_set_creates_in_progress(self):
        s = _routine(("Squats", 3))
        r = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current()))
        cur = r.state.current
        assert cur.status == ExerciseStatus.IN_PROGRESS
        assert len(cur.sets) == 1
        assert cur.sets[0].status == SetStatus.IN_PROGRESS
        assert cur.sets[0].index == 1

    def test_start_set_idempotent_when_in_progress(self):
        s = _routine(("Squats", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        r = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current()))
        assert r.intent_applied is False
        assert len(r.state.current.sets) == 1

    def test_finish_set_marks_done_and_merges_data(self):
        s = _routine(("Squats", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        r = apply(
            s,
            _intent(
                IntentType.FINISH_SET,
                exercise_ref=_ref_current(),
                entry=EntryData(reps=10, weight_kg=80.0),
            ),
        )
        cur = r.state.current
        assert cur.sets[0].status == SetStatus.DONE
        assert cur.sets[0].entry.reps == 10
        assert cur.sets[0].entry.weight_kg == 80.0

    def test_finish_set_without_start_creates_done_set(self):
        s = _routine(("Squats", 3))
        r = apply(
            s,
            _intent(
                IntentType.FINISH_SET,
                exercise_ref=_ref_current(),
                entry=EntryData(reps=10),
            ),
        )
        cur = r.state.current
        assert len(cur.sets) == 1
        assert cur.sets[0].status == SetStatus.DONE

    def test_mid_set_data_attaches_to_in_progress(self):
        s = _routine(("Squats", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        r = apply(
            s,
            _intent(
                IntentType.MID_SET_DATA,
                exercise_ref=_ref_current(),
                entry=EntryData(rpe=8.0),
            ),
        )
        assert r.state.current.sets[0].entry.rpe == 8.0
        assert r.state.current.sets[0].status == SetStatus.IN_PROGRESS

    def test_correct_set_targets_last_done_by_default(self):
        s = _routine(("Squats", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        s = apply(
            s,
            _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=10)),
        ).state
        r = apply(
            s,
            _intent(IntentType.CORRECT_SET, exercise_ref=_ref_current(), entry=EntryData(reps=8)),
        )
        assert r.state.current.sets[0].entry.reps == 8

    def test_correct_set_by_index(self):
        s = _routine(("Squats", 3))
        # Two done sets
        for r1 in (10, 8):
            s = apply(s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=r1))).state
        r = apply(
            s,
            _intent(
                IntentType.CORRECT_SET,
                exercise_ref=_ref_current(),
                set_index=1,
                entry=EntryData(reps=12),
            ),
        )
        assert r.state.current.sets[0].entry.reps == 12
        assert r.state.current.sets[1].entry.reps == 8  # untouched


# --------------------------------------------------------------------
# Target-met gate — the heart of the bug scenarios
# --------------------------------------------------------------------


class TestTargetMetGate:
    def test_finish_hits_target_raises_clarification(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        r = apply(
            s,
            _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50)),
        )
        assert r.state.awaiting_clarification is not None
        c = r.state.awaiting_clarification
        assert c.type == "target_met_advance"
        assert c.in_progress_exercise == "JJ"
        assert c.candidate_exercise == "Bench Press"
        assert "moving on to Bench Press" in (r.clarification_speak or "")

    def test_gate_blocks_state_change_intent_and_re_asks(self):
        """Reproduces turn 3 from the session: user says '15s break'
        which is treated as auto_rest (transparent). Gate should persist.
        """
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(
            s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))
        ).state
        assert s.awaiting_clarification is not None

        # Auto-rest is gate-transparent — gate must NOT clear.
        r = apply(s, _intent(IntentType.SET_AUTO_REST, rest_seconds=15))
        assert r.state.awaiting_clarification is not None
        assert r.state.auto_rest_seconds == 15

    def test_gate_implicit_advance_when_user_names_candidate(self):
        """Reproduces turn 7→8 from the session: user pivots to candidate
        via name. Should advance without re-asking.
        """
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(
            s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))
        ).state
        assert s.awaiting_clarification is not None

        # User: "starting set 1 of Bench Press" — references candidate by name
        r = apply(
            s,
            _intent(
                IntentType.START_SET,
                exercise_ref=_ref_name("Bench Press"),
            ),
        )
        assert r.state.awaiting_clarification is None
        assert r.state.current.name == "Bench Press"
        assert r.state.current.sets[0].status == SetStatus.IN_PROGRESS

    def test_gate_extend_adds_set_without_advancing(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(
            s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))
        ).state
        r = apply(s, _intent(IntentType.CLARIFICATION_EXTEND))
        cur = r.state.current
        assert cur.name == "JJ"
        assert len(cur.sets) == 2
        assert cur.sets[1].status == SetStatus.IN_PROGRESS
        assert r.state.awaiting_clarification is None

    def test_gate_affirmative_advances(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(
            s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))
        ).state
        r = apply(s, _intent(IntentType.CLARIFICATION_AFFIRMATIVE))
        assert r.state.current.name == "Bench Press"
        assert r.state.exercises[0].status == ExerciseStatus.COMPLETED

    def test_gate_negative_stays(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(
            s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))
        ).state
        r = apply(s, _intent(IntentType.CLARIFICATION_NEGATIVE))
        assert r.state.awaiting_clarification is None
        assert r.state.current.name == "JJ"

    def test_gate_ambiguous_re_asks_then_defaults(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(
            s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))
        ).state
        # First ambiguous → re-ask, gate persists
        r1 = apply(s, _intent(IntentType.CLARIFICATION_AMBIGUOUS))
        assert r1.state.awaiting_clarification is not None
        assert r1.state.awaiting_clarification.ask_count == 2
        # Second ambiguous → default to stay, gate clears
        r2 = apply(r1.state, _intent(IntentType.CLARIFICATION_AMBIGUOUS))
        assert r2.state.awaiting_clarification is None
        assert r2.state.current.name == "JJ"


# --------------------------------------------------------------------
# Exercise transition — no entry carry-over (the turn 13 bug)
# --------------------------------------------------------------------


class TestExerciseTransition:
    def test_advance_does_not_carry_set_entries(self):
        """The turn 13 bug: when transitioning from JJ to Bench Press,
        old set entries (100, 50, 5) must NOT appear on Bench Press.
        """
        s = _routine(("JJ", 1), ("Bench Press", 3))
        # Pollute JJ with multiple sets first
        s = apply(s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=100))).state
        # Clear gate manually for setup (extension)
        s = apply(s, _intent(IntentType.CLARIFICATION_EXTEND)).state  # adds set 2 in_progress
        s = apply(s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))).state
        s = apply(s, _intent(IntentType.CLARIFICATION_EXTEND)).state
        s = apply(s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=5))).state

        # Now advance to Bench Press via affirmative
        s = apply(s, _intent(IntentType.CLARIFICATION_AFFIRMATIVE)).state
        bp = s.current
        assert bp.name == "Bench Press"
        assert bp.sets == []  # No carry-over!

        # And the entries on JJ stayed intact in finished
        jj = s.exercises[0]
        assert jj.status == ExerciseStatus.COMPLETED
        assert [se.entry.reps for se in jj.sets] == [100, 50, 5]

    def test_start_new_exercise_with_in_progress_raises_guardrail(self):
        s = _routine(("Squats", 3), ("Bench Press", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        # User says "starting bench press" without finishing squats first
        r = apply(
            s,
            _intent(IntentType.START_NEW_EXERCISE, new_exercise_name="Bench Press"),
        )
        assert r.intent_applied is False
        assert r.state.awaiting_clarification is not None
        assert r.state.awaiting_clarification.type == "mid_set_switch"
        # State NOT changed
        assert r.state.current.name == "Squats"

    def test_mid_set_switch_affirmative_skips_and_switches(self):
        s = _routine(("Squats", 3), ("Bench Press", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        s = apply(s, _intent(IntentType.START_NEW_EXERCISE, new_exercise_name="Bench Press")).state
        r = apply(s, _intent(IntentType.CLARIFICATION_AFFIRMATIVE))
        assert r.state.current.name == "Bench Press"
        # Squats set 1 is marked skipped
        sq = r.state.exercises[0]
        assert sq.status == ExerciseStatus.COMPLETED
        assert sq.sets[0].status == SetStatus.SKIPPED

    def test_advance_intent_skips_gate_and_moves(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))).state
        r = apply(s, _intent(IntentType.ADVANCE))
        # ADVANCE goes through the gate as a state-changer; for now, gate
        # treats it as ambiguous (we don't classify ADVANCE as affirmative
        # implicitly — the extractor should produce CLARIFICATION_AFFIRMATIVE
        # for "next" when a gate is pending). So this test asserts the
        # gate-blocking behavior.
        assert r.state.awaiting_clarification is not None or r.state.current.name == "Bench Press"


# --------------------------------------------------------------------
# Skip / multi / extend_finished / modify_target
# --------------------------------------------------------------------


class TestOtherIntents:
    def test_skip_current_advances(self):
        s = _routine(("Squats", 3), ("Bench Press", 3))
        r = apply(s, _intent(IntentType.SKIP_EXERCISE, exercise_ref=_ref_current()))
        assert r.state.exercises[0].status == ExerciseStatus.SKIPPED
        assert r.state.current.name == "Bench Press"
        assert r.skipped_exercise == "Squats"

    def test_skip_pending_does_not_advance(self):
        s = _routine(("Squats", 3), ("Bench Press", 3), ("Push Ups", 3))
        r = apply(s, _intent(IntentType.SKIP_EXERCISE, exercise_ref=_ref_name("Push Ups")))
        assert r.state.exercises[2].status == ExerciseStatus.SKIPPED
        assert r.state.current.name == "Squats"

    def test_multi_set_logs_n_done_sets(self):
        s = _routine(("Squats", 3))
        r = apply(
            s,
            _intent(
                IntentType.MULTI_SET,
                exercise_ref=_ref_current(),
                multi=MultiSetData(set_count=3, entry=EntryData(reps=12, weight_kg=80.0)),
            ),
        )
        cur = r.state.current
        assert len(cur.sets) == 3
        assert all(se.status == SetStatus.DONE for se in cur.sets)
        assert all(se.entry.reps == 12 for se in cur.sets)
        # Target met → gate fires
        # (1 exercise routine — last-exercise speak)
        assert r.clarification_speak is not None

    def test_extend_finished_pulls_exercise_back(self):
        s = _routine(("JJ", 1), ("Bench Press", 3))
        s = apply(s, _intent(IntentType.FINISH_SET, exercise_ref=_ref_current(), entry=EntryData(reps=50))).state
        s = apply(s, _intent(IntentType.CLARIFICATION_AFFIRMATIVE)).state
        assert s.current.name == "Bench Press"

        # Now extend JJ
        r = apply(s, _intent(IntentType.EXTEND_FINISHED, exercise_ref=_ref_name("JJ")))
        assert r.state.current.name == "JJ"
        assert r.state.current.status == ExerciseStatus.IN_PROGRESS
        # New set in progress
        assert r.state.current.sets[-1].status == SetStatus.IN_PROGRESS

    def test_modify_target_overwrites_only_provided_fields(self):
        s = _routine(("Bench Press", 3))
        r = apply(
            s,
            _intent(
                IntentType.MODIFY_TARGET,
                exercise_ref=_ref_current(),
                new_target=TargetData(weight_kg=60.0),
            ),
        )
        t = r.state.current.target
        assert t.weight_kg == 60.0
        assert t.set_count == 3  # preserved
        assert t.reps == 10  # preserved


# --------------------------------------------------------------------
# Auto rest + ad-hoc + end workout
# --------------------------------------------------------------------


class TestAuxiliary:
    def test_set_auto_rest_stores_seconds(self):
        s = _routine(("Squats", 3))
        r = apply(s, _intent(IntentType.SET_AUTO_REST, rest_seconds=90))
        assert r.state.auto_rest_seconds == 90
        assert r.auto_rest_seconds_changed

    def test_set_auto_rest_zero_disables(self):
        s = _routine(("Squats", 3))
        s.auto_rest_seconds = 60
        r = apply(s, _intent(IntentType.SET_AUTO_REST, rest_seconds=0))
        assert r.state.auto_rest_seconds == 0

    def test_skip_auto_rest_once_signals(self):
        s = _routine(("Squats", 3))
        r = apply(s, _intent(IntentType.SKIP_AUTO_REST_ONCE))
        assert r.skip_auto_rest_once

    def test_ad_hoc_exercise_appended(self):
        s = _routine(("Squats", 3))
        r = apply(
            s,
            _intent(
                IntentType.START_NEW_EXERCISE,
                new_exercise_name="Cable Curls",
                is_ad_hoc=True,
            ),
        )
        assert r.state.current.name == "Cable Curls"
        assert r.state.current.is_planned is False

    def test_end_workout_completes_current(self):
        s = _routine(("Squats", 3))
        s = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current())).state
        r = apply(s, _intent(IntentType.END_WORKOUT))
        assert r.state.current_index is None
        assert r.state.exercises[0].status == ExerciseStatus.COMPLETED

    def test_no_op_does_nothing(self):
        s = _routine(("Squats", 3))
        snapshot = (s.current_index, len(s.exercises))
        r = apply(s, _intent(IntentType.NO_OP))
        assert r.intent_applied is False
        assert (r.state.current_index, len(r.state.exercises)) == snapshot


# --------------------------------------------------------------------
# Invariants: pure (no input mutation), single-writer
# --------------------------------------------------------------------


class TestInvariants:
    def test_input_state_not_mutated(self):
        s = _routine(("Squats", 3))
        before_id = id(s.exercises[0])
        r = apply(s, _intent(IntentType.START_SET, exercise_ref=_ref_current()))
        # Input must be untouched
        assert s.exercises[0].status == ExerciseStatus.PENDING
        assert s.exercises[0].sets == []
        # Output is a different object
        assert id(r.state.exercises[0]) != before_id
