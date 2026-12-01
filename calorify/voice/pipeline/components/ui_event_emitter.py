"""
UI Event Emitter — converts internal pipeline events to JSON UI events
on the WebSocket.

This component is the single bridge between the internal event bus and
the wire-level UI event protocol described in
``docs/EVENT_BASED_ARCHITECTURE.md``. It subscribes to a small set of
internal events and forwards each one as a typed JSON envelope:

    { "category": "ui", "type": "<dotted.name>", "payload": {...} }

The mapping from internal event → UI event is purely mechanical (no
LLM, no judgment). The component also enforces the per-event-per-mode
speech behavior table — when an event fires AND the table says the AI
should speak alongside it, the emitter invokes ``speak_fn`` with a
short utterance.

Subscribed internal events:
- ``WorkoutStateChangedEvent`` → ``exercise.changed`` / ``set.logged`` /
  ``block.changed`` / ``exercise.skipped``
- ``PhaseChangedEvent`` → ``workout.started`` / ``workout.ended``
- ``TimerStartedEvent`` → ``timer.rest_started``
- ``TimerAlertEvent`` (warning / done) → ``timer.rest_warning`` /
  ``timer.rest_done``
- ``TimerCancelledEvent`` → ``timer.rest_cancelled``
- ``WorkoutErrorEvent`` → ``error``
"""

from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable, Optional

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    ActivityTimerStartedEvent,
    ActivityTimerStoppedEvent,
    EventType,
    PhaseChangedEvent,
    TimerAlertEvent,
    TimerCancelledEvent,
    TimerStartedEvent,
    WorkoutErrorEvent,
    WorkoutStateChangedEvent,
    make_ui_event,
)

logger = logging.getLogger(__name__)

# Type alias: ws_holder is a mutable dict so resume can swap the active
# WebSocket without re-subscribing. Same pattern used by ws_server.
WSHolder = dict[str, Any]
SpeakFn = Callable[[str], Awaitable[None]]


# ---------------------------------------------------------------------------
# Speech behavior table
# ---------------------------------------------------------------------------
#
# For each (event_type, mode), decide whether the AI also speaks alongside
# the UI event. ``None`` means silent. A string template means speak that
# phrase (with ``.format(**payload)``).
#
# This table is the authoritative source for the "Speech Behavior Table"
# section of the spec. Both the event AND the speech can fire — they are
# orthogonal channels.

SpeechRule = Optional[str]


def _exercise_changed_assist_speech(payload: dict[str, Any]) -> Optional[str]:
    """Assist mode: announce the next exercise. Skipped on first exercise
    (covered by `workout.started` instead)."""
    to = payload.get("to") or ""
    frm = payload.get("from")
    if not to:
        return None
    if not frm:
        # First exercise of the session — workout.started speech covers it.
        return None
    return f"{frm} done. Next up: {to}."


def _workout_started_assist_speech(payload: dict[str, Any]) -> Optional[str]:
    """No speech for workout.started — the engine speaks the richer
    greeting (with first exercise + target) via its own `_speak_fn`
    in `start()`. The speech table here returns None to avoid
    double-speaking."""
    return None


def _block_changed_assist_speech(payload: dict[str, Any]) -> Optional[str]:
    frm = payload.get("from") or "previous block"
    to = payload.get("to") or "next block"
    return f"{frm} done. Moving to {to}."


def _exercise_skipped_assist_speech(payload: dict[str, Any]) -> Optional[str]:
    name = payload.get("exercise_name") or "that one"
    return f"Skipping {name}, got it."


def _workout_ended_speech(payload: dict[str, Any]) -> Optional[str]:
    return "Good session, talk soon!"


# Map: (ui_event_type, mode) -> callable producing speech text or None.
# Mode is "ambient" or "assist". Missing entries default to no speech.
SPEECH_TABLE: dict[tuple[str, str], Callable[[dict[str, Any]], Optional[str]]] = {
    ("workout.started", "ambient"): lambda p: None,
    ("workout.started", "assist"): _workout_started_assist_speech,
    ("workout.ended", "ambient"): _workout_ended_speech,
    ("workout.ended", "assist"): _workout_ended_speech,
    ("exercise.changed", "ambient"): lambda p: None,
    ("exercise.changed", "assist"): _exercise_changed_assist_speech,
    ("block.changed", "assist"): _block_changed_assist_speech,
    ("exercise.skipped", "assist"): _exercise_skipped_assist_speech,
    # All set/timer events: no speech in either mode.
}


