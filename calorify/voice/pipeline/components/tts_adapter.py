"""
TTS Adapter Component — bridges event bus to TTS provider.

Replicated from fargate-voice-ai V3 with import path updates.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable, Optional

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    BargeInEvent,
    EventType,
    LLMCompleteEvent,
    TTSChunkEvent,
    TTSCompleteEvent,
    TTSStartedEvent,
)
from calorify.voice.pipeline.adapters.cartesia_tts import CartesiaTTS

logger = logging.getLogger(__name__)

AudioOutputCallback = Callable[[bytes], None]


class TTSAdapterComponent:
    """Generates speech from LLM responses and sends audio to the output callback."""

    def __init__(
        self,
        event_bus: EventBus,
        tts_provider: CartesiaTTS,
        voice_id: str,
        speed: float = 0.85,
        audio_callback: Optional[AudioOutputCallback] = None,
    ) -> None:
        self.bus = event_bus
        self.tts = tts_provider
        self.voice_id = voice_id
        self.speed = speed
        self.audio_callback = audio_callback

        self._is_playing = False
        self._current_text = ""
        self._generation_task: Optional[asyncio.Task] = None
        self._last_bytes_sent: int = 0
        # PCM16 16kHz mono = 32000 bytes per second
        self._bytes_per_second: int = 32000

    async def start(self) -> None:
        self.bus.subscribe(EventType.LLM_COMPLETE, self._on_llm_complete)
        self.bus.subscribe(EventType.BARGE_IN, self._on_barge_in)
        await self.tts.connect()
        logger.debug("[TTS-ADAPTER] Started")

    async def stop(self) -> None:
        await self.stop_playback()
        await self.tts.disconnect()
        self.bus.unsubscribe(EventType.LLM_COMPLETE, self._on_llm_complete)
        self.bus.unsubscribe(EventType.BARGE_IN, self._on_barge_in)

    async def _on_llm_complete(self, event: LLMCompleteEvent) -> None:
        if not event.text:
            return
        self._generation_task = asyncio.create_task(
            self._generate_and_play(event.text)
        )

    async def _on_barge_in(self, event: BargeInEvent) -> None:
        await self.stop_playback()

    async def _generate_and_play(self, text: str, emotion: Optional[str] = None) -> None:
        self._is_playing = True
        self._current_text = text
        self._last_bytes_sent = 0
        await self.bus.publish(TTSStartedEvent(text=text))
        logger.info('[TTS] Speaking: "%s"', text)

        try:
            async for audio_chunk in self.tts.synthesize(
                text=text,
                voice_id=self.voice_id,
                speed=self.speed,
                emotion=emotion,
            ):
                if not self._is_playing:
                    break
                self._last_bytes_sent += len(audio_chunk)
                if self.audio_callback:
                    self.audio_callback(audio_chunk)
                await self.bus.publish(
                    TTSChunkEvent(audio_data=audio_chunk, is_final=False)
                )
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("[TTS-ADAPTER] Error")
        finally:
            self._is_playing = False
            self._current_text = ""
            # Always signal TTS stopped — whether natural completion, barge-in,
            # or error. This ensures AudioAdapter can unmute the mic.
            try:
                await self.bus.publish(TTSCompleteEvent())
            except Exception:
                pass

    async def stop_playback(self) -> None:
        if not self._is_playing:
            return
        self._is_playing = False
        await self.tts.stop()
        if self._generation_task:
            self._generation_task.cancel()
            try:
                await self._generation_task
            except asyncio.CancelledError:
                pass
            self._generation_task = None

    async def speak(self, text: str, emotion: Optional[str] = None) -> None:
        """Speak text directly (e.g. greeting)."""
        self._generation_task = asyncio.create_task(
            self._generate_and_play(text, emotion)
        )
        await self._generation_task

    @property
    def is_playing(self) -> bool:
        return self._is_playing

    @property
    def last_playback_estimate(self) -> Optional[float]:
        """Estimated playback duration in seconds for the last speak() call."""
        if self._last_bytes_sent > 0:
            return self._last_bytes_sent / self._bytes_per_second
        return None

    @property
    def current_text(self) -> str:
        return self._current_text
