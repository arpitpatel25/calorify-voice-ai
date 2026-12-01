"""Integration tests for WorkoutStateUpdater — the engine-facing facade.

Mocks the LLM provider so we drive Intents directly and verify the
end-to-end flow: extract → reduce → render diff → return
WorkoutStateUpdate in the legacy shape.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock

import pytest

from calorify.app.routine.schema import Routine, RoutineBlock, RoutineStep
from calorify.voice.workout.intents import (
    EntryData,
    ExerciseRef,
    Intent,
    IntentType,
    RefKind,
)
from calorify.voice.workout.state_updater import (
    ClarificationContext,
    WorkoutStateUpdate,
    WorkoutStateUpdater,
)


def _routine(*exercises: tuple[str, int, int]) -> Routine:
    """Build a Routine from (name, sets, reps) tuples."""
    steps = [
        RoutineStep(exercise_name=n, sets=s, reps=str(r), order=i)
        for i, (n, s, r) in enumerate(exercises)
    ]
    return Routine(
        user_id="test",
        name="Test",
        blocks=[RoutineBlock(name="Main", steps=steps)],
    )


def _mock_provider_returning(intents: list[Intent]) -> Any:
    """LLM provider mock that yields the queued intents in order."""
    provider = AsyncMock()
    iterator = iter(intents)

    async def fake_structured(*, response_schema, **kw):
        return next(iterator)

    provider.structured_output = fake_structured
    return provider


@pytest.fixture
def routine():
    return _routine(("Jumping Jacks", 1, 50), ("Bench Press", 2, 4), ("Push Ups", 3, 25))


def _ref_current() -> ExerciseRef:
    return ExerciseRef(kind=RefKind.CURRENT)


def _ref_name(n: str) -> ExerciseRef:
    return ExerciseRef(kind=RefKind.BY_NAME, name=n)


@pytest.mark.asyncio
async def test_initial_state_seeded_from_routine(routine):
    upd = WorkoutStateUpdater(provider=_mock_provider_returning([]), routine=routine)
    state = upd.state
    assert [e.name for e in state.exercises] == ["Jumping Jacks", "Bench Press", "Push Ups"]
    assert state.current.name == "Jumping Jacks"
    assert state.exercises[0].target.set_count == 1
    assert state.exercises[0].target.reps == 50


@pytest.mark.asyncio
async def test_start_set_renders_current_diff(routine):
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning(
            [Intent(type=IntentType.START_SET, reason="x", exercise_ref=_ref_current())]
        ),
        routine=routine,
    )
    update: WorkoutStateUpdate = await upd.process_utterance("starting JJ")
    assert update.current_exercise is not None
    assert "in progress" in update.current_exercise
    assert update.finished is None  # unchanged
    assert update.pending is None


@pytest.mark.asyncio
async def test_finish_set_target_met_emits_clarification(routine):
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning(
            [
                Intent(
                    type=IntentType.FINISH_SET,
                    reason="x",
                    exercise_ref=_ref_current(),
                    entry=EntryData(reps=50),
                )
            ]
        ),
        routine=routine,
    )
    update = await upd.process_utterance("done with JJ, 50 reps")
    assert update.set_awaiting_clarification is not None
    assert update.set_awaiting_clarification.clarification_type == "target_met_advance"
    assert update.set_awaiting_clarification.candidate_exercise == "Bench Press"
    assert update.clarification_speak is not None
    assert "Bench Press" in update.clarification_speak


@pytest.mark.asyncio
async def test_transition_does_not_carry_entries(routine):
    """The turn-13 bug regression: switching exercises must not bleed
    set entries from old to new.
    """
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning(
            [
                Intent(
                    type=IntentType.FINISH_SET,
                    reason="JJ done",
                    exercise_ref=_ref_current(),
                    entry=EntryData(reps=50),
                ),
                Intent(type=IntentType.CLARIFICATION_AFFIRMATIVE, reason="next"),
                Intent(
                    type=IntentType.FINISH_SET,
                    reason="BP done",
                    exercise_ref=_ref_current(),
                    entry=EntryData(reps=8, weight_kg=80.0),
                ),
            ]
        ),
        routine=routine,
    )
    await upd.process_utterance("done with JJ, 50 reps")
    await upd.process_utterance("next")
    update = await upd.process_utterance("did 8 reps at 80kg")

    # current_exercise rendered for Bench Press; entries are clean (only set 1)
    assert update.current_exercise is not None
    assert "Bench Press" in update.current_exercise
    # The "100 reps" / "50 reps" from JJ should NOT appear in Bench Press text.
    assert "50 reps" not in update.current_exercise  # JJ's entry doesn't bleed
    assert "set 1: 8 reps" in update.current_exercise


@pytest.mark.asyncio
async def test_gate_persists_across_auto_rest_intent(routine):
    """Turn-3 regression: 'rest 15s' must NOT clear a pending target-met gate."""
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning(
            [
                Intent(
                    type=IntentType.FINISH_SET,
                    reason="JJ done",
                    exercise_ref=_ref_current(),
                    entry=EntryData(reps=50),
                ),
                Intent(type=IntentType.SET_AUTO_REST, reason="rest 15s", rest_seconds=15),
            ]
        ),
        routine=routine,
    )
    await upd.process_utterance("done with JJ, 50 reps")
    update = await upd.process_utterance("let's take a 15 second break")
    assert upd.state.awaiting_clarification is not None
    assert upd.state.auto_rest_seconds == 15
    # The gate is unchanged so no NEW set_awaiting_clarification this turn
    assert update.auto_rest_seconds == 15


@pytest.mark.asyncio
async def test_implicit_advance_when_user_names_candidate(routine):
    """Turn-7 regression: when user pivots by naming the next exercise,
    state advances even though no explicit yes/no was given.
    """
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning(
            [
                Intent(
                    type=IntentType.FINISH_SET,
                    reason="JJ done",
                    exercise_ref=_ref_current(),
                    entry=EntryData(reps=50),
                ),
                Intent(
                    type=IntentType.START_SET,
                    reason="starting BP",
                    exercise_ref=_ref_name("Bench Press"),
                ),
            ]
        ),
        routine=routine,
    )
    await upd.process_utterance("done with JJ, 50 reps")
    update = await upd.process_utterance("starting set 1 of bench press")
    assert upd.state.current.name == "Bench Press"
    assert upd.state.awaiting_clarification is None
    # And the diff reflects the transition
    assert update.current_exercise is not None
    assert "Bench Press" in update.current_exercise


@pytest.mark.asyncio
async def test_no_op_emits_empty_update(routine):
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning([Intent(type=IntentType.NO_OP, reason="filler")]),
        routine=routine,
    )
    update = await upd.process_utterance("uh")
    assert update.current_exercise is None
    assert update.finished is None
    assert update.pending is None
    assert update.clarification_speak is None


@pytest.mark.asyncio
async def test_clarification_context_round_trips_from_engine(routine):
    """Engine may pass back awaiting_clarification; updater should adopt
    it if internal state has none. Defensive sync."""
    upd = WorkoutStateUpdater(provider=_mock_provider_returning([Intent(type=IntentType.NO_OP, reason="x")]), routine=routine)
    incoming = ClarificationContext(
        clarification_type="target_met_advance",
        candidate_exercise="Bench Press",
        in_progress_exercise="Jumping Jacks",
        in_progress_set_index=1,
        ask_count=1,
    )
    await upd.process_utterance("uh", awaiting_clarification=incoming)
    assert upd.state.awaiting_clarification is not None
    assert upd.state.awaiting_clarification.candidate_exercise == "Bench Press"


@pytest.mark.asyncio
async def test_reset_reinitialises_state(routine):
    upd = WorkoutStateUpdater(
        provider=_mock_provider_returning(
            [Intent(type=IntentType.START_SET, reason="x", exercise_ref=_ref_current())]
        ),
        routine=routine,
    )
    await upd.process_utterance("start")
    assert upd.state.current.sets  # has a set now
    upd.reset(routine)
    assert upd.state.current.name == "Jumping Jacks"
    assert upd.state.current.sets == []
