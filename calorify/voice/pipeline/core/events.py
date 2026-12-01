"""
Event definitions for the voice pipeline.

All events that flow through the event bus are defined here.
Each event has a type and associated data.

Extended from V3 reference with tool calling and timer events
required by the CalorifyAI voice tools system.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Optional


class EventType(Enum):
    """All event types in the pipeline."""

    # Audio events
    AUDIO_RECEIVED = auto()

    # STT events
    STT_PARTIAL = auto()
    STT_COMMIT = auto()

    # Speech detection events
    SPEECH_STARTED = auto()
    SPEECH_STOPPED = auto()
    SILENCE_DETECTED = auto()

    # Turn detection events
    TURN_ANALYZING = auto()
    TURN_COMPLETE = auto()
    TURN_INCOMPLETE = auto()

    # LLM events
    LLM_GENERATING = auto()
    LLM_TOKEN = auto()
    LLM_COMPLETE = auto()

    # Tool calling events
    TOOL_CALL = auto()
    TOOL_RESULT = auto()

    # TTS events
    TTS_STARTED = auto()
    TTS_CHUNK = auto()
    TTS_COMPLETE = auto()

    # Barge-in events
    BARGE_IN = auto()

    # Speculation events
    SPECULATION_START = auto()
    SPECULATION_READY = auto()
    SPECULATION_COMMIT = auto()
    SPECULATION_DISCARD = auto()

    # Timer events
    TIMER_STARTED = auto()
    TIMER_ALERT = auto()
    TIMER_CANCELLED = auto()
    ACTIVITY_TIMER_STARTED = auto()
    ACTIVITY_TIMER_STOPPED = auto()

    # Workout state / phase events (drive UI events)
    WORKOUT_STATE_CHANGED = auto()
    PHASE_CHANGED = auto()
    WORKOUT_ERROR = auto()

    # Pipeline lifecycle
    PIPELINE_STARTED = auto()
    PIPELINE_STOPPED = auto()
    ERROR = auto()


@dataclass
class Event:
    """Base event with type and timestamp."""

    type: EventType
    timestamp: float = field(default_factory=time.time)

    def __repr__(self) -> str:
        return f"Event({self.type.name})"


# =========================================================================
# Audio Events
# =========================================================================


@dataclass
class AudioReceivedEvent(Event):
    """Raw audio chunk received from client."""

    type: EventType = field(default=EventType.AUDIO_RECEIVED, init=False)
    audio_data: bytes = b""
    sample_rate: int = 16000


# =========================================================================
# STT Events
# =========================================================================


@dataclass
class STTPartialEvent(Event):
    """Partial transcript from STT (may change)."""

    type: EventType = field(default=EventType.STT_PARTIAL, init=False)
    text: str = ""
    is_final: bool = False


@dataclass
class STTCommitEvent(Event):
    """Final committed transcript from STT (source of truth)."""

    type: EventType = field(default=EventType.STT_COMMIT, init=False)
    text: str = ""
    duration_ms: float = 0.0
    # ECAPA cosine vs enrolled centroid. None when the speaker gate is
    # disabled. Always >= 0.3 when set (lower is hard-rejected upstream).
    voice_score: Optional[float] = None
    # Turn-detector verdict for the utterance. "DONE" if the user's turn
    # is recognized as complete; "MID_SENTENCE_TIMEOUT" if the system
    # processed the utterance because the turn detector timeout fired
    # while still in MID_SENTENCE / THINKING state (i.e., fragment).
    # Defaults to "DONE" when the turn detector isn't consulted.
    turn_state: str = "DONE"


# =========================================================================
# Speech Detection Events
# =========================================================================


@dataclass
class SpeechStartedEvent(Event):
    """User started speaking (VAD detected voice)."""

    type: EventType = field(default=EventType.SPEECH_STARTED, init=False)


@dataclass
class SpeechStoppedEvent(Event):
    """User stopped speaking (VAD detected silence)."""

    type: EventType = field(default=EventType.SPEECH_STOPPED, init=False)


@dataclass
class SilenceDetectedEvent(Event):
    """Silence detected for N milliseconds."""

    type: EventType = field(default=EventType.SILENCE_DETECTED, init=False)
    duration_ms: int = 0


# =========================================================================
# Turn Detection Events
# =========================================================================


@dataclass
class TurnAnalyzingEvent(Event):
    """Turn detection started analyzing."""

    type: EventType = field(default=EventType.TURN_ANALYZING, init=False)
    text: str = ""


@dataclass
class TurnCompleteEvent(Event):
    """User has finished their turn."""

    type: EventType = field(default=EventType.TURN_COMPLETE, init=False)
    text: str = ""
    confidence: float = 0.0
    user_state: str = "DONE"
    # ECAPA cosine vs enrolled centroid (forwarded from STTCommitEvent).
    # None when the speaker gate is disabled.
    voice_score: Optional[float] = None


@dataclass
class TurnIncompleteEvent(Event):
    """User is still speaking/thinking."""

    type: EventType = field(default=EventType.TURN_INCOMPLETE, init=False)
    text: str = ""
    confidence: float = 0.0
    reason: str = ""
    user_state: str = ""


# =========================================================================
# LLM Events
# =========================================================================


@dataclass
class LLMGeneratingEvent(Event):
    """LLM started generating response."""

    type: EventType = field(default=EventType.LLM_GENERATING, init=False)
    prompt: str = ""


@dataclass
class LLMTokenEvent(Event):
    """Single token received from LLM stream."""

    type: EventType = field(default=EventType.LLM_TOKEN, init=False)
    token: str = ""


@dataclass
class LLMCompleteEvent(Event):
    """LLM finished generating response."""

    type: EventType = field(default=EventType.LLM_COMPLETE, init=False)
    text: str = ""
    latency_ms: float = 0.0
    tool_calls: Optional[list[dict[str, Any]]] = None


# =========================================================================
# Tool Calling Events
# =========================================================================


@dataclass
class ToolCallEvent(Event):
    """LLM requested a tool call."""

    type: EventType = field(default=EventType.TOOL_CALL, init=False)
    tool_name: str = ""
    tool_call_id: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolResultEvent(Event):
    """Tool execution completed."""

    type: EventType = field(default=EventType.TOOL_RESULT, init=False)
    tool_name: str = ""
    tool_call_id: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    is_error: bool = False


# =========================================================================
# TTS Events
# =========================================================================


@dataclass
class TTSStartedEvent(Event):
    """TTS started playing."""

    type: EventType = field(default=EventType.TTS_STARTED, init=False)
    text: str = ""


@dataclass
class TTSChunkEvent(Event):
    """Audio chunk from TTS ready to play."""

    type: EventType = field(default=EventType.TTS_CHUNK, init=False)
    audio_data: bytes = b""
    is_final: bool = False


@dataclass
class TTSCompleteEvent(Event):
    """TTS finished playing."""

    type: EventType = field(default=EventType.TTS_COMPLETE, init=False)


# =========================================================================
# Barge-in Events
# =========================================================================


@dataclass
class BargeInEvent(Event):
    """User interrupted while AI was speaking."""

    type: EventType = field(default=EventType.BARGE_IN, init=False)
    interrupted_text: str = ""


# =========================================================================
# Speculation Events
# =========================================================================


@dataclass
class SpeculationStartEvent(Event):
    """Speculation started (at 200ms silence)."""

    type: EventType = field(default=EventType.SPECULATION_START, init=False)
    transcript: str = ""


@dataclass
class SpeculationReadyEvent(Event):
    """Speculation completed, waiting for STT commit."""

    type: EventType = field(default=EventType.SPECULATION_READY, init=False)
    user_state: str = ""
    turn_confidence: float = 0.0
    response_text: str = ""


@dataclass
class SpeculationCommitEvent(Event):
    """Use speculative result (at STT commit)."""

    type: EventType = field(default=EventType.SPECULATION_COMMIT, init=False)
    response_text: str = ""
    latency_saved_ms: float = 0.0


@dataclass
class SpeculationDiscardEvent(Event):
    """Discard speculation (user continued speaking)."""

    type: EventType = field(default=EventType.SPECULATION_DISCARD, init=False)
    reason: str = ""


# =========================================================================
# Timer Events
# =========================================================================


@dataclass
class TimerStartedEvent(Event):
    """A countdown timer was started."""

    type: EventType = field(default=EventType.TIMER_STARTED, init=False)
    timer_id: str = ""
    total_seconds: int = 0


@dataclass
class TimerAlertEvent(Event):
    """Timer alert — countdown warning or completion."""

    type: EventType = field(default=EventType.TIMER_ALERT, init=False)
    timer_id: str = ""
    alert_type: str = ""  # "warning" (15s left) or "done"
    seconds_remaining: int = 0


@dataclass
class TimerCancelledEvent(Event):
    """An in-flight timer was cancelled (replaced by a new timer)."""

    type: EventType = field(default=EventType.TIMER_CANCELLED, init=False)
    timer_id: str = ""


@dataclass
class ActivityTimerStartedEvent(Event):
    """An activity (stopwatch) timer was started for a duration-based exercise."""

    type: EventType = field(default=EventType.ACTIVITY_TIMER_STARTED, init=False)
    activity_id: str = ""
    activity_name: str = ""
    started_at_iso: str = ""


@dataclass
class ActivityTimerStoppedEvent(Event):
    """An activity timer was stopped — duration was computed."""

    type: EventType = field(default=EventType.ACTIVITY_TIMER_STOPPED, init=False)
    activity_id: str = ""
    activity_name: str = ""
    duration_seconds: int = 0


# =========================================================================
# Workout State / Phase Events
# =========================================================================
#
# These are internal pipeline events published by the workout engine and
# session lifecycle. The UIEventEmitter subscribes to them and forwards
# typed JSON UI events to the WebSocket. They are NOT sent to Flutter
# directly.


@dataclass
class WorkoutStateChangedEvent(Event):
    """The workout state was mutated by the state updater.

    Carries enough context for the UI emitter to derive UI events
    (exercise.changed, set.logged, block.changed, exercise.skipped).
    The fields here are coarse — they describe what changed, not the
    full state snapshot.
    """

    type: EventType = field(default=EventType.WORKOUT_STATE_CHANGED, init=False)
    # Exercise transition
    exercise_from: Optional[str] = None
    exercise_to: Optional[str] = None
    # Set logged on the current exercise (cumulative count after this turn)
    set_logged_exercise: Optional[str] = None
    set_logged_number: Optional[int] = None
    # Routine block transition (assist mode only)
    block_from: Optional[str] = None
    block_to: Optional[str] = None
    block_index: Optional[int] = None
    # Exercise skipped (assist mode only)
    skipped_exercise: Optional[str] = None
    # Mode (used by UI emitter to look up speech behavior)
    workout_mode: str = "ambient"


@dataclass
class PhaseChangedEvent(Event):
    """Session phase transitioned.

    Phases: pre, ambient, assist, ending. The UI emitter only forwards
    transitions involving workout (pre→ambient/assist = workout.started,
    *→ending = workout.ended). Other transitions are ignored.
    """

    type: EventType = field(default=EventType.PHASE_CHANGED, init=False)
    from_phase: str = ""
    to_phase: str = ""
    workout_mode: str = "ambient"
    routine_name: Optional[str] = None
    end_reason: Optional[str] = None  # "user" or "auto" — set on transitions to ending


@dataclass
class WorkoutErrorEvent(Event):
    """A recoverable or non-recoverable workout-mode error occurred.

    Forwarded as a `ui.error` event by the UI emitter. Codes are stable
    strings: state_update_failed, responder_failed, tool_execution_failed,
    unknown_error.
    """

    type: EventType = field(default=EventType.WORKOUT_ERROR, init=False)
    code: str = "unknown_error"
    message: str = ""
    recoverable: bool = True


# =========================================================================
# Pipeline Lifecycle Events
# =========================================================================


@dataclass
class PipelineStartedEvent(Event):
    """Pipeline started."""

    type: EventType = field(default=EventType.PIPELINE_STARTED, init=False)


@dataclass
class PipelineStoppedEvent(Event):
    """Pipeline stopped."""

    type: EventType = field(default=EventType.PIPELINE_STOPPED, init=False)


@dataclass
class ErrorEvent(Event):
    """Error occurred in pipeline."""

    type: EventType = field(default=EventType.ERROR, init=False)
    error: str = ""
    component: str = ""
    recoverable: bool = True


# =========================================================================
# WebSocket Wire Format (sent to Flutter as JSON)
# =========================================================================
#
# All JSON events on the WebSocket use the same envelope:
#   { "category": "ui" | "infra", "type": "<dotted.name>", "payload": {...} }
#
# The helpers below construct this envelope so callers don't drift on the
# wire shape. UI events are emitted by UIEventEmitter; infra events are
# emitted directly by ws_server bus subscribers.


def make_ui_event(event_type: str, payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Build a UI event envelope. ``event_type`` is a dotted string like
    ``timer.rest_started`` or ``exercise.changed``."""
    return {
        "category": "ui",
        "type": event_type,
        "payload": payload or {},
    }


def make_infra_event(event_type: str, payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Build an infra event envelope. ``event_type`` is a flat string
    matching the existing protocol vocabulary (``ready``, ``transcript``,
    ``barge_in``, etc.)."""
    return {
        "category": "infra",
        "type": event_type,
        "payload": payload or {},
    }
