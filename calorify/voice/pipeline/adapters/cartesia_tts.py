"""
Cartesia TTS adapter.

Handles Cartesia Sonic 3 WebSocket streaming synthesis.
Replicated from fargate-voice-ai V3 with import path updates.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import AsyncGenerator, Optional

logger = logging.getLogger(__name__)


class CartesiaTTS:
    """Cartesia Sonic 3 TTS adapter.

    Features:
    - WebSocket streaming
    - Native PCM16 16kHz output (direct to Flutter, no conversion needed)
    - Low TTFB (~90ms)
    - Cancellation support for barge-in
    - Anti-clipping silence prepend
    - Auto-reconnect on unexpected connection close
    """

    MAX_RECONNECT_ATTEMPTS = 5
    RECONNECT_BASE_DELAY = 1.0

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key or os.getenv("CARTESIA_API_KEY")
        if not self._api_key:
            raise ValueError("CARTESIA_API_KEY not set")

        from cartesia import AsyncCartesia

        self._client = AsyncCartesia(api_key=self._api_key)
        self._ws = None
        self._is_connected = False
        self._intentional_close = False
        self._stop_requested = False
        self._generation_lock = asyncio.Lock()

    async def connect(self) -> bool:
        self._intentional_close = False
        return await self._do_connect()

    async def _do_connect(self) -> bool:
        """Internal connect — used by both initial connect and reconnect."""
        try:
            self._ws = await self._client.tts.websocket()
            self._is_connected = True
            logger.info("[TTS] Connected to Cartesia Sonic 3")
            return True
        except Exception:
            logger.exception("[TTS] Connection failed")
            self._is_connected = False
            return False

    async def _ensure_connected(self) -> bool:
        """Ensure WebSocket is connected, reconnecting if needed."""
        if self._is_connected and self._ws:
            return True
        if self._intentional_close:
            return False
        logger.warning("[TTS] Connection lost — reconnecting...")
        for attempt in range(1, self.MAX_RECONNECT_ATTEMPTS + 1):
            if self._intentional_close:
                return False
            delay = self.RECONNECT_BASE_DELAY * (2 ** (attempt - 1))
            logger.info("[TTS] Reconnect attempt %d/%d in %.1fs...", attempt, self.MAX_RECONNECT_ATTEMPTS, delay)
            await asyncio.sleep(delay)
            success = await self._do_connect()
            if success:
                logger.info("[TTS] Reconnected successfully on attempt %d", attempt)
                return True
        logger.error("[TTS] Failed to reconnect after %d attempts", self.MAX_RECONNECT_ATTEMPTS)
        return False

    async def disconnect(self) -> None:
        self._intentional_close = True
        self._is_connected = False
        self._stop_requested = True
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                logger.warning("[TTS] Close error", exc_info=True)
            self._ws = None
        if self._client:
            try:
                await self._client.close()
            except Exception:
                logger.warning("[TTS] Client close error", exc_info=True)
        logger.info("[TTS] Disconnected")

    async def synthesize(
        self,
        text: str,
        voice_id: str,
        model: str = "sonic-3",
        speed: float = 1.0,
        emotion: Optional[str] = None,
    ) -> AsyncGenerator[bytes, None]:
        """Synthesize text to speech.

        Yields:
            Audio chunks as bytes (PCM16 16kHz).
        Auto-reconnects once if the WebSocket died (idle timeout).
        """
        if not text.strip():
            return

        async with self._generation_lock:
            # Ensure connection is alive (reconnects if needed)
            if not await self._ensure_connected():
                logger.error("[TTS] Not connected and reconnect failed")
                return

            self._stop_requested = False
            retried = False

            while True:
                start_time = time.time()
                first_chunk = True

                try:
                    voice_config: dict = {"mode": "id", "id": voice_id}

                    if speed != 1.0:
                        if speed <= 0.7:
                            speed_setting = "slowest"
                        elif speed <= 0.85:
                            speed_setting = "slow"
                        elif speed >= 1.3:
                            speed_setting = "fast"
                        elif speed >= 1.15:
                            speed_setting = "faster"
                        else:
                            speed_setting = "normal"
                        voice_config["__experimental_controls"] = {"speed": speed_setting}

                    send_kwargs: dict = {
                        "model_id": model,
                        "transcript": text,
                        "voice": voice_config,
                        "stream": True,
                        "output_format": {
                            "container": "raw",
                            "encoding": "pcm_s16le",
                            "sample_rate": 16000,
                        },
                    }

                    if emotion and emotion != "neutral":
                        send_kwargs["_experimental_voice_controls"] = {
                            "emotion": [emotion],
                        }

                    stream = await self._ws.send(**send_kwargs)

                    async for output in stream:
                        if self._stop_requested:
                            break
                        if output.audio:
                            if first_chunk:
                                first_chunk = False
                                ttfb = time.time() - start_time
                                logger.debug("[TTS] TTFB: %.3fs", ttfb)
                                # 50ms PCM16 silence at 16kHz to prevent first-word clipping
                                yield b"\x00" * 1600
                            yield output.audio
                    # Success — exit the retry loop
                    break

                except asyncio.CancelledError:
                    raise
                except (RuntimeError, Exception) as exc:
                    # If WebSocket died mid-synthesis, try once to reconnect and retry
                    if not retried and not self._stop_requested:
                        retried = True
                        self._is_connected = False
                        logger.warning("[TTS] Synthesis failed (%s), reconnecting and retrying...", exc)
                        if await self._ensure_connected():
                            continue  # retry the synthesis
                    logger.exception("[TTS] Generation error")
                    break

    async def stop(self) -> None:
        """Stop current synthesis (for barge-in)."""
        self._stop_requested = True

    @property
    def is_connected(self) -> bool:
        return self._is_connected
