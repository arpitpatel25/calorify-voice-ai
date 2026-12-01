"""
STT Adapter Component — bridges STT provider to the event bus.

Replicated from fargate-voice-ai V3. Handles:
- Audio forwarding to ElevenLabs STT
- Adaptive grace period for slow speakers
- Silence monitoring for speculation trigger
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    AudioReceivedEvent,
    EventType,
    SilenceDetectedEvent,
    SpeechStartedEvent,
    SpeechStoppedEvent,
    STTCommitEvent,
    STTPartialEvent,
)
from typing import Union

from calorify.voice.pipeline.adapters.elevenlabs_stt import ElevenLabsSTT
from calorify.voice.pipeline.adapters.cartesia_stt import CartesiaSTT
from calorify.voice.pipeline.utils.noise_filter import is_noise_only, strip_noise_annotations

logger = logging.getLogger(__name__)

# Type alias for either STT provider (they share the same interface)
STTProvider = Union[ElevenLabsSTT, CartesiaSTT]

# Grace period thresholds
FAST_SPEAKER_WPS = 5.0
SLOW_SPEAKER_WPS = 2.5
MAX_GRACE_PERIOD = 1.0
MIN_GRACE_PERIOD = 0.1


class STTAdapterComponent:
    """Bridges audio events to STT provider and publishes transcript events."""

    def __init__(
        self,
        event_bus: EventBus,
        stt_provider: STTProvider,
        silence_check_interval_ms: int = 50,
        vad_silence_threshold_secs: float = 0.6,
    ) -> None:
        self.bus = event_bus
        self.stt = stt_provider
        self.silence_check_interval_ms = silence_check_interval_ms
        self.vad_silence_threshold_secs = vad_silence_threshold_secs

        self._last_audio_time: float = 0.0
        self._last_partial_time: float = 0.0
        self._current_partial: str = ""
        self._is_speaking: bool = False
        self._silence_task: Optional[asyncio.Task] = None
        self._silence_published: set[int] = set()
        self._pending_commit: Optional[str] = None
        self._pending_commit_task: Optional[asyncio.Task] = None
        self._last_committed_text: str = ""
        self._last_committed_at: float = 0.0

    async def start(self) -> None:
        self.bus.subscribe(EventType.AUDIO_RECEIVED, self._on_audio_received)
        self.stt.set_callbacks(
            on_partial=self._on_stt_partial,
            on_commit=self._on_stt_commit,
            on_speech_start=self._on_speech_start,
            on_speech_stop=self._on_speech_stop,
        )
        await self.stt.connect(vad_silence_threshold=self.vad_silence_threshold_secs)
        self._silence_task = asyncio.create_task(self._silence_monitor())
        logger.debug("[STT-ADAPTER] Started (VAD: %.1fs)", self.vad_silence_threshold_secs)

    async def stop(self) -> None:
        if self._silence_task:
            self._silence_task.cancel()
            try:
                await self._silence_task
            except asyncio.CancelledError:
                pass
        self._cancel_pending_commit()
        await self.stt.disconnect()
        self.bus.unsubscribe(EventType.AUDIO_RECEIVED, self._on_audio_received)

    # -- Event handlers --

    async def _on_audio_received(self, event: AudioReceivedEvent) -> None:
        self._last_audio_time = time.time()
        await self.stt.send_audio(event.audio_data)

    def _on_stt_partial(self, text: str) -> None:
        self._last_partial_time = time.time()
        text = strip_noise_annotations(text)
        if not text:
            return  # noise-only partial — don't publish
        self._current_partial = text
        self._silence_published.clear()
        self.bus.publish_sync(STTPartialEvent(text=text))

    def _on_stt_commit(self, text: str) -> None:
        duration_ms = (
            (time.time() - self._last_partial_time) * 1000
            if self._last_partial_time > 0
            else 0.0
        )
        self._current_partial = ""
        self._silence_published.clear()

        text = strip_noise_annotations(text)
        if not text:
            logger.debug("[STT] Dropped noise-only commit")
            return

        # Deduplicate: ElevenLabs sometimes fires the same commit twice
        # within a short window. Drop the duplicate to prevent ghost barge-ins.
        now = time.time()
        if text == self._last_committed_text and (now - self._last_committed_at) < 2.0:
            logger.info('[STT] Dropped duplicate commit: "%s"', text[:60])
            return
        self._last_committed_text = text
        self._last_committed_at = now

        wps = self.stt.speaking_speed
        grace = self._calculate_grace_period(wps)

        if grace >= MIN_GRACE_PERIOD:
            self._pending_commit = text
            self._pending_commit_task = asyncio.get_event_loop().create_task(
                self._delayed_commit(text, duration_ms, grace)
            )
            logger.info('[STT] "%s" (%.1f wps, grace: %.0fms)', text, wps, grace * 1000)
        else:
            self.bus.publish_sync(STTCommitEvent(text=text, duration_ms=duration_ms))
            logger.info('[STT] "%s"', text)

    def _on_speech_start(self) -> None:
        self._is_speaking = True
        self._silence_published.clear()
        self._cancel_pending_commit()
        self.bus.publish_sync(SpeechStartedEvent())

    def _on_speech_stop(self) -> None:
        self._is_speaking = False
        self.bus.publish_sync(SpeechStoppedEvent())

    # -- Grace period --

    def _calculate_grace_period(self, wps: float) -> float:
        if wps <= 0 or wps >= FAST_SPEAKER_WPS:
            return 0.0
        speed_range = FAST_SPEAKER_WPS - SLOW_SPEAKER_WPS
        grace_factor = min(1.0, (FAST_SPEAKER_WPS - wps) / speed_range)
        return grace_factor * MAX_GRACE_PERIOD

    async def _delayed_commit(self, text: str, duration_ms: float, grace: float) -> None:
        try:
            await asyncio.sleep(grace)
            if self._pending_commit == text:
                self._pending_commit = None
                await self.bus.publish(STTCommitEvent(text=text, duration_ms=duration_ms))
        except asyncio.CancelledError:
            self._pending_commit = None

    def _cancel_pending_commit(self) -> None:
        if self._pending_commit_task and not self._pending_commit_task.done():
            self._pending_commit_task.cancel()
        self._pending_commit = None
        self._pending_commit_task = None

    # -- Silence monitoring --

    async def _silence_monitor(self) -> None:
        check_interval = self.silence_check_interval_ms / 1000.0
        silence_thresholds = [200, 400, 600]
        while True:
            try:
                await asyncio.sleep(check_interval)
                if not self._current_partial:
                    continue
                silence_ms = int((time.time() - self._last_partial_time) * 1000)
                for threshold in silence_thresholds:
                    if silence_ms >= threshold and threshold not in self._silence_published:
                        self._silence_published.add(threshold)
                        self.bus.publish_sync(SilenceDetectedEvent(duration_ms=threshold))
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("[STT-ADAPTER] Silence monitor error")

    @property
    def current_partial(self) -> str:
        return self._current_partial

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking
