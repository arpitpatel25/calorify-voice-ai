"""
Unit tests for UIEventEmitter.

Verifies that internal pipeline events (WorkoutStateChangedEvent,
PhaseChangedEvent, TimerStartedEvent, TimerAlertEvent,
TimerCancelledEvent, WorkoutErrorEvent) are translated into the right
JSON UI event envelopes on the WebSocket, and that the speech behavior
table fires speech only for the right (event, mode) pairs.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock

import pytest

from calorify.voice.pipeline.components.ui_event_emitter import UIEventEmitter
from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.components.ui_event_emitter import UIEventEmitter as _UIEE
from calorify.voice.pipeline.core.events import (
    ActivityTimerStartedEvent,
    ActivityTimerStoppedEvent,
    PhaseChangedEvent,
    TimerAlertEvent,
    TimerCancelledEvent,
    TimerStartedEvent,
    WorkoutErrorEvent,
    WorkoutStateChangedEvent,
)


class _FakeWebSocket:
    """Records every send_text call as a parsed dict."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))


async def _make_emitter() -> tuple[EventBus, _FakeWebSocket, AsyncMock, UIEventEmitter]:
    bus = EventBus()
    ws = _FakeWebSocket()
    speak_fn = AsyncMock()
    emitter = UIEventEmitter(event_bus=bus, ws_holder={"ws": ws}, speak_fn=speak_fn)
    await emitter.start()
    return bus, ws, speak_fn, emitter


# ---------------------------------------------------------------------------
# Wire envelope shape
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_envelope_shape():
    bus, ws, _, emitter = await _make_emitter()
    try:
        await bus.publish(TimerStartedEvent(timer_id="rt_1", total_seconds=90))
        await asyncio.sleep(0)
        assert len(ws.sent) == 1
        env = ws.sent[0]
        assert env["category"] == "ui"
        assert env["type"] == "timer.rest_started"
        assert env["payload"] == {"timer_id": "rt_1", "total_seconds": 90}
    finally:
        await emitter.stop()


# ---------------------------------------------------------------------------
# Timer event mapping
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_timer_started_mapping():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(TimerStartedEvent(timer_id="rt_a", total_seconds=60))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "timer.rest_started"
        assert ws.sent[0]["payload"]["timer_id"] == "rt_a"
        assert ws.sent[0]["payload"]["total_seconds"] == 60
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_timer_alert_warning_and_done():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(TimerAlertEvent(timer_id="rt_b", alert_type="warning", seconds_remaining=15))
        await bus.publish(TimerAlertEvent(timer_id="rt_b", alert_type="done", seconds_remaining=0))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "timer.rest_warning"
        assert ws.sent[0]["payload"] == {"timer_id": "rt_b", "seconds_remaining": 15}
        assert ws.sent[1]["type"] == "timer.rest_done"
        assert ws.sent[1]["payload"] == {"timer_id": "rt_b"}
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_timer_cancelled_mapping():
    bus, ws, _, emitter = await _make_emitter()
    try:
        await bus.publish(TimerCancelledEvent(timer_id="rt_c"))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "timer.rest_cancelled"
        assert ws.sent[0]["payload"] == {"timer_id": "rt_c"}
    finally:
        await emitter.stop()


