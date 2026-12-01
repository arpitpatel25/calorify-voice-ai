"""
ElevenLabs STT adapter.

Handles ElevenLabs Scribe V2 WebSocket streaming.
Replicated from fargate-voice-ai V3 with import path updates.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import time
import wave
from typing import Callable, Optional

logger = logging.getLogger(__name__)

OnPartialCallback = Callable[[str], None]
OnCommitCallback = Callable[[str], None]
OnSpeechStartCallback = Callable[[], None]
OnSpeechStopCallback = Callable[[], None]


def _calculate_speaking_speed(words: list) -> float:
    """Calculate speaking speed from word timestamps."""
    if not words or len(words) < 2:
        return 0.0
    first_start = words[0].get("start", 0)
    last_end = words[-1].get("end", 0)
    duration_secs = last_end - first_start
    if duration_secs <= 0:
        return 0.0
    return len(words) / duration_secs


def _safe_payload(data) -> str:
    """Render an SDK event payload to a short, safe string for logs.

    Caps length at 400 chars so a misbehaving server doesn't flood journalctl.
    Handles dict / Pydantic-like / arbitrary objects without raising.
    """
    if data is None:
        return "None"
    try:
        if isinstance(data, dict):
            s = repr(data)
        elif hasattr(data, "model_dump"):
            s = repr(data.model_dump())  # type: ignore[attr-defined]
        elif hasattr(data, "__dict__"):
            s = repr(vars(data))
        else:
            s = repr(data)
    except Exception:
        s = "<unrenderable payload>"
    if len(s) > 400:
        s = s[:397] + "..."
    return s


def _pcm16_to_wav(pcm_data: bytes, sample_rate: int = 16000) -> bytes:
    """Convert raw PCM16 bytes to WAV format for the batch API."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return buf.getvalue()


