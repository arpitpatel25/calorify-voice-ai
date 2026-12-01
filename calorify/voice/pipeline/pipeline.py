"""
Pipeline Coordinator — wires up all voice pipeline components.

This is the main entry point for the voice pipeline. It creates
and connects all components via the event bus, manages their lifecycle,
and provides the public API for sending audio and receiving output.

Extended from fargate-voice-ai V3 with:
- Tool calling integration via LLM handler + ToolExecutor
- Timer service for workout countdown timers
- Per-turn system prompt updates from session manager
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from calorify.voice.pipeline.core.config import PipelineConfig
from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    AudioReceivedEvent,
    EventType,
    LLMCompleteEvent,
    PipelineStartedEvent,
    PipelineStoppedEvent,
    STTCommitEvent,
)

# Adapters
from calorify.voice.pipeline.adapters.elevenlabs_stt import ElevenLabsSTT
from calorify.voice.pipeline.adapters.cartesia_stt import CartesiaSTT
from calorify.voice.pipeline.adapters.cartesia_tts import CartesiaTTS
from calorify.voice.pipeline.adapters.deepgram_stt import DeepgramSTT
from calorify.voice.llm import create_llm_provider

# Components
from calorify.voice.pipeline.components.stt_adapter import STTAdapterComponent
from calorify.voice.pipeline.components.batch_stt_adapter import BatchSTTAdapterComponent
from calorify.voice.pipeline.components.tts_adapter import TTSAdapterComponent
from calorify.voice.pipeline.components.turn_detector import TurnDetectorComponent
from calorify.voice.pipeline.components.llm_handler import LLMHandlerComponent
from calorify.voice.pipeline.components.barge_in import BargeInComponent
from calorify.voice.pipeline.components.speculation import SpeculationComponent
from calorify.voice.pipeline.components.inactivity_monitor import InactivityMonitorComponent
from calorify.voice.pipeline.components.question_tracker import QuestionTrackerComponent
from calorify.voice.pipeline.components.timer_service import TimerServiceComponent
from calorify.voice.prompt_builder import QuestionTrackingState

logger = logging.getLogger(__name__)

AudioOutputCallback = Callable[[bytes], None]


class Pipeline:
    """Voice Pipeline Coordinator.

    Wires up all components:
    - Event Bus (central communication)
    - STT Adapter (audio -> transcripts)
    - Turn Detector (is user done?)
    - LLM Handler (generate responses with tool calling)
    - TTS Adapter (text -> audio)
    - Barge-in (handle interruptions)
    - Speculation (latency optimisation)
    - Timer Service (workout countdown timers)
    - Sound Cue (spoken phrase placeholders for audio cues)
    - Question Tracker (background LLM coverage checks)
    - Inactivity Monitor (workout mode auto-end)
    """

    def __init__(
        self,
        config: PipelineConfig,
        audio_callback: Optional[AudioOutputCallback] = None,
        tool_executor: Optional[Any] = None,
        question_tracking: Optional[QuestionTrackingState] = None,
        transcript_fn: Optional[Any] = None,
        enable_inactivity_monitor: bool = False,
        on_auto_end: Optional[Any] = None,
        prompt_rebuild_fn: Optional[Any] = None,
    ) -> None:
        self.config = config
        self._audio_callback = audio_callback
        self._prompt_rebuild_fn = prompt_rebuild_fn

        # Event bus
        self.bus = EventBus()

        # Adapters — STT provider is switchable via config.stt.provider.
        # ``deepgram`` and ``cartesia`` are duck-typed alternatives to
        # ``elevenlabs`` (default); ``BatchSTTAdapterComponent`` only
        # calls ``transcribe_batch`` so any adapter exposing that method
        # works.
        if config.stt.provider == "deepgram":
            self._stt_adapter = DeepgramSTT()
            logger.info(
                "[PIPELINE] Using Deepgram Nova-3 (batch + %d keyterms)",
                len(config.stt.batch_keyterms),
            )
        elif config.stt.provider == "cartesia":
            self._stt_adapter = CartesiaSTT()
            logger.info("[PIPELINE] Using Cartesia STT (ink-whisper)")
        else:
            self._stt_adapter = ElevenLabsSTT()
            if config.stt.batch_enabled:
                logger.info(
                    "[PIPELINE] Using ElevenLabs STT V2 (realtime VAD + batch, %d keyterms)",
                    len(config.stt.batch_keyterms),
                )
            else:
                logger.info("[PIPELINE] Using ElevenLabs STT V1 (realtime-only)")
        self._tts_adapter = CartesiaTTS()

        # LLM provider — switchable via config.llm.provider
        if config.llm.provider == "openai":
            self._llm_adapter = create_llm_provider("openai")
            logger.info("[PIPELINE] Using OpenAI LLM (%s)", config.llm.model)
        else:
            self._llm_adapter = create_llm_provider("groq")
            logger.info("[PIPELINE] Using Groq LLM (%s)", config.llm.model)

        # Turn detection always uses Groq — it just classifies
        # DONE/MID_SENTENCE/THINKING and needs speed (~100ms), not
        # reasoning power. OpenAI reasoning models burn all tokens
        # on internal thinking and return empty.
        self._turn_detect_adapter = create_llm_provider("groq")
        self._turn_detector = TurnDetectorComponent(
            event_bus=self.bus,
            llm_provider=self._turn_detect_adapter,
            model=config.turn_detection.model,
            timeout_secs=config.turn_detection.timeout_secs,
        )

        # Components — V1 (realtime) or V2 (batch) STT adapter
        if config.stt.batch_enabled:
            self._stt_component = BatchSTTAdapterComponent(
                event_bus=self.bus,
                stt_provider=self._stt_adapter,
                vad_silence_threshold_secs=config.stt.vad_silence_threshold_secs,
                batch_silence_threshold_ms=config.stt.batch_silence_threshold_ms,
                batch_keyterms=config.stt.batch_keyterms,
                batch_temperature=config.stt.batch_temperature,
                sample_rate=config.stt.sample_rate,
                speaker_centroid=config.speaker_gate.centroid,
                speaker_embeddings=config.speaker_gate.embeddings,
                speaker_threshold=config.speaker_gate.threshold,
                speaker_gate_enabled=config.speaker_gate.enabled,
            )
        else:
            self._stt_component = STTAdapterComponent(
                event_bus=self.bus,
                stt_provider=self._stt_adapter,
                vad_silence_threshold_secs=config.stt.vad_silence_threshold_secs,
            )

        self._llm_handler = LLMHandlerComponent(
            event_bus=self.bus,
            llm_provider=self._llm_adapter,
            system_prompt=config.system_prompt,
            model=config.llm.model,
            max_tokens=config.llm.max_tokens,
            temperature=config.llm.temperature,
            tool_definitions=config.tool_definitions,
            tool_executor=tool_executor,
            reasoning_effort=config.llm.reasoning_effort,
        )

        self._tts_component = TTSAdapterComponent(
            event_bus=self.bus,
            tts_provider=self._tts_adapter,
            voice_id=config.tts.voice_id,
            speed=config.tts.speed,
            audio_callback=audio_callback,
        )

        self._barge_in = BargeInComponent(event_bus=self.bus)

        # Timer service (workout mode) — publishes TimerStartedEvent /
        # TimerAlertEvent / TimerCancelledEvent on the bus. The
        # UIEventEmitter (instantiated in ws_server) forwards them to
        # the WebSocket as JSON UI events. No TTS audio is generated
        # for timers anymore.
        self._timer_service = TimerServiceComponent(event_bus=self.bus)

        # Question tracker (optional — only when questions are provided)
        self._question_tracker: Optional[QuestionTrackerComponent] = None
        if question_tracking and question_tracking.pending:
            self._question_tracker = QuestionTrackerComponent(
                event_bus=self.bus,
                question_tracking=question_tracking,
                transcript_fn=transcript_fn,
                on_coverage_change=self._on_question_coverage_change,
            )

        # Inactivity monitor (optional — workout mode only)
        self._inactivity_monitor: Optional[InactivityMonitorComponent] = None
        if enable_inactivity_monitor:
            self._inactivity_monitor = InactivityMonitorComponent(
                event_bus=self.bus,
                tts_speak_fn=self._tts_component.speak,
                on_auto_end=on_auto_end,
            )

        # Speculation (optional — disabled when batch STT is active since
        # there are no realtime partials to speculate on; early batch fire
        # at silence threshold is the latency optimisation instead).
        self._speculation: Optional[SpeculationComponent] = None
        if config.speculation.enabled and not config.stt.batch_enabled:
            self._speculation = SpeculationComponent(
                event_bus=self.bus,
                turn_detector=self._turn_detector,
                llm_handler=self._llm_handler,
                trigger_silence_ms=config.speculation.silence_trigger_ms,
                min_transcript_length=config.speculation.min_transcript_length,
            )
            self._turn_detector.set_speculation(self._speculation)

        # State
        self._is_running = False
        self._conversation_history: list[dict[str, str]] = []

    async def start(self) -> None:
        """Start the pipeline — connects all providers and starts components."""
        if self._is_running:
            return

        logger.info("[PIPELINE] Starting...")

        await self.bus.start()

        # Start components (order matters for event handler registration)
        await self._stt_component.start()
        if self._speculation:
            await self._speculation.start()
        await self._turn_detector.start()
        await self._llm_handler.start()
        await self._tts_component.start()
        await self._barge_in.start()
        await self._timer_service.start()
        if self._question_tracker:
            await self._question_tracker.start()
        if self._inactivity_monitor:
            await self._inactivity_monitor.start()

        # Track conversation history
        self.bus.subscribe(EventType.STT_COMMIT, self._track_user_message)
        self.bus.subscribe(EventType.LLM_COMPLETE, self._track_ai_response)

        self._is_running = True
        await self.bus.publish(PipelineStartedEvent())
        logger.info("[PIPELINE] Ready")

    async def stop(self) -> None:
        """Stop the pipeline — disconnects all providers and stops components."""
        if not self._is_running:
            return

        self._is_running = False

        # Stop in reverse order
        if self._inactivity_monitor:
            await self._inactivity_monitor.stop()
        if self._question_tracker:
            await self._question_tracker.stop()
        await self._timer_service.stop()
        if self._speculation:
            await self._speculation.stop()
        await self._barge_in.stop()
        await self._tts_component.stop()
        await self._llm_handler.stop()
        await self._turn_detector.stop()
        await self._stt_component.stop()

        # Disconnect adapters
        await self._turn_detect_adapter.disconnect()
        await self._llm_adapter.disconnect()
        await self._tts_adapter.disconnect()

        await self.bus.publish(PipelineStoppedEvent())
        await self.bus.stop()
        logger.info("[PIPELINE] Stopped")

    async def send_audio(self, audio_data: bytes) -> None:
        """Send audio chunk to the pipeline (from Twilio)."""
        if not self._is_running:
            return
        await self.bus.publish(AudioReceivedEvent(audio_data=audio_data))

    def set_audio_callback(self, callback: AudioOutputCallback) -> None:
        self._audio_callback = callback
        self._tts_component.audio_callback = callback

    async def speak(self, text: str, emotion: Optional[str] = None) -> None:
        """Speak text directly (e.g. greeting)."""
        await self._tts_component.speak(text, emotion)

    def update_system_prompt(self, prompt: str) -> None:
        """Update the system prompt for the next LLM call."""
        self._llm_handler.set_system_prompt(prompt)

    def update_tool_definitions(self, tools: Optional[list[dict]]) -> None:
        """Update tool definitions for the next LLM call."""
        self._llm_handler.set_tool_definitions(tools)

    def _on_question_coverage_change(self) -> None:
        """Called by QuestionTracker when questions move from pending to covered.

        Rebuilds the system prompt so the LLM sees updated Layer 6
        (pending/covered lists) on the next turn. Without this, the
        prompt stays frozen from session start and the LLM doesn't
        know which questions have been covered.
        """
        if self._prompt_rebuild_fn:
            try:
                new_prompt = self._prompt_rebuild_fn()
                self._llm_handler.set_system_prompt(new_prompt)
            except Exception:
                logger.warning(
                    "[PIPELINE] Failed to rebuild prompt after coverage change",
                    exc_info=True,
                )

    def disable_llm_handler(self) -> None:
        """Disable the LLM handler — unsubscribe from TURN_COMPLETE.

        Used when the WorkoutEngine takes over utterance handling.
        The LLM handler stops processing turns but stays alive for
        potential re-enable (e.g. if workout ends and returns to standard).
        """
        self.bus.unsubscribe(EventType.TURN_COMPLETE, self._llm_handler._on_turn_complete)
        logger.info("[PIPELINE] LLM handler disabled (unsubscribed from TURN_COMPLETE)")

    def enable_llm_handler(self) -> None:
        """Re-enable the LLM handler — subscribe back to TURN_COMPLETE."""
        self.bus.subscribe(EventType.TURN_COMPLETE, self._llm_handler._on_turn_complete)
        logger.info("[PIPELINE] LLM handler enabled (subscribed to TURN_COMPLETE)")

    async def disable_speculation(self) -> None:
        """Disable the pipeline's SpeculationComponent.

        Must be called when the WorkoutEngine takes over, because the
        pipeline speculation runs turn detection + LLM speculatively
        and publishes LLMCompleteEvent directly to TTS — bypassing the
        WorkoutEngine entirely and causing duplicate responses.

        The WorkoutEngine has its own speculation (WorkoutSpeculationCache)
        that handles speculation through the classifier pipeline instead.
        """
        if self._speculation:
            await self._speculation.stop()
            logger.info("[PIPELINE] Speculation disabled")

    async def enable_speculation(self) -> None:
        """Re-enable the pipeline's SpeculationComponent."""
        if self._speculation:
            await self._speculation.start()
            logger.info("[PIPELINE] Speculation enabled")

    def pause_inactivity_monitor(self) -> None:
        """Suppress inactivity warnings / auto-end during session hibernation.

        Called by the session registry when a WebSocket disconnects without
        an explicit end, so the user's 20-minute grace window is not
        truncated by the inactivity monitor's 15-minute auto-end.
        """
        if self._inactivity_monitor is not None:
            self._inactivity_monitor.pause()

    def resume_inactivity_monitor(self) -> None:
        """Re-enable inactivity monitoring after a session resume.

        Resets the activity timer so the hibernated time does not count
        against the user.
        """
        if self._inactivity_monitor is not None:
            self._inactivity_monitor.resume()

    # -- History tracking --

    async def _track_user_message(self, event: STTCommitEvent) -> None:
        if event.text:
            self._conversation_history.append(
                {"role": "user", "content": event.text}
            )

    async def _track_ai_response(self, event: LLMCompleteEvent) -> None:
        if event.text:
            self._conversation_history.append(
                {"role": "assistant", "content": event.text}
            )

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def is_speaking(self) -> bool:
        return self._tts_component.is_playing

    @property
    def conversation_history(self) -> list[dict[str, str]]:
        return list(self._conversation_history)

    async def close(self) -> None:
        """Alias for stop()."""
        await self.stop()
