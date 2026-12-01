"""
Engine integration tests for the timer-system PR.

Exercises ``_handle_silent_log_v3`` directly with a stubbed state
updater so we can control the WorkoutStateUpdate output and assert
exactly which internal pipeline events fire (auto-rest fire/skip,
activity timer start/stop/auto-stop, etc.).

This avoids spinning up the full engine + classifier + LLM stack and
isolates the new branches.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from calorify.app.conversation.schema import (
    ActivityTimerState,
    ConversationMode,
    WorkoutMode,
    WorkoutPhase,
    WorkoutState,
)
from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    ActivityTimerStartedEvent,
    ActivityTimerStoppedEvent,
    EventType,
    ToolResultEvent,
    WorkoutStateChangedEvent,
)
from calorify.voice.workout.engine import WorkoutEngine
from calorify.voice.workout.state_updater import WorkoutStateUpdate


def _make_engine(
    *,
    workout_mode: WorkoutMode = WorkoutMode.AMBIENT,
) -> tuple[WorkoutEngine, EventBus, MagicMock]:
    """Build a minimal engine with mocked state updater + dummy LLM."""
    bus = EventBus()
    workout_state = WorkoutState(workout_mode=workout_mode, phase=WorkoutPhase.AMBIENT)
    dummy_llm = MagicMock()
    engine = WorkoutEngine(
        llm=dummy_llm,
        bus=bus,
        workout_state=workout_state,
    )
    # Replace state updater with an AsyncMock that returns whatever we set per-test.
    engine._state_updater = MagicMock()
    engine._state_updater.process_utterance = AsyncMock()
    # Seed minimal text state — keeps state-diff helpers happy.
    engine._current_exercise_text = "Bench Press — target: 4 sets of 8 — set 1: in progress"
    engine._finished_text = "(none yet)"
    engine._pending_text = "(none)"
    return engine, bus, engine._state_updater


async def _collect_events(bus: EventBus, types: list[EventType]) -> list:
    """Subscribe to the given event types and return a captured-events list."""
    captured: list = []

    async def handler(event):
        captured.append(event)

    for t in types:
        bus.subscribe(t, handler)
    return captured


# ---------------------------------------------------------------------------
# Auto-rest preference
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_auto_rest_preference_set_and_fires_on_set_log():
    engine, bus, state_updater = _make_engine()
    captured = await _collect_events(bus, [EventType.TOOL_RESULT])

    # Turn 1: user sets the rest preference. State updater returns
    # auto_rest_seconds=90 with no other state changes.
    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        auto_rest_seconds=90,
    )
    await engine._handle_silent_log_v3("rest 90 seconds between sets")
    await asyncio.sleep(0)
    assert engine._workout_state.auto_rest_seconds == 90
    # No timer fired — no set was logged.
    assert all(
        e.tool_name != "start_timer" for e in captured
    )

    # Turn 2: user logs a set. State updater shows a new "(done)" marker
    # in current_exercise — the engine should fire the auto-rest timer.
    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        current_exercise=(
            "Bench Press — target: 4 sets of 8 — set 1: 8 reps (done), "
            "set 2: in progress"
        ),
    )
    await engine._handle_silent_log_v3("8 reps")
    await asyncio.sleep(0)

    timer_results = [e for e in captured if e.tool_name == "start_timer"]
    assert len(timer_results) == 1
    assert timer_results[0].result == {"seconds": 90}
    assert timer_results[0].tool_call_id == "auto_rest"


@pytest.mark.asyncio
async def test_auto_rest_skipped_for_drop_set():
    engine, bus, state_updater = _make_engine()
    engine._workout_state.auto_rest_seconds = 90
    captured = await _collect_events(bus, [EventType.TOOL_RESULT])

    # Set is logged AND skip flag is set (drop set / "going again").
    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        current_exercise=(
            "Bench Press — target: 4 sets of 8 — set 1: 8 reps (done), "
            "set 2: in progress"
        ),
        skip_auto_rest_this_time=True,
    )
    await engine._handle_silent_log_v3("8 reps, going again")
    await asyncio.sleep(0)
    assert all(e.tool_name != "start_timer" for e in captured)


@pytest.mark.asyncio
async def test_auto_rest_zero_disables_preference():
    engine, _, state_updater = _make_engine()
    engine._workout_state.auto_rest_seconds = 90

    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        auto_rest_seconds=0,
    )
    await engine._handle_silent_log_v3("no auto rest")
    assert engine._workout_state.auto_rest_seconds is None


@pytest.mark.asyncio
async def test_auto_rest_does_not_fire_without_preference():
    engine, bus, state_updater = _make_engine()
    captured = await _collect_events(bus, [EventType.TOOL_RESULT])

    # Set logs but no preference set — nothing should fire.
    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        current_exercise=(
            "Bench Press — target: 4 sets of 8 — set 1: 8 reps (done), "
            "set 2: in progress"
        ),
    )
    await engine._handle_silent_log_v3("8 reps")
    await asyncio.sleep(0)
    assert all(e.tool_name != "start_timer" for e in captured)


# ---------------------------------------------------------------------------
# Activity timer
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activity_timer_start_publishes_event_and_state():
    engine, bus, state_updater = _make_engine()
    captured = await _collect_events(bus, [EventType.ACTIVITY_TIMER_STARTED])

    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        start_activity_timer=True,
        activity_timer_name="Plank",
    )
    await engine._handle_silent_log_v3("starting plank")
    await asyncio.sleep(0)

    assert len(captured) == 1
    assert isinstance(captured[0], ActivityTimerStartedEvent)
    assert captured[0].activity_name == "Plank"
    assert captured[0].activity_id.startswith("act_")
    assert engine._workout_state.active_activity_timer is not None
    assert engine._workout_state.active_activity_timer.activity_name == "Plank"


@pytest.mark.asyncio
async def test_activity_timer_stop_explicit():
    engine, bus, state_updater = _make_engine()
    started_at = datetime.now(timezone.utc) - timedelta(seconds=42)
    engine._workout_state.active_activity_timer = ActivityTimerState(
        activity_id="act_xyz",
        activity_name="Plank",
        started_at=started_at,
    )
    captured = await _collect_events(bus, [EventType.ACTIVITY_TIMER_STOPPED])

    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        stop_activity_timer=True,
    )
    await engine._handle_silent_log_v3("done")
    await asyncio.sleep(0)

    assert len(captured) == 1
    stopped = captured[0]
    assert isinstance(stopped, ActivityTimerStoppedEvent)
    assert stopped.activity_id == "act_xyz"
    assert stopped.activity_name == "Plank"
    # Allow ±1s slack for test timing
    assert 41 <= stopped.duration_seconds <= 43
    assert engine._workout_state.active_activity_timer is None


@pytest.mark.asyncio
async def test_activity_timer_auto_stop_on_exercise_change():
    """If the exercise transitions and an activity timer is still
    running, the engine auto-stops it even without an explicit
    stop_activity_timer flag."""
    engine, bus, state_updater = _make_engine()
    engine._workout_state.active_activity_timer = ActivityTimerState(
        activity_id="act_xyz",
        activity_name="Plank",
        started_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )
    captured = await _collect_events(bus, [EventType.ACTIVITY_TIMER_STOPPED])

    # state_updater does NOT set stop_activity_timer — but DOES change
    # current_exercise from Plank to Bench Press, triggering the
    # belt-and-suspenders auto-stop in the engine.
    engine._current_exercise_text = "Plank — set 1: in progress"
    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        current_exercise="Bench Press — target: 4 sets of 8 — set 1: in progress",
    )
    await engine._handle_silent_log_v3("starting bench press")
    await asyncio.sleep(0)

    assert len(captured) == 1
    assert captured[0].activity_name == "Plank"
    assert engine._workout_state.active_activity_timer is None


@pytest.mark.asyncio
async def test_activity_timer_supersede_old_when_new_starts():
    """If a new activity timer starts while one is already running,
    the engine auto-stops the old one first."""
    engine, bus, state_updater = _make_engine()
    engine._workout_state.active_activity_timer = ActivityTimerState(
        activity_id="act_old",
        activity_name="Plank",
        started_at=datetime.now(timezone.utc) - timedelta(seconds=20),
    )
    stopped: list = []
    started: list = []
    bus.subscribe(EventType.ACTIVITY_TIMER_STOPPED, lambda e: stopped.append(e))
    bus.subscribe(EventType.ACTIVITY_TIMER_STARTED, lambda e: started.append(e))

    state_updater.process_utterance.return_value = WorkoutStateUpdate(
        start_activity_timer=True,
        activity_timer_name="Wall Sit",
    )
    await engine._handle_silent_log_v3("starting wall sit")
    await asyncio.sleep(0)

    assert len(stopped) == 1
    assert stopped[0].activity_name == "Plank"
    assert len(started) == 1
    assert started[0].activity_name == "Wall Sit"
    assert engine._workout_state.active_activity_timer.activity_name == "Wall Sit"


# ---------------------------------------------------------------------------
# Helper: _stop_activity_timer
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stop_activity_timer_no_op_when_none():
    """Calling _stop_activity_timer when no timer is active is a no-op."""
    engine, bus, _ = _make_engine()
    captured = await _collect_events(bus, [EventType.ACTIVITY_TIMER_STOPPED])
    await engine._stop_activity_timer(reason="any")
    await asyncio.sleep(0)
    assert captured == []