# ---------------------------------------------------------------------------
# Phase events → workout.started / workout.ended
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_phase_pre_to_ambient_emits_workout_started():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(PhaseChangedEvent(
            from_phase="pre",
            to_phase="ambient",
            workout_mode="ambient",
            routine_name=None,
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "workout.started"
        assert ws.sent[0]["payload"]["mode"] == "ambient"
        assert ws.sent[0]["payload"]["routine_name"] is None
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_phase_pre_to_assist_with_routine():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(PhaseChangedEvent(
            from_phase="pre",
            to_phase="assist",
            workout_mode="assist",
            routine_name="Push Day A",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "workout.started"
        assert ws.sent[0]["payload"]["routine_name"] == "Push Day A"
        # Engine speaks the richer greeting via its own _speak_fn — table is silent.
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_phase_to_ending_emits_workout_ended():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(PhaseChangedEvent(
            from_phase="ambient",
            to_phase="ending",
            workout_mode="ambient",
            end_reason="user",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "workout.ended"
        assert ws.sent[0]["payload"]["reason"] == "user"
        speak_fn.assert_awaited_once()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_phase_unrelated_transition_no_event():
    """ambient → ambient (same) should not fire a UI event."""
    bus, ws, _, emitter = await _make_emitter()
    try:
        await bus.publish(PhaseChangedEvent(
            from_phase="ambient",
            to_phase="ambient",
            workout_mode="ambient",
        ))
        await asyncio.sleep(0)
        assert ws.sent == []
    finally:
        await emitter.stop()


# ---------------------------------------------------------------------------
# WorkoutStateChangedEvent → exercise.changed / set.logged / block.changed
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_exercise_changed_ambient_no_speech():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutStateChangedEvent(
            exercise_from="Bench Press",
            exercise_to="Pull-ups",
            workout_mode="ambient",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "exercise.changed"
        assert ws.sent[0]["payload"] == {"from": "Bench Press", "to": "Pull-ups"}
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_exercise_changed_assist_speaks():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutStateChangedEvent(
            exercise_from="Bench Press",
            exercise_to="Pull-ups",
            workout_mode="assist",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "exercise.changed"
        speak_fn.assert_awaited_once()
        assert "Pull-ups" in speak_fn.await_args.args[0]
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_first_exercise_no_speech():
    """First exercise of session: from is None — assist speech rule
    skips because workout.started covers the greeting."""
    bus, _, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutStateChangedEvent(
            exercise_from=None,
            exercise_to="Bench Press",
            workout_mode="assist",
        ))
        await asyncio.sleep(0)
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_set_logged_emits_event_silent():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutStateChangedEvent(
            set_logged_exercise="Bench Press",
            set_logged_number=2,
            workout_mode="ambient",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "set.logged"
        assert ws.sent[0]["payload"] == {"exercise_name": "Bench Press", "set_number": 2}
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_block_changed_assist_speaks():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutStateChangedEvent(
            block_from="Warm-up",
            block_to="Main",
            block_index=1,
            workout_mode="assist",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "block.changed"
        assert ws.sent[0]["payload"] == {
            "from": "Warm-up",
            "to": "Main",
            "block_index": 1,
        }
        speak_fn.assert_awaited_once()
        spoken = speak_fn.await_args.args[0]
        assert "Warm-up" in spoken and "Main" in spoken
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_compound_state_change_emits_in_order():
    """Block + exercise change in one event → emit block first, then exercise."""
    bus, ws, _, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutStateChangedEvent(
            block_from="Warm-up",
            block_to="Main",
            block_index=1,
            exercise_from="Band Pull-Aparts",
            exercise_to="Bench Press",
            workout_mode="assist",
        ))
        await asyncio.sleep(0)
        assert [e["type"] for e in ws.sent] == ["block.changed", "exercise.changed"]
    finally:
        await emitter.stop()


# ---------------------------------------------------------------------------
# Error events
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workout_error_emits_error_event():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(WorkoutErrorEvent(
            code="state_update_failed",
            message="Couldn't update workout state",
            recoverable=True,
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "error"
        assert ws.sent[0]["payload"] == {
            "code": "state_update_failed",
            "message": "Couldn't update workout state",
            "recoverable": True,
        }
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


# ---------------------------------------------------------------------------
# Hibernation: ws_holder["ws"] is None → drop silently
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Activity timer events
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_activity_started_emits_silent():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(ActivityTimerStartedEvent(
            activity_id="act_abc",
            activity_name="Plank",
            started_at_iso="2026-04-30T10:00:00+00:00",
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "timer.activity_started"
        assert ws.sent[0]["payload"] == {
            "activity_id": "act_abc",
            "activity_name": "Plank",
            "started_at": "2026-04-30T10:00:00+00:00",
        }
        speak_fn.assert_not_awaited()
    finally:
        await emitter.stop()


@pytest.mark.asyncio
async def test_activity_stopped_emits_and_speaks():
    bus, ws, speak_fn, emitter = await _make_emitter()
    try:
        await bus.publish(ActivityTimerStoppedEvent(
            activity_id="act_abc",
            activity_name="Plank",
            duration_seconds=42,
        ))
        await asyncio.sleep(0)
        assert ws.sent[0]["type"] == "timer.activity_stopped"
        assert ws.sent[0]["payload"] == {
            "activity_id": "act_abc",
            "activity_name": "Plank",
            "duration_seconds": 42,
        }
        speak_fn.assert_awaited_once()
        assert speak_fn.await_args.args[0] == "Plank: 42 seconds."
    finally:
        await emitter.stop()


def test_format_duration_under_minute():
    assert _UIEE._format_activity_duration("Plank", 42) == "Plank: 42 seconds."
    assert _UIEE._format_activity_duration("Plank", 0) == "Plank: 0 seconds."
    assert _UIEE._format_activity_duration("Plank", 59) == "Plank: 59 seconds."


def test_format_duration_whole_minute():
    assert _UIEE._format_activity_duration("Wall sit", 60) == "Wall sit: 1 minute."
    assert _UIEE._format_activity_duration("Wall sit", 120) == "Wall sit: 2 minutes."
    assert _UIEE._format_activity_duration("Wall sit", 600) == "Wall sit: 10 minutes."


def test_format_duration_mixed():
    assert (
        _UIEE._format_activity_duration("Treadmill walk", 90)
        == "Treadmill walk: 1 minute 30 seconds."
    )
    assert (
        _UIEE._format_activity_duration("Treadmill walk", 750)
        == "Treadmill walk: 12 minutes 30 seconds."
    )


# ---------------------------------------------------------------------------
# Hibernation: ws_holder["ws"] is None → drop silently
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_drops_when_ws_hibernated():
    bus = EventBus()
    ws_holder: dict[str, Any] = {"ws": None}
    emitter = UIEventEmitter(event_bus=bus, ws_holder=ws_holder, speak_fn=None)
    await emitter.start()
    try:
        await bus.publish(TimerStartedEvent(timer_id="rt_x", total_seconds=30))
        await asyncio.sleep(0)
    finally:
        await emitter.stop()
