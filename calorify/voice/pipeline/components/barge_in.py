"""
Barge-in Component — detects when user interrupts AI speech.

Uses TWO detection mechanisms:
1. Server-side: tracks estimated playback duration from TTS audio bytes sent.
   TTS generates faster than real-time (8s of audio in 3s), so we can't rely
   on TTSCompleteEvent to know when the user finishes hearing the AI. Instead
   we track bytes sent and estimate playback time.
2. Client-side: Flutter sends {"type": "user_interrupted", "audio_played_ms": N}
   when it detects the user speaking during playback. This is handled by the
   ws_server message loop, not this component.
"""

from __future__ import annotations

import asyncio
import logging
import time

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    BargeInEvent,
    EventType,
    SpeechStartedEvent,
    TTSChunkEvent,
    TTSCompleteEvent,
    TTSStartedEvent,
)

logger = logging.getLogger(__name__)

# PCM16 16kHz mono: 2 bytes per sample, 16000 samples per second
BYTES_PER_SECOND = 2 * 16000


class BargeInComponent:
    """Publishes BARGE_IN when user starts speaking during estimated TTS playback.

    The key insight: TTS generates audio faster than real-time. Cartesia may
    produce 8 seconds of audio in 3 seconds, firing TTSCompleteEvent at second 3.
    But the user is still hearing the audio until second 8. We track total bytes
    sent via TTS_CHUNK events and estimate when playback would end on the client.
    """

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus
        self._tts_text = ""
        self._tts_started_at: float = 0.0
        self._tts_bytes_sent: int = 0
        self._tts_generation_done: bool = False
        # Estimated wall-clock time when the client would finish playing
        self._estimated_playback_end: float = 0.0
        # Grace period after estimated playback end (account for network jitter)
        self._playback_grace_seconds: float = 1.5

    @property
    def is_tts_playing(self) -> bool:
        """True if we estimate the client is still playing TTS audio."""
        if self._tts_started_at == 0.0:
            return False
        now = time.monotonic()
        deadline = self._estimated_playback_end + self._playback_grace_seconds
        playing = now < deadline
        return playing

    async def start(self) -> None:
        self.bus.subscribe(EventType.SPEECH_STARTED, self._on_speech_started)
        self.bus.subscribe(EventType.TTS_STARTED, self._on_tts_started)
        self.bus.subscribe(EventType.TTS_CHUNK, self._on_tts_chunk)
        self.bus.subscribe(EventType.TTS_COMPLETE, self._on_tts_complete)
        logger.debug("[BARGE-IN] Started")

    async def stop(self) -> None:
        self.bus.unsubscribe(EventType.SPEECH_STARTED, self._on_speech_started)
        self.bus.unsubscribe(EventType.TTS_STARTED, self._on_tts_started)
        self.bus.unsubscribe(EventType.TTS_CHUNK, self._on_tts_chunk)
        self.bus.unsubscribe(EventType.TTS_COMPLETE, self._on_tts_complete)

    async def _on_speech_started(self, event: SpeechStartedEvent) -> None:
        playing = self.is_tts_playing
        logger.info(
            "[BARGE-IN] SpeechStartedEvent — is_tts_playing=%s "
            "(bytes_sent=%d, est_playback=%.1fs, elapsed=%.1fs, gen_done=%s)",
            playing,
            self._tts_bytes_sent,
            self._tts_bytes_sent / BYTES_PER_SECOND if self._tts_bytes_sent else 0,
            time.monotonic() - self._tts_started_at if self._tts_started_at else 0,
            self._tts_generation_done,
        )
        if playing and self._tts_bytes_sent > 0:
            played_seconds = time.monotonic() - self._tts_started_at
            total_seconds = self._tts_bytes_sent / BYTES_PER_SECOND
            logger.info(
                "[BARGE-IN] ══ INTERRUPT ══ User spoke during estimated playback "
                "(~%.1fs of %.1fs played). Firing BargeInEvent. text='%s'",
                played_seconds,
                total_seconds,
                self._tts_text[:60],
            )
            await self.bus.publish(
                BargeInEvent(interrupted_text=self._tts_text)
            )
            self._reset()

    async def _on_tts_started(self, event: TTSStartedEvent) -> None:
        self._tts_text = event.text
        self._tts_started_at = time.monotonic()
        self._tts_bytes_sent = 0
        self._tts_generation_done = False
        self._estimated_playback_end = time.monotonic()  # will grow with chunks
        logger.info(
            "[BARGE-IN] TTS started — tracking playback. text='%s'",
            event.text[:60],
        )

    async def _on_tts_chunk(self, event: TTSChunkEvent) -> None:
        if event.audio_data:
            self._tts_bytes_sent += len(event.audio_data)
            # Recalculate estimated playback end from start time + total audio duration
            total_audio_seconds = self._tts_bytes_sent / BYTES_PER_SECOND
            self._estimated_playback_end = self._tts_started_at + total_audio_seconds

    async def _on_tts_complete(self, event: TTSCompleteEvent) -> None:
        self._tts_generation_done = True
        total_audio = self._tts_bytes_sent / BYTES_PER_SECOND
        elapsed = time.monotonic() - self._tts_started_at if self._tts_started_at else 0
        remaining = max(0, total_audio - elapsed)
        logger.info(
            "[BARGE-IN] TTS generation done (%.1fs elapsed). "
            "Audio: %.1fs total, ~%.1fs still playing on client. "
            "Barge-in window stays open for %.1fs more.",
            elapsed,
            total_audio,
            remaining,
            remaining + self._playback_grace_seconds,
        )
        # Do NOT reset! Keep is_tts_playing True until estimated playback ends.

    def force_stop(self) -> None:
        """Called when we receive client-side user_interrupted signal."""
        logger.info("[BARGE-IN] Force stop — client confirmed barge-in")
        self._reset()

    def _reset(self) -> None:
        self._tts_text = ""
        self._tts_started_at = 0.0
        self._tts_bytes_sent = 0
        self._tts_generation_done = False
        self._estimated_playback_end = 0.0
