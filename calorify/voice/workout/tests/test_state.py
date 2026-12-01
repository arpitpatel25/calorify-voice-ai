"""Unit tests for canonical workout state types."""

from __future__ import annotations

import pytest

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


def _ex(name: str, **kw) -> Exercise:
    """Helper: build an Exercise with sensible defaults."""
    target = kw.pop("target", ExerciseTarget(set_count=3, reps=10))
    return Exercise(name=name, target=target, **kw)


class TestEntry:
    def test_empty_by_default(self):
        assert Entry().is_empty()

    def test_not_empty_when_any_field_set(self):
        assert not Entry(reps=10).is_empty()
        assert not Entry(detail="felt heavy").is_empty()
        assert not Entry(weight_kg=80.0).is_empty()


class TestSet:
    def test_index_must_be_one_based(self):
        with pytest.raises(ValueError):
            Set(index=0, status=SetStatus.IN_PROGRESS)

    def test_default_entry_is_empty(self):
        s = Set(index=1, status=SetStatus.IN_PROGRESS)
        assert s.entry.is_empty()


class TestExercise:
    def test_done_set_count(self):
        ex = _ex("Bench Press")
        ex.sets = [
            Set(index=1, status=SetStatus.DONE, entry=Entry(reps=8)),
            Set(index=2, status=SetStatus.DONE, entry=Entry(reps=8)),
            Set(index=3, status=SetStatus.IN_PROGRESS),
        ]
        assert ex.done_set_count() == 2

    def test_in_progress_set(self):
        ex = _ex("Bench Press")
        ex.sets = [
            Set(index=1, status=SetStatus.DONE),
            Set(index=2, status=SetStatus.IN_PROGRESS),
        ]
        ip = ex.in_progress_set()
        assert ip is not None and ip.index == 2

    def test_in_progress_set_returns_none_when_idle(self):
        ex = _ex("Bench Press")
        ex.sets = [Set(index=1, status=SetStatus.DONE)]
        assert ex.in_progress_set() is None

    def test_last_done_set(self):
        ex = _ex("Bench Press")
        ex.sets = [
            Set(index=1, status=SetStatus.DONE, entry=Entry(reps=10)),
            Set(index=2, status=SetStatus.DONE, entry=Entry(reps=8)),
            Set(index=3, status=SetStatus.IN_PROGRESS),
        ]
        last = ex.last_done_set()
        assert last is not None and last.index == 2 and last.entry.reps == 8

    def test_target_met(self):
        ex = _ex("JJ", target=ExerciseTarget(set_count=1, reps=50))
        assert not ex.target_met()
        ex.sets = [Set(index=1, status=SetStatus.DONE, entry=Entry(reps=50))]
        assert ex.target_met()

    def test_target_met_overrun(self):
        """When set_count exceeds target, target_met is True (drives gate)."""
        ex = _ex("JJ", target=ExerciseTarget(set_count=1))
        ex.sets = [
            Set(index=1, status=SetStatus.DONE),
            Set(index=2, status=SetStatus.DONE),
        ]
        assert ex.target_met()

    def test_target_met_with_no_target_set_count(self):
        """Without a numeric set_count, target_met cannot fire."""
        ex = _ex("Plank", target=ExerciseTarget(description="60s hold"))
        ex.sets = [Set(index=1, status=SetStatus.DONE)]
        assert not ex.target_met()


class TestWorkoutState:
    def test_current_returns_none_when_no_index(self):
        s = WorkoutState(exercises=[_ex("A"), _ex("B")])
        assert s.current is None

    def test_current_returns_exercise_at_index(self):
        a, b = _ex("A"), _ex("B")
        s = WorkoutState(exercises=[a, b], current_index=1)
        assert s.current is b

    def test_current_returns_none_when_index_out_of_range(self):
        s = WorkoutState(exercises=[_ex("A")], current_index=5)
        assert s.current is None

    def test_finished_view(self):
        a, b, c = _ex("A"), _ex("B"), _ex("C")
        b.status = ExerciseStatus.COMPLETED
        s = WorkoutState(exercises=[a, b, c])
        assert s.finished() == [b]

    def test_pending_view(self):
        a, b, c = _ex("A"), _ex("B"), _ex("C")
        a.status = ExerciseStatus.COMPLETED
        b.status = ExerciseStatus.IN_PROGRESS
        s = WorkoutState(exercises=[a, b, c])
        assert s.pending() == [c]

    def test_next_pending_after_current(self):
        a, b, c = _ex("A"), _ex("B"), _ex("C")
        a.status = ExerciseStatus.COMPLETED
        b.status = ExerciseStatus.IN_PROGRESS
        # c is pending
        s = WorkoutState(exercises=[a, b, c], current_index=1)
        nxt = s.next_pending()
        assert nxt is c

    def test_next_pending_falls_back_when_past_end(self):
        a, b = _ex("A"), _ex("B")
        s = WorkoutState(exercises=[a, b], current_index=99)
        # both pending; falls back to first pending overall
        assert s.next_pending() is a

    def test_next_pending_returns_none_when_all_done(self):
        a, b = _ex("A"), _ex("B")
        a.status = ExerciseStatus.COMPLETED
        b.status = ExerciseStatus.COMPLETED
        s = WorkoutState(exercises=[a, b], current_index=1)
        assert s.next_pending() is None

    def test_find_exercise_case_insensitive(self):
        a = _ex("Bench Press")
        s = WorkoutState(exercises=[a])
        assert s.find_exercise("bench press") is a
        assert s.find_exercise("BENCH PRESS") is a
        assert s.find_exercise("squats") is None

    def test_find_exercise_trims_whitespace(self):
        a = _ex("Bench Press")
        s = WorkoutState(exercises=[a])
        assert s.find_exercise("  Bench Press  ") is a

    def test_index_of(self):
        a, b, c = _ex("A"), _ex("B"), _ex("C")
        s = WorkoutState(exercises=[a, b, c])
        assert s.index_of(b) == 1

    def test_index_of_unknown_raises(self):
        s = WorkoutState(exercises=[_ex("A")])
        with pytest.raises(ValueError):
            s.index_of(_ex("B"))


class TestClarificationState:
    def test_construction(self):
        c = ClarificationState(
            type="target_met_advance",
            in_progress_exercise="Jumping Jacks",
            candidate_exercise="Bench Press",
            in_progress_set_index=1,
        )
        assert c.ask_count == 1
        assert c.type == "target_met_advance"

    def test_ask_count_overrides(self):
        c = ClarificationState(
            type="mid_set_switch",
            in_progress_exercise="Squats",
            candidate_exercise="Bench Press",
            in_progress_set_index=3,
            ask_count=2,
        )
        assert c.ask_count == 2
