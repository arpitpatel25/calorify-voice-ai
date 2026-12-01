"""
Audio Adapter — bridges PyAudio (local mic/speaker) with the Pipeline EventBus.

Capture flow:  Mic (PCM16 24kHz) → resample → PCM16 16kHz → pipeline.send_audio()
Playback flow: TTS_CHUNK (PCM16 16kHz) → resample → PCM16 24kHz → speaker buffer

Requires: pip install pyaudio
"""

from __future__ import annotations

import asyncio
import audioop
import logging
import threading
from typing import Optional

import pyaudio

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    BargeInEvent,
    EventType,
    TTSChunkEvent,
    TTSCompleteEvent,
    TTSStartedEvent,
)
from calorify.voice.tests.interactive.session_recorder import SessionRecorder

logger = logging.getLogger(__name__)

# Local audio settings (PyAudio)
LOCAL_SAMPLE_RATE = 24000
LOCAL_CHANNELS = 1
LOCAL_FORMAT = pyaudio.paInt16
LOCAL_CHUNK_FRAMES = 960  # 40ms at 24kHz

# Pipeline audio settings
PRODUCTION_SAMPLE_RATE = 16000


# ---------------------------------------------------------------------------
# Format conversion
# ---------------------------------------------------------------------------

def pcm16_resample(pcm_data: bytes) -> bytes:
    """Resample PCM16 from local 24kHz to pipeline 16kHz."""
    resampled, _ = audioop.ratecv(pcm_data, 2, 1, LOCAL_SAMPLE_RATE, PRODUCTION_SAMPLE_RATE, None)
    return resampled


def pcm16_upsample(pcm_data: bytes) -> bytes:
    """Resample PCM16 from pipeline 16kHz to local 24kHz for speaker playback."""
    resampled, _ = audioop.ratecv(pcm_data, 2, 1, PRODUCTION_SAMPLE_RATE, LOCAL_SAMPLE_RATE, None)
    return resampled


# ---------------------------------------------------------------------------
# Audio Adapter
# ---------------------------------------------------------------------------

