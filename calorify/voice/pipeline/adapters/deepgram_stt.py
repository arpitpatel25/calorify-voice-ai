"""Deepgram Nova-3 STT adapter.

Drop-in alternative to ``ElevenLabsSTT`` for the existing
``BatchSTTAdapterComponent``. Uses Deepgram's prerecorded (batch) API
with Nova-3 + keyterm prompting + smart formatting + numerals.

Design choices:

- **Batch, not streaming.** The pipeline already has Silero VAD that
  commits utterances on speech boundaries; passing the committed PCM
  to a single batch call is simpler than running a streaming WebSocket
  alongside our local VAD. Latency difference is small for short
  utterances; the architectural simplicity wins.

- **Duck-typed to ElevenLabsSTT.** Same method names, same signatures
  on ``connect``/``disconnect``/``send_audio``/``set_callbacks``/
  ``transcribe_batch``. Methods that don't apply to a batch-only
  adapter are no-ops. ``BatchSTTAdapterComponent`` only ever calls
  ``transcribe_batch`` for the actual work, so the no-ops don't hurt.

- **English-only by default.** The current pipeline is English-first.
  Multi-language is a separate decision; if/when needed, add a
  ``language`` constructor arg.

Env var: ``DEEPGRAM_API_KEY``
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import wave
from typing import Callable, Optional

logger = logging.getLogger(__name__)

OnPartialCallback = Callable[[str], None]
OnCommitCallback = Callable[[str], None]
OnSpeechStartCallback = Callable[[], None]
OnSpeechStopCallback = Callable[[], None]


def _pcm16_to_wav(pcm_data: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw PCM16 mono in a WAV container for Deepgram's prerecorded API."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return buf.getvalue()


class DeepgramSTT:
    """Deepgram Nova-3 prerecorded STT adapter.

    Compatible with ``BatchSTTAdapterComponent`` via duck typing —
    exposes the same surface as ``ElevenLabsSTT``.
    """

    def __init__(self, api_key: Optional[str] = None) -> None:
        self._api_key = api_key or os.getenv("DEEPGRAM_API_KEY")
        if not self._api_key:
            raise ValueError("DEEPGRAM_API_KEY not set")

        # Lazy import — keeps this module importable on Lambda even
        # though deepgram-sdk lives in requirements-ec2.txt only.
        from deepgram import DeepgramClient

        self._client = DeepgramClient(api_key=self._api_key)
        self._connected = False
        self._sample_rate = 16000

    # ------------------------------------------------------------------
    # ElevenLabsSTT-compatible surface (batch only — streaming is no-op)
    # ------------------------------------------------------------------

    async def connect(
        self,
        sample_rate: int = 16000,
        encoding: str = "pcm16",
        language: str = "en",
        vad_silence_threshold: float = 0.6,
    ) -> bool:
        """No-op for batch mode. Returns True so callers think we connected."""
        self._sample_rate = sample_rate
        self._connected = True
        logger.info(
            "[STT] Deepgram Nova-3 ready (sample_rate=%d, language=%s)",
            sample_rate, language,
        )
        return True

    async def disconnect(self) -> None:
        self._connected = False
        logger.info("[STT] Deepgram disconnected")

    def set_callbacks(
        self,
        on_partial: Optional[OnPartialCallback] = None,
        on_commit: Optional[OnCommitCallback] = None,
        on_speech_start: Optional[OnSpeechStartCallback] = None,
        on_speech_stop: Optional[OnSpeechStopCallback] = None,
    ) -> None:
        """Streaming callbacks don't apply to a batch adapter — ignored."""
        return

    async def send_audio(self, audio_data: bytes) -> None:
        """Streaming send doesn't apply to a batch adapter — ignored.
        ``BatchSTTAdapterComponent`` calls ``transcribe_batch`` instead."""
        return

    @property
    def is_connected(self) -> bool:
        return self._connected

    # ------------------------------------------------------------------
    # Batch transcription — the actual work
    # ------------------------------------------------------------------

    async def transcribe_batch(
        self,
        pcm_audio: bytes,
        sample_rate: int = 16000,
        keyterms: Optional[list[str]] = None,
        temperature: float = 0.0,  # accepted for interface parity; Deepgram doesn't use it
    ) -> str:
        """Transcribe a complete PCM16 mono buffer using Deepgram Nova-3.

        Returns the transcribed text, or empty string on error.

        Settings (chosen for accuracy on workout/food vocabulary):
        - model: nova-3                — most accurate Deepgram model
        - language: en
        - punctuate: True              — for clean LLM input
        - smart_format: True           — "one eighty five" → "185"
        - numerals: True               — explicit numeric formatting
        - keyterm: <list>              — Nova-3 keyterm prompting
        - diarize: False               — pipeline doesn't need it; this
                                          adapter is identity-agnostic
        """
        if len(pcm_audio) < sample_rate * 2 * 0.3:  # <300ms — skip
            logger.debug("[STT-BATCH] Audio too short (<300ms), skipping")
            return ""

        from deepgram import PrerecordedOptions

        wav_data = _pcm16_to_wav(pcm_audio, sample_rate)
        options = PrerecordedOptions(
            model="nova-3",
            language="en",
            punctuate=True,
            smart_format=True,
            numerals=True,
            diarize=False,
            keyterm=list(keyterms) if keyterms else None,
        )
        payload = {"buffer": wav_data}

        try:
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self._client.listen.rest.v("1").transcribe_file(
                    payload, options,
                ),
            )
        except Exception:
            logger.exception("[STT-BATCH] Deepgram transcription error")
            return ""

        try:
            text = (
                response.results.channels[0].alternatives[0].transcript or ""
            ).strip()
        except (AttributeError, IndexError):
            logger.warning("[STT-BATCH] Deepgram unexpected response shape")
            return ""

        if text:
            logger.info('[STT-BATCH] Deepgram: "%s"', text[:80])
        return text

    # ------------------------------------------------------------------
    # Properties exposed by ElevenLabsSTT — stubbed for compatibility
    # ------------------------------------------------------------------

    @property
    def last_partial(self) -> str:
        return ""

    @property
    def speaking_speed(self) -> float:
        return 0.0

    @property
    def avg_word_gap(self) -> float:
        return 0.0