class ElevenLabsSTT:
    """ElevenLabs Scribe V2 STT adapter.

    Features:
    - WebSocket streaming to ElevenLabs
    - VAD-based commit (automatic silence detection)
    - Callbacks for partial/commit/speech events
    - Audio buffering for efficient transmission
    - Speaking speed tracking for adaptive grace periods
    - Auto-reconnect on unexpected connection close
    """

    MAX_RECONNECT_ATTEMPTS = 5
    RECONNECT_BASE_DELAY = 1.0  # seconds, doubles each attempt

    # Replay buffer — covers the ~1s reconnect gap so audio mid-utterance
    # isn't lost when ElevenLabs closes the session (observed at ~15-17s
    # cadence, undocumented session_time_limit). Sized to hold the audio
    # accumulated since the last server-side commit; trimmed on commit.
    REPLAY_BUFFER_MAX_BYTES = 16000 * 2 * 4  # ~4s at 16kHz PCM16 = 128KB

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key or os.getenv("ELEVENLABS_API_KEY")
        if not self._api_key:
            raise ValueError("ELEVENLABS_API_KEY not set")

        from elevenlabs import ElevenLabs as ElevenLabsClient

        self._client = ElevenLabsClient(api_key=self._api_key)
        self._connection = None
        self._is_connected = False
        self._intentional_close = False

        # Stored connect params for reconnection
        self._connect_params: dict = {}

        # Callbacks
        self._on_partial: Optional[OnPartialCallback] = None
        self._on_commit: Optional[OnCommitCallback] = None
        self._on_speech_start: Optional[OnSpeechStartCallback] = None
        self._on_speech_stop: Optional[OnSpeechStopCallback] = None

        # Audio buffer (outgoing chunk batching)
        self._audio_buffer = bytearray()
        self._buffer_lock = asyncio.Lock()
        self._buffer_size = 6400  # ~200ms at 16kHz PCM16 (2 bytes/sample × 16000 × 0.2s)
        self._buffer_flush_task: Optional[asyncio.Task] = None
        self._last_flush_time = 0.0

        # Reconnect-replay buffer — audio sent since the last commit. Replayed
        # to the server immediately after a reconnect to bridge the gap left
        # by an unexpected close. Trimmed on COMMITTED_TRANSCRIPT.
        self._replay_buffer = bytearray()
        self._replay_lock = asyncio.Lock()

        # Reconnect state
        self._reconnect_task: Optional[asyncio.Task] = None

        # State
        self._last_partial_text = ""
        self._speech_started = False
        self._speaking_speed: float = 0.0
        self._avg_word_gap: float = 0.0

        # Per-session diagnostics — reset at each connect(), logged on close.
        self._session_index = 0  # cumulative session counter (1 = first ever)
        self._session_start: float = 0.0
        self._session_bytes_sent = 0
        self._session_partials = 0
        self._session_commits = 0
        self._session_errors = 0
        self._session_replay_bytes = 0  # how many replay bytes we resent this session
        self._last_close_code: Optional[int] = None
        self._last_close_reason: Optional[str] = None
        self._last_session_id: Optional[str] = None

    def set_callbacks(
        self,
        on_partial: Optional[OnPartialCallback] = None,
        on_commit: Optional[OnCommitCallback] = None,
        on_speech_start: Optional[OnSpeechStartCallback] = None,
        on_speech_stop: Optional[OnSpeechStopCallback] = None,
    ) -> None:
        self._on_partial = on_partial
        self._on_commit = on_commit
        self._on_speech_start = on_speech_start
        self._on_speech_stop = on_speech_stop

    async def connect(
        self,
        sample_rate: int = 16000,
        encoding: str = "pcm16",
        language: str = "en",
        vad_silence_threshold: float = 0.6,
    ) -> bool:
        # Store params for reconnection
        self._connect_params = {
            "sample_rate": sample_rate,
            "encoding": encoding,
            "language": language,
            "vad_silence_threshold": vad_silence_threshold,
        }
        self._intentional_close = False
        return await self._do_connect()

    async def _do_connect(self) -> bool:
        """Internal connect — used by both initial connect and reconnect."""
        try:
            from elevenlabs import (
                AudioFormat,
                CommitStrategy,
                RealtimeAudioOptions,
                RealtimeEvents,
            )

            params = self._connect_params
            audio_format = (
                AudioFormat.ULAW_8000 if params.get("encoding") == "mulaw" else AudioFormat.PCM_16000
            )

            self._connection = await self._client.speech_to_text.realtime.connect(
                RealtimeAudioOptions(
                    model_id="scribe_v2_realtime",
                    audio_format=audio_format,
                    sample_rate=params.get("sample_rate", 16000),
                    language_code=params.get("language", "en"),
                    commit_strategy=CommitStrategy.VAD,
                    vad_silence_threshold_secs=params.get("vad_silence_threshold", 0.6),
                    include_timestamps=True,
                )
            )

            # Core transcript events
            self._connection.on(RealtimeEvents.PARTIAL_TRANSCRIPT, self._handle_partial)
            self._connection.on(RealtimeEvents.COMMITTED_TRANSCRIPT, self._handle_commit)
            self._connection.on(
                RealtimeEvents.COMMITTED_TRANSCRIPT_WITH_TIMESTAMPS,
                self._handle_commit_with_timestamps,
            )

            # Lifecycle
            self._connection.on(RealtimeEvents.SESSION_STARTED, self._handle_session_started)
            self._connection.on(RealtimeEvents.CLOSE, self._handle_close)

            # All error / session-end events — register each so we know exactly
            # which one fired. They are also re-emitted as the generic ERROR
            # event by the SDK; we keep the generic catch-all too.
            self._connection.on(RealtimeEvents.ERROR, self._handle_error)
            for ev_name in (
                "AUTH_ERROR",
                "QUOTA_EXCEEDED",
                "COMMIT_THROTTLED",
                "TRANSCRIBER_ERROR",
                "UNACCEPTED_TERMS_ERROR",
                "RATE_LIMITED",
                "INPUT_ERROR",
                "QUEUE_OVERFLOW",
                "RESOURCE_EXHAUSTED",
                "SESSION_TIME_LIMIT_EXCEEDED",
                "CHUNK_SIZE_EXCEEDED",
                "INSUFFICIENT_AUDIO_ACTIVITY",
            ):
                ev = getattr(RealtimeEvents, ev_name, None)
                if ev is not None:
                    self._connection.on(ev, self._make_named_error_handler(ev_name))

            # Reset per-session diagnostics
            self._is_connected = True
            self._last_flush_time = asyncio.get_event_loop().time()
            self._session_index += 1
            self._session_start = time.monotonic()
            self._session_bytes_sent = 0
            self._session_partials = 0
            self._session_commits = 0
            self._session_errors = 0
            self._session_replay_bytes = 0
            self._last_close_code = None
            self._last_close_reason = None
            self._last_session_id = None

            # Only start buffer flush loop if not already running
            if self._buffer_flush_task is None or self._buffer_flush_task.done():
                self._buffer_flush_task = asyncio.create_task(self._buffer_flush_loop())

            logger.info(
                "[STT] Connected to ElevenLabs Scribe V2 | session=%d | format=%s | sr=%d | vad_silence=%.2fs",
                self._session_index,
                str(audio_format),
                params.get("sample_rate", 16000),
                params.get("vad_silence_threshold", 0.6),
            )

            # If we have buffered audio from before the close, replay it now
            # so the words mid-utterance don't get dropped at the seam.
            if self._session_index > 1:
                asyncio.create_task(self._replay_buffered_audio())

            return True

        except Exception:
            logger.exception("[STT] Connection failed")
            self._is_connected = False
            return False

    async def disconnect(self) -> None:
        self._intentional_close = True
        self._is_connected = False
        # Cancel any pending reconnect
        if self._reconnect_task and not self._reconnect_task.done():
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
            self._reconnect_task = None
        if self._buffer_flush_task:
            self._buffer_flush_task.cancel()
            try:
                await self._buffer_flush_task
            except asyncio.CancelledError:
                pass
        async with self._buffer_lock:
            if self._audio_buffer:
                await self._flush_buffer()
        async with self._replay_lock:
            self._replay_buffer.clear()
        if self._connection:
            try:
                await self._connection.close()
            except Exception:
                logger.warning("[STT] Close error", exc_info=True)
            self._connection = None
        logger.info("[STT] Disconnected")

    async def transcribe_batch(
        self,
        pcm_audio: bytes,
        sample_rate: int = 16000,
        keyterms: Optional[list[str]] = None,
        temperature: float = 0.0,
    ) -> str:
        """Transcribe audio using the batch scribe_v2 API.

        More accurate than realtime — uses domain keyterms and deterministic decoding.
        Returns the transcribed text, or empty string on error.
        """
        if len(pcm_audio) < sample_rate * 2 * 0.3:  # <300ms, skip
            logger.debug("[STT-BATCH] Audio too short (<300ms), skipping")
            return ""

        wav_data = _pcm16_to_wav(pcm_audio, sample_rate)

        try:
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self._client.speech_to_text.convert(
                    model_id="scribe_v2",
                    file=wav_data,
                    language_code="en",
                    tag_audio_events=False,
                    num_speakers=1,
                    timestamps_granularity="word",
                    temperature=temperature,
                    **({"keyterms": keyterms} if keyterms else {}),
                ),
            )
            text = response.text.strip() if response.text else ""
            logger.info('[STT-BATCH] "%s"', text[:80])
            return text
        except Exception:
            logger.exception("[STT-BATCH] Batch transcription error")
            return ""

    async def send_audio(self, audio_data: bytes) -> None:
        if not self._is_connected or not self._connection:
            return
        async with self._buffer_lock:
            self._audio_buffer.extend(audio_data)
            if len(self._audio_buffer) >= self._buffer_size:
                await self._flush_buffer()

    async def _flush_buffer(self) -> None:
        if not self._audio_buffer or not self._connection:
            return
        audio_data = bytes(self._audio_buffer)
        self._audio_buffer.clear()
        self._last_flush_time = asyncio.get_event_loop().time()
        try:
            audio_base64 = base64.b64encode(audio_data).decode("utf-8")
            await self._connection.send(
                {"audio_base_64": audio_base64, "sample_rate": self._connect_params.get("sample_rate", 16000)}
            )
            self._session_bytes_sent += len(audio_data)
            # Mirror into replay buffer so we can resend on reconnect.
            async with self._replay_lock:
                self._replay_buffer.extend(audio_data)
                # Cap the replay buffer at REPLAY_BUFFER_MAX_BYTES (drop oldest)
                overflow = len(self._replay_buffer) - self.REPLAY_BUFFER_MAX_BYTES
                if overflow > 0:
                    del self._replay_buffer[:overflow]
        except Exception:
            logger.error("[STT] Send error", exc_info=True)

    async def _replay_buffered_audio(self) -> None:
        """Resend audio accumulated since the last commit to bridge a reconnect."""
        async with self._replay_lock:
            if not self._replay_buffer:
                logger.info("[STT] No buffered audio to replay")
                return
            payload = bytes(self._replay_buffer)
        if not self._connection:
            return
        try:
            audio_base64 = base64.b64encode(payload).decode("utf-8")
            await self._connection.send(
                {"audio_base_64": audio_base64, "sample_rate": self._connect_params.get("sample_rate", 16000)}
            )
            self._session_replay_bytes = len(payload)
            self._session_bytes_sent += len(payload)
            logger.info(
                "[STT] Replayed %d bytes (~%.2fs) on session %d to bridge reconnect gap",
                len(payload),
                len(payload) / (16000 * 2),
                self._session_index,
            )
        except Exception:
            logger.error("[STT] Replay send error", exc_info=True)

    async def _buffer_flush_loop(self) -> None:
        flush_interval = 0.1
        while self._is_connected:
            try:
                await asyncio.sleep(flush_interval)
                async with self._buffer_lock:
                    now = asyncio.get_event_loop().time()
                    if self._audio_buffer and (now - self._last_flush_time) >= flush_interval:
                        await self._flush_buffer()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.error("[STT] Flush loop error", exc_info=True)

    # -- Provider callbacks (sync, called from ElevenLabs SDK) --

    def _handle_partial(self, data) -> None:
        text = data.get("text", "") if isinstance(data, dict) else getattr(data, "text", "")
        if text:
            self._session_partials += 1
            self._last_partial_text = text
            if not self._speech_started:
                self._speech_started = True
                if self._on_speech_start:
                    self._on_speech_start()
            if self._on_partial:
                self._on_partial(text)

    def _handle_commit(self, data) -> None:
        text = data.get("text", "") if isinstance(data, dict) else getattr(data, "text", "")
        text = text.strip() if text else ""
        if not text and self._last_partial_text:
            text = self._last_partial_text
        self._session_commits += 1
        # Audio up to this commit was processed server-side. Clear the replay
        # buffer so a future reconnect doesn't replay duplicate content.
        # Schedule a non-blocking clear (we're in a sync SDK callback).
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(self._clear_replay_buffer())
        except RuntimeError:
            pass
        if text and self._on_commit:
            self._on_commit(text)
        self._last_partial_text = ""
        self._speech_started = False
        if self._on_speech_stop:
            self._on_speech_stop()

    async def _clear_replay_buffer(self) -> None:
        async with self._replay_lock:
            self._replay_buffer.clear()

    def _handle_session_started(self, data=None) -> None:
        """Server-confirmed session start. Carries the session_id we can log."""
        session_id = None
        if isinstance(data, dict):
            session_id = data.get("session_id") or data.get("id")
        elif data is not None:
            session_id = getattr(data, "session_id", None) or getattr(data, "id", None)
        self._last_session_id = session_id
        logger.info(
            "[STT] session_started | session=%d | session_id=%s | payload=%s",
            self._session_index,
            session_id,
            _safe_payload(data),
        )

    def _handle_commit_with_timestamps(self, data) -> None:
        words = data.get("words", []) if isinstance(data, dict) else getattr(data, "words", [])
        if words and len(words) >= 2:
            self._speaking_speed = _calculate_speaking_speed(words)
            gaps = []
            for i in range(1, len(words)):
                prev_end = words[i - 1].get("end", 0)
                curr_start = words[i].get("start", 0)
                gap = curr_start - prev_end
                if gap > 0:
                    gaps.append(gap)
            if gaps:
                self._avg_word_gap = sum(gaps) / len(gaps)

    def _handle_error(self, data=None) -> None:
        """Catch-all error handler. Specific error events route through
        ``_make_named_error_handler`` first; this fires for either path so we
        always have a record."""
        self._session_errors += 1
        logger.error(
            "[STT] Provider error | session=%d | payload=%s",
            self._session_index,
            _safe_payload(data),
        )

    def _make_named_error_handler(self, event_name: str):
        """Build a per-event handler that logs the specific server event
        before the generic ERROR handler also fires."""

        def _handler(data=None) -> None:
            logger.error(
                "[STT] %s | session=%d | bytes_sent=%d | partials=%d | commits=%d | "
                "duration=%.1fs | payload=%s",
                event_name,
                self._session_index,
                self._session_bytes_sent,
                self._session_partials,
                self._session_commits,
                time.monotonic() - self._session_start if self._session_start else 0.0,
                _safe_payload(data),
            )

        return _handler

    def _handle_close(self, data=None) -> None:
        self._is_connected = False

        # Try to recover the underlying WS close code / reason — the SDK
        # doesn't pass it through the CLOSE event, but the websocket object
        # retains it after the recv loop exits.
        close_code: Optional[int] = None
        close_reason: Optional[str] = None
        try:
            ws = getattr(self._connection, "websocket", None) if self._connection else None
            if ws is not None:
                close_code = getattr(ws, "close_code", None)
                close_reason = getattr(ws, "close_reason", None)
        except Exception:
            pass
        self._last_close_code = close_code
        self._last_close_reason = close_reason

        duration = (time.monotonic() - self._session_start) if self._session_start else 0.0

        if self._intentional_close:
            logger.info(
                "[STT] Connection closed (intentional) | session=%d | duration=%.1fs | "
                "bytes_sent=%d | partials=%d | commits=%d | errors=%d | replay_bytes=%d | "
                "close_code=%s | close_reason=%s",
                self._session_index,
                duration,
                self._session_bytes_sent,
                self._session_partials,
                self._session_commits,
                self._session_errors,
                self._session_replay_bytes,
                close_code,
                close_reason,
            )
            return

        logger.warning(
            "[STT] Connection closed unexpectedly | session=%d | duration=%.1fs | "
            "bytes_sent=%d | partials=%d | commits=%d | errors=%d | replay_bytes=%d | "
            "close_code=%s | close_reason=%s | session_id=%s — scheduling reconnect",
            self._session_index,
            duration,
            self._session_bytes_sent,
            self._session_partials,
            self._session_commits,
            self._session_errors,
            self._session_replay_bytes,
            close_code,
            close_reason,
            self._last_session_id,
        )

        # Schedule reconnect on the event loop (this callback is sync)
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                self._reconnect_task = loop.create_task(self._auto_reconnect())
        except RuntimeError:
            logger.error("[STT] Cannot schedule reconnect — no event loop")

    async def _auto_reconnect(self) -> None:
        """Reconnect with exponential backoff."""
        for attempt in range(1, self.MAX_RECONNECT_ATTEMPTS + 1):
            delay = self.RECONNECT_BASE_DELAY * (2 ** (attempt - 1))
            logger.info("[STT] Reconnect attempt %d/%d in %.1fs...", attempt, self.MAX_RECONNECT_ATTEMPTS, delay)
            await asyncio.sleep(delay)

            if self._intentional_close:
                logger.info("[STT] Reconnect cancelled (intentional close)")
                return

            success = await self._do_connect()
            if success:
                logger.info("[STT] Reconnected successfully on attempt %d", attempt)
                return

        logger.error("[STT] Failed to reconnect after %d attempts", self.MAX_RECONNECT_ATTEMPTS)

    @property
    def is_connected(self) -> bool:
        return self._is_connected

    @property
    def last_partial(self) -> str:
        return self._last_partial_text

    @property
    def speaking_speed(self) -> float:
        return self._speaking_speed

    @property
    def avg_word_gap(self) -> float:
        return self._avg_word_gap