class UIEventEmitter:
    """Subscribes to internal pipeline events and forwards typed JSON UI
    events to the active WebSocket via ``ws_holder``.

    The component is mode-agnostic at construction time — workout mode
    is read off each incoming event's payload (every internal event that
    needs mode-specific routing carries it).
    """

    def __init__(
        self,
        event_bus: EventBus,
        ws_holder: WSHolder,
        speak_fn: Optional[SpeakFn] = None,
    ) -> None:
        self.bus = event_bus
        self._ws_holder = ws_holder
        self._speak_fn = speak_fn

    async def start(self) -> None:
        self.bus.subscribe(EventType.WORKOUT_STATE_CHANGED, self._on_workout_state_changed)
        self.bus.subscribe(EventType.PHASE_CHANGED, self._on_phase_changed)
        self.bus.subscribe(EventType.TIMER_STARTED, self._on_timer_started)
        self.bus.subscribe(EventType.TIMER_ALERT, self._on_timer_alert)
        self.bus.subscribe(EventType.TIMER_CANCELLED, self._on_timer_cancelled)
        self.bus.subscribe(EventType.ACTIVITY_TIMER_STARTED, self._on_activity_started)
        self.bus.subscribe(EventType.ACTIVITY_TIMER_STOPPED, self._on_activity_stopped)
        self.bus.subscribe(EventType.WORKOUT_ERROR, self._on_workout_error)
        logger.debug("[UI-EMITTER] Started")

    async def stop(self) -> None:
        self.bus.unsubscribe(EventType.WORKOUT_STATE_CHANGED, self._on_workout_state_changed)
        self.bus.unsubscribe(EventType.PHASE_CHANGED, self._on_phase_changed)
        self.bus.unsubscribe(EventType.TIMER_STARTED, self._on_timer_started)
        self.bus.unsubscribe(EventType.TIMER_ALERT, self._on_timer_alert)
        self.bus.unsubscribe(EventType.TIMER_CANCELLED, self._on_timer_cancelled)
        self.bus.unsubscribe(EventType.ACTIVITY_TIMER_STARTED, self._on_activity_started)
        self.bus.unsubscribe(EventType.ACTIVITY_TIMER_STOPPED, self._on_activity_stopped)
        self.bus.unsubscribe(EventType.WORKOUT_ERROR, self._on_workout_error)

    # ------------------------------------------------------------------
    # Internal handlers — one per internal event type.
    # ------------------------------------------------------------------

    async def _on_workout_state_changed(self, event: WorkoutStateChangedEvent) -> None:
        """Translate one state-change event into 0+ UI events.

        A single turn can produce multiple UI events (e.g., a block
        transition + exercise change). Order: block.changed first
        (the routine context shifts), then exercise.skipped, then
        exercise.changed, then set.logged. UI receives them in order.
        """
        mode = event.workout_mode

        # 1. Block transition (assist only — guarded by event having block_to set)
        if event.block_to:
            await self._emit(
                "block.changed",
                {
                    "from": event.block_from,
                    "to": event.block_to,
                    "block_index": event.block_index,
                },
                mode=mode,
            )

        # 2. Exercise skipped (assist only)
        if event.skipped_exercise:
            await self._emit(
                "exercise.skipped",
                {"exercise_name": event.skipped_exercise},
                mode=mode,
            )

        # 3. Exercise transition (current exercise name changed)
        if event.exercise_to and event.exercise_to != event.exercise_from:
            await self._emit(
                "exercise.changed",
                {"from": event.exercise_from, "to": event.exercise_to},
                mode=mode,
            )

        # 4. Set logged (a new entry was appended)
        if event.set_logged_exercise and event.set_logged_number is not None:
            await self._emit(
                "set.logged",
                {
                    "exercise_name": event.set_logged_exercise,
                    "set_number": event.set_logged_number,
                },
                mode=mode,
            )

    async def _on_phase_changed(self, event: PhaseChangedEvent) -> None:
        """Translate phase transitions to workout.started / workout.ended.

        Only transitions involving workout mode are forwarded:
        - pre → ambient/assist  → workout.started
        - * → ending            → workout.ended
        Other transitions (e.g., ambient → ambient) are no-ops.
        """
        to = event.to_phase

        if event.from_phase == "pre" and to in ("ambient", "assist"):
            payload: dict[str, Any] = {"mode": event.workout_mode}
            payload["routine_name"] = event.routine_name  # may be None
            await self._emit("workout.started", payload, mode=event.workout_mode)

        elif to == "ending":
            await self._emit(
                "workout.ended",
                {"reason": event.end_reason or "user"},
                mode=event.workout_mode,
            )

    async def _on_timer_started(self, event: TimerStartedEvent) -> None:
        await self._emit(
            "timer.rest_started",
            {"timer_id": event.timer_id, "total_seconds": event.total_seconds},
            speak_skip=True,
        )

    async def _on_timer_alert(self, event: TimerAlertEvent) -> None:
        if event.alert_type == "warning":
            await self._emit(
                "timer.rest_warning",
                {"timer_id": event.timer_id, "seconds_remaining": event.seconds_remaining},
                speak_skip=True,
            )
        elif event.alert_type == "done":
            await self._emit(
                "timer.rest_done",
                {"timer_id": event.timer_id},
                speak_skip=True,
            )
        else:
            logger.warning(
                "[UI-EMITTER] Unknown timer alert_type: %s",
                event.alert_type,
            )

    async def _on_timer_cancelled(self, event: TimerCancelledEvent) -> None:
        await self._emit(
            "timer.rest_cancelled",
            {"timer_id": event.timer_id},
            speak_skip=True,
        )

    async def _on_activity_started(self, event: ActivityTimerStartedEvent) -> None:
        await self._emit(
            "timer.activity_started",
            {
                "activity_id": event.activity_id,
                "activity_name": event.activity_name,
                "started_at": event.started_at_iso,
            },
            speak_skip=True,  # silent on start; the live UI counter is enough
        )

    async def _on_activity_stopped(self, event: ActivityTimerStoppedEvent) -> None:
        payload = {
            "activity_id": event.activity_id,
            "activity_name": event.activity_name,
            "duration_seconds": event.duration_seconds,
        }
        # Emit the UI event without the table-driven speech path…
        await self._emit("timer.activity_stopped", payload, speak_skip=True)
        # …then speak the formatted duration directly. Both ambient and
        # assist modes announce — the user wants to hear the result of
        # the thing they just timed.
        if self._speak_fn:
            spoken = self._format_activity_duration(
                event.activity_name, event.duration_seconds,
            )
            try:
                await self._speak_fn(spoken)
            except Exception:
                logger.exception("[UI-EMITTER] speak_fn failed for activity_stopped")

    @staticmethod
    def _format_activity_duration(name: str, seconds: int) -> str:
        """Format the end-of-activity announcement.

        - < 60s    → "Plank: 42 seconds."
        - whole min → "Wall sit: 2 minutes."
        - mixed     → "Treadmill walk: 12 minutes 30 seconds."
        """
        second_word = "second" if seconds == 1 else "seconds"
        if seconds < 60:
            return f"{name}: {seconds} {second_word}."
        minutes = seconds // 60
        remainder = seconds % 60
        minute_word = "minute" if minutes == 1 else "minutes"
        if remainder == 0:
            return f"{name}: {minutes} {minute_word}."
        remainder_word = "second" if remainder == 1 else "seconds"
        return f"{name}: {minutes} {minute_word} {remainder} {remainder_word}."

    async def _on_workout_error(self, event: WorkoutErrorEvent) -> None:
        await self._emit(
            "error",
            {
                "code": event.code,
                "message": event.message,
                "recoverable": event.recoverable,
            },
            speak_skip=True,
        )

    # ------------------------------------------------------------------
    # Wire helpers
    # ------------------------------------------------------------------

    async def _emit(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        mode: Optional[str] = None,
        speak_skip: bool = False,
    ) -> None:
        """Send a UI event over the WebSocket and (optionally) speak.

        ``mode`` is required for events with a per-mode speech rule.
        ``speak_skip`` skips the speech lookup entirely (timer + error
        events are always silent regardless of mode).
        """
        envelope = make_ui_event(event_type, payload)
        await self._send(envelope)

        if speak_skip or mode is None or self._speak_fn is None:
            return

        rule = SPEECH_TABLE.get((event_type, mode))
        if rule is None:
            return
        text = rule(payload)
        if text:
            try:
                await self._speak_fn(text)
            except Exception:
                logger.exception("[UI-EMITTER] speak_fn failed for %s", event_type)

    async def _send(self, envelope: dict[str, Any]) -> None:
        ws = self._ws_holder.get("ws") if self._ws_holder else None
        if ws is None:
            # Hibernating — drop silently. The next state-change after
            # resume will produce a fresh event; we don't replay history.
            return
        try:
            await ws.send_text(json.dumps(envelope))
            logger.debug("[UI-EMITTER] sent %s", envelope.get("type"))
        except Exception:
            logger.warning("[UI-EMITTER] send failed for %s", envelope.get("type"))
