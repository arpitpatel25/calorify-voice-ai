"""Unit tests for the Intent schema."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from calorify.voice.workout.intents import (
    EntryData,
    ExerciseRef,
    Intent,
    IntentType,
    MultiSetData,
    RefKind,
    TargetData,
)


class TestExerciseRef:
    def test_current(self):
        r = ExerciseRef(kind=RefKind.CURRENT)
        assert r.name is None

    def test_by_name(self):
        r = ExerciseRef(kind=RefKind.BY_NAME, name="Bench Press")
        assert r.name == "Bench Press"


class TestEntryData:
    def test_all_optional(self):
        e = EntryData()
        assert e.reps is None and e.weight_kg is None

    def test_partial(self):
        e = EntryData(reps=8, weight_kg=80.0, rpe=7.5)
        assert e.reps == 8
        assert e.weight_kg == 80.0
        assert e.rpe == 7.5


class TestIntent:
    def test_minimal_no_op(self):
        i = Intent(type=IntentType.NO_OP, reason="filler word")
        assert i.type == IntentType.NO_OP
        assert i.entry is None

    def test_finish_set_with_entry(self):
        i = Intent(
            type=IntentType.FINISH_SET,
            reason="user reported 8 reps at 80kg",
            exercise_ref=ExerciseRef(kind=RefKind.CURRENT),
            entry=EntryData(reps=8, weight_kg=80.0),
        )
        assert i.entry.reps == 8

    def test_start_new_exercise_ad_hoc(self):
        i = Intent(
            type=IntentType.START_NEW_EXERCISE,
            reason="user added an unplanned exercise",
            new_exercise_name="Cable Curls",
            is_ad_hoc=True,
        )
        assert i.is_ad_hoc is True
        assert i.new_exercise_name == "Cable Curls"

    def test_multi_set(self):
        i = Intent(
            type=IntentType.MULTI_SET,
            reason="3 identical sets",
            exercise_ref=ExerciseRef(kind=RefKind.CURRENT),
            multi=MultiSetData(set_count=3, entry=EntryData(reps=12, weight_kg=80.0)),
        )
        assert i.multi.set_count == 3
        assert i.multi.entry.reps == 12

    def test_modify_target(self):
        i = Intent(
            type=IntentType.MODIFY_TARGET,
            reason="user dropped weight",
            exercise_ref=ExerciseRef(kind=RefKind.CURRENT),
            new_target=TargetData(weight_kg=60.0),
        )
        assert i.new_target.weight_kg == 60.0

    def test_set_auto_rest(self):
        i = Intent(
            type=IntentType.SET_AUTO_REST,
            reason="rest 90s between sets",
            rest_seconds=90,
        )
        assert i.rest_seconds == 90

    def test_set_auto_rest_disable(self):
        i = Intent(
            type=IntentType.SET_AUTO_REST,
            reason="disable rest timer",
            rest_seconds=0,
        )
        assert i.rest_seconds == 0

    def test_skip_auto_rest_once(self):
        i = Intent(
            type=IntentType.SKIP_AUTO_REST_ONCE,
            reason="user wants to go again immediately",
        )
        assert i.type == IntentType.SKIP_AUTO_REST_ONCE

    def test_correct_set(self):
        i = Intent(
            type=IntentType.CORRECT_SET,
            reason="set 2 was actually 7 reps",
            exercise_ref=ExerciseRef(kind=RefKind.CURRENT),
            set_index=2,
            entry=EntryData(reps=7),
        )
        assert i.set_index == 2
        assert i.entry.reps == 7

    def test_advance(self):
        i = Intent(type=IntentType.ADVANCE, reason="user said 'next'")
        assert i.type == IntentType.ADVANCE

    def test_extend_finished(self):
        i = Intent(
            type=IntentType.EXTEND_FINISHED,
            reason="user wants another set of jumping jacks",
            exercise_ref=ExerciseRef(kind=RefKind.BY_NAME, name="Jumping Jacks"),
        )
        assert i.exercise_ref.name == "Jumping Jacks"

    def test_clarification_answers(self):
        for t in (
            IntentType.CLARIFICATION_AFFIRMATIVE,
            IntentType.CLARIFICATION_NEGATIVE,
            IntentType.CLARIFICATION_EXTEND,
            IntentType.CLARIFICATION_AMBIGUOUS,
        ):
            assert Intent(type=t, reason="x").type == t

    def test_reason_required(self):
        with pytest.raises(ValidationError):
            Intent(type=IntentType.NO_OP)  # type: ignore[call-arg]

    def test_set_index_must_be_positive(self):
        with pytest.raises(ValidationError):
            Intent(type=IntentType.CORRECT_SET, reason="x", set_index=0)

    def test_rest_seconds_must_be_non_negative(self):
        with pytest.raises(ValidationError):
            Intent(type=IntentType.SET_AUTO_REST, reason="x", rest_seconds=-5)

    def test_multi_set_count_must_be_positive(self):
        with pytest.raises(ValidationError):
            MultiSetData(set_count=0, entry=EntryData(reps=10))

    def test_intent_serializes_cleanly(self):
        """The LLM produces JSON; round-trip should work."""
        i = Intent(
            type=IntentType.FINISH_SET,
            reason="8 at 80",
            exercise_ref=ExerciseRef(kind=RefKind.CURRENT),
            entry=EntryData(reps=8, weight_kg=80.0),
        )
        roundtrip = Intent.model_validate(i.model_dump())
        assert roundtrip == i