class AudioAdapter:
    """Bridges local microphone/speaker with the voice Pipeline.

    Usage:
        adapter = AudioAdapter(pipeline)
        await adapter.start()
        # ... pipeline runs ...
        await adapter.stop()
    """

    def __init__(
        self,
        event_bus: EventBus,
        send_audio_fn,  # async callable(bytes) — pipeline.send_audio
        recorder: Optional[SessionRecorder] = None,
    ) -> None:
        self._bus = event_bus
        self._send_audio = send_audio_fn
        self._recorder = recorder

        self._pa: Optional[pyaudio.PyAudio] = None
        self._mic_stream = None
        self._speaker_stream = None

        # Speaker output buffer (thread-safe)
        self._speaker_buffer = bytearray()
        self._speaker_lock = threading.Lock()

        # Control
        self._running = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None

        # Mic muting — suppress mic while TTS is playing to prevent echo/feedback
        self._mic_muted = False
        self._unmute_task: Optional[asyncio.Task] = None

    async def start(self) -> None:
        """Start mic capture and speaker output."""
        self._loop = asyncio.get_running_loop()
        self._pa = pyaudio.PyAudio()
        self._running = True

        # Open speaker output stream
        self._speaker_stream = self._pa.open(
            format=LOCAL_FORMAT,
            channels=LOCAL_CHANNELS,
            rate=LOCAL_SAMPLE_RATE,
            output=True,
            frames_per_buffer=LOCAL_CHUNK_FRAMES,
            stream_callback=self._speaker_callback,
        )

        # Open mic input stream
        self._mic_stream = self._pa.open(
            format=LOCAL_FORMAT,
            channels=LOCAL_CHANNELS,
            rate=LOCAL_SAMPLE_RATE,
            input=True,
            frames_per_buffer=LOCAL_CHUNK_FRAMES,
            stream_callback=self._mic_callback,
        )

        # Subscribe to TTS and barge-in events
        self._bus.subscribe(EventType.TTS_CHUNK, self._on_tts_chunk)
        self._bus.subscribe(EventType.TTS_STARTED, self._on_tts_started)
        self._bus.subscribe(EventType.TTS_COMPLETE, self._on_tts_complete)
        self._bus.subscribe(EventType.BARGE_IN, self._on_barge_in)

        self._mic_stream.start_stream()
        self._speaker_stream.start_stream()

        logger.info("[AUDIO] Started — mic and speaker active")

    async def stop(self) -> None:
        """Stop mic capture and speaker output."""
        self._running = False

        self._cancel_unmute_task()
        self._bus.unsubscribe(EventType.TTS_CHUNK, self._on_tts_chunk)
        self._bus.unsubscribe(EventType.TTS_STARTED, self._on_tts_started)
        self._bus.unsubscribe(EventType.TTS_COMPLETE, self._on_tts_complete)
        self._bus.unsubscribe(EventType.BARGE_IN, self._on_barge_in)

        if self._mic_stream:
            self._mic_stream.stop_stream()
            self._mic_stream.close()
            self._mic_stream = None

        if self._speaker_stream:
            self._speaker_stream.stop_stream()
            self._speaker_stream.close()
            self._speaker_stream = None

        if self._pa:
            self._pa.terminate()
            self._pa = None

        logger.info("[AUDIO] Stopped")

    # -- Mic capture (PyAudio callback → pipeline) --

    def _mic_callback(self, in_data, frame_count, time_info, status):
        """PyAudio mic callback — runs in audio thread."""
        if not self._running or in_data is None:
            return (None, pyaudio.paContinue)

        # Always record mic audio (even when muted, to keep timeline intact)
        if self._recorder and in_data:
            self._recorder.record_mic(in_data)

        if self._mic_muted:
            return (None, pyaudio.paContinue)

        try:
            pipeline_audio = pcm16_resample(in_data)
            # Schedule async send on the main event loop (captured at start())
            if self._loop and self._loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self._send_audio(pipeline_audio), self._loop
                )
        except Exception:
            logger.exception("[AUDIO] Mic callback error")

        return (None, pyaudio.paContinue)

    # -- Mic muting during TTS playback (echo suppression) --

    def _cancel_unmute_task(self) -> None:
        """Cancel any pending delayed unmute."""
        if self._unmute_task and not self._unmute_task.done():
            self._unmute_task.cancel()
        self._unmute_task = None

    async def _on_tts_started(self, event: TTSStartedEvent) -> None:
        """Mute mic when AI starts speaking to prevent echo feedback."""
        self._cancel_unmute_task()
        self._mic_muted = True

    async def _on_tts_complete(self, event: TTSCompleteEvent) -> None:
        """Unmute mic after speaker buffer drains (normal completion)."""
        self._cancel_unmute_task()
        self._unmute_task = asyncio.create_task(self._delayed_unmute())

    async def _on_barge_in(self, event: BargeInEvent) -> None:
        """Unmute mic immediately when user interrupts AI speech."""
        self._cancel_unmute_task()
        self._mic_muted = False

    async def _delayed_unmute(self) -> None:
        """Wait for speaker buffer to drain, then unmute mic."""
        try:
            while self.speaker_buffer_ms > 50:
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.5)
            self._mic_muted = False
        except asyncio.CancelledError:
            pass

    # -- Speaker output (TTS events → PyAudio) --

    async def _on_tts_chunk(self, event: TTSChunkEvent) -> None:
        """Handle TTS audio chunk — convert and queue for speaker."""
        if event.audio_data:
            try:
                pcm_audio = pcm16_upsample(event.audio_data)
                with self._speaker_lock:
                    self._speaker_buffer.extend(pcm_audio)
            except Exception:
                logger.exception("[AUDIO] TTS chunk conversion error")

    def _speaker_callback(self, in_data, frame_count, time_info, status):
        """PyAudio speaker callback — runs in audio thread."""
        bytes_needed = frame_count * 2  # 2 bytes per PCM16 sample

        with self._speaker_lock:
            available = len(self._speaker_buffer)
            if available >= bytes_needed:
                data = bytes(self._speaker_buffer[:bytes_needed])
                del self._speaker_buffer[:bytes_needed]
            else:
                # Partial data + silence padding
                data = bytes(self._speaker_buffer) + b"\x00" * (bytes_needed - available)
                self._speaker_buffer.clear()

        # Record AI audio at playback rate (not arrival rate)
        if self._recorder:
            self._recorder.record_ai(data)

        return (data, pyaudio.paContinue)

    @property
    def speaker_buffer_ms(self) -> float:
        """Approximate buffered audio in milliseconds."""
        with self._speaker_lock:
            samples = len(self._speaker_buffer) // 2
        return (samples / LOCAL_SAMPLE_RATE) * 1000
