"""
Cartesia STT adapter.

Handles Cartesia ink-whisper WebSocket streaming.
Same interface as ElevenLabsSTT so they can be swapped via config.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Callable, Optional

logger = logging.getLogger(__name__)

OnPartialCallback = Callable[[str], None]
OnCommitCallback = Callable[[str], None]
OnSpeechStartCallback = Callable[[], None]
OnSpeechStopCallback = Callable[[], None]


class CartesiaSTT:
    """Cartesia ink-whisper STT adapter.

    Same public interface as ElevenLabsSTT:
    - set_callbacks(on_partial, on_commit, on_speech_start, on_speech_stop)
    - connect(sample_rate, encoding, language, vad_silence_threshold)
    - disconnect()
    - send_audio(audio_data)
    - Properties: is_connected, last_partial, speaking_speed, avg_word_gap
    """

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key or os.getenv("CARTESIA_API_KEY")
        if not self._api_key:
            raise ValueError("CARTESIA_API_KEY not set")

        self._ws = None
        self._is_connected = False
        self._receive_task: Optional[asyncio.Task] = None

        # Callbacks
        self._on_partial: Optional[OnPartialCallback] = None
        self._on_commit: Optional[OnCommitCallback] = None
        self._on_speech_start: Optional[OnSpeechStartCallback] = None
        self._on_speech_stop: Optional[OnSpeechStopCallback] = None

        # State
        self._last_partial_text = ""
        self._speech_started = False
        self._speaking_speed: float = 0.0
        self._avg_word_gap: float = 0.0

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
        sample_rate: int = 8000,
        encoding: str = "mulaw",
        language: str = "en",
        vad_silence_threshold: float = 0.6,
    ) -> bool:
        try:
            from cartesia import AsyncCartesia

            client = AsyncCartesia(api_key=self._api_key)

            # Map encoding to Cartesia format
            cartesia_encoding = "pcm_mulaw" if encoding == "mulaw" else "pcm_s16le"

            self._ws = await client.stt.websocket()
            await self._ws.connect(
                model="ink-whisper",
                language=language,
                encoding=cartesia_encoding,
                sample_rate=sample_rate,
                max_silence_duration_secs=vad_silence_threshold,
                min_volume=0.05,  # Ignore quiet audio to prevent hallucination on noise
            )

            self._is_connected = True
            self._receive_task = asyncio.create_task(self._receive_loop())

            logger.info("[STT] Connected to Cartesia ink-whisper (encoding=%s, sr=%d)",
                        cartesia_encoding, sample_rate)
            return True

        except Exception:
            logger.exception("[STT] Cartesia connection failed")
            self._is_connected = False
            return False

    async def disconnect(self) -> None:
        self._is_connected = False
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass
            self._receive_task = None
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                logger.warning("[STT] Cartesia close error", exc_info=True)
            self._ws = None
        logger.info("[STT] Cartesia disconnected")

    async def send_audio(self, audio_data: bytes) -> None:
        if not self._is_connected or not self._ws:
            return
        try:
            await self._ws.send(audio_data)
        except Exception:
            logger.error("[STT] Cartesia send error", exc_info=True)

    async def _receive_loop(self) -> None:
        """Listen for transcript messages from Cartesia."""
        try:
            async for message in self._ws.receive():
                if not self._is_connected:
                    break

                msg_type = message.get("type", "")

                if msg_type == "transcript":
                    text = message.get("text", "")
                    is_final = message.get("is_final", False)
                    words = message.get("words", [])

                    if is_final:
                        self._handle_commit(text, words)
                    else:
                        self._handle_partial(text)

                elif msg_type == "done":
                    logger.debug("[STT] Cartesia stream done")

                elif msg_type == "error":
                    logger.error("[STT] Cartesia error: %s", message)

        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("[STT] Cartesia receive loop error")
            self._is_connected = False

    def _handle_partial(self, text: str) -> None:
        if not text:
            return
        self._last_partial_text = text
        if not self._speech_started:
            self._speech_started = True
            if self._on_speech_start:
                self._on_speech_start()
        if self._on_partial:
            self._on_partial(text)

    def _handle_commit(self, text: str, words: list) -> None:
        text = text.strip() if text else ""
        if not text and self._last_partial_text:
            text = self._last_partial_text

        # Calculate speaking speed from word timestamps
        if words and len(words) >= 2:
            self._speaking_speed = self._calculate_speaking_speed(words)
            self._avg_word_gap = self._calculate_avg_word_gap(words)

        if text and self._on_commit:
            self._on_commit(text)

        self._last_partial_text = ""
        self._speech_started = False
        if self._on_speech_stop:
            self._on_speech_stop()

    @staticmethod
    def _calculate_speaking_speed(words: list) -> float:
        if len(words) < 2:
            return 0.0
        first_start = words[0].get("start", 0) if isinstance(words[0], dict) else getattr(words[0], "start", 0)
        last_end = words[-1].get("end", 0) if isinstance(words[-1], dict) else getattr(words[-1], "end", 0)
        duration = last_end - first_start
        return len(words) / duration if duration > 0 else 0.0

    @staticmethod
    def _calculate_avg_word_gap(words: list) -> float:
        gaps = []
        for i in range(1, len(words)):
            prev_end = words[i - 1].get("end", 0) if isinstance(words[i - 1], dict) else getattr(words[i - 1], "end", 0)
            curr_start = words[i].get("start", 0) if isinstance(words[i], dict) else getattr(words[i], "start", 0)
            gap = curr_start - prev_end
            if gap > 0:
                gaps.append(gap)
        return sum(gaps) / len(gaps) if gaps else 0.0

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
