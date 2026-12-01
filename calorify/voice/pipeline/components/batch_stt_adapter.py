"""
Batch STT Adapter Component (V2) — uses batch API for accurate transcription.

Drop-in replacement for STTAdapterComponent. Uses dual-mode STT:
- Realtime STT (scribe_v2_realtime) for streaming to ElevenLabs
- Batch STT (scribe_v2) with domain keyterms for accurate transcription
- Local Silero VAD for reliable speech detection (~1ms per chunk)

Pre-roll buffer + local VAD design:
- A rolling pre-roll buffer always keeps the last ~2s of audio
- Local VAD scores each audio chunk — when speech is detected, the pre-roll
  is frozen into the utterance buffer (captures speech onset)
- Audio appends to the utterance buffer while VAD detects speech
- On silence threshold → fire batch with clean utterance audio
- After commit → utterance buffer clears, pre-roll resumes

To switch back to V1 (realtime-only), set batch_enabled=False in STTConfig.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Optional, Union

if TYPE_CHECKING:
    import numpy as np

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    AudioReceivedEvent,
    EventType,
    SilenceDetectedEvent,
    SpeechStartedEvent,
    SpeechStoppedEvent,
    STTCommitEvent,
)
from calorify.voice.pipeline.adapters.elevenlabs_stt import ElevenLabsSTT
from calorify.voice.pipeline.adapters.cartesia_stt import CartesiaSTT
from calorify.voice.pipeline.utils.noise_filter import strip_noise_annotations
from calorify.voice.pipeline.utils.local_vad import LocalVAD


logger = logging.getLogger(__name__)

STTProvider = Union[ElevenLabsSTT, CartesiaSTT]

# Pre-roll: keep last 2 seconds of audio so we capture speech onset.
PREROLL_SECS = 2.0

# Silence thresholds to publish events for other components
SILENCE_THRESHOLDS_MS = [200, 400]


class BatchSTTAdapterComponent:
    """Bridges audio events to STT provider with batch transcription.

    Uses local Silero VAD for speech detection instead of relying on
    the ElevenLabs realtime VAD (which fires on ambient noise).
    Realtime STT is still connected for streaming audio to ElevenLabs.
    """

    def __init__(
        self,
        event_bus: EventBus,
        stt_provider: STTProvider,
        silence_check_interval_ms: int = 50,
        vad_silence_threshold_secs: float = 0.6,
        # Batch config
        batch_silence_threshold_ms: int = 400,
        batch_keyterms: Optional[list[str]] = None,
        batch_temperature: float = 0.0,
        sample_rate: int = 16000,
        # Speaker-ID gate (opt-in; disabled unless embedding(s) provided AND enabled=True)
        speaker_centroid: Optional["np.ndarray"] = None,
        speaker_embeddings: Optional[list] = None,
        speaker_threshold: float = 0.3,
        speaker_gate_enabled: bool = False,
    ) -> None:
        self.bus = event_bus
        self.stt = stt_provider
        self.silence_check_interval_ms = silence_check_interval_ms
        self.vad_silence_threshold_secs = vad_silence_threshold_secs

        # Batch config
        self._batch_silence_threshold_ms = batch_silence_threshold_ms
        self._batch_keyterms = batch_keyterms or []
        self._batch_temperature = batch_temperature
        self._sample_rate = sample_rate

        # Local VAD — replaces ElevenLabs VAD for recording decisions
        self._vad = LocalVAD(sample_rate=sample_rate, threshold=0.5)

        # Pre-roll: rolling buffer of last N seconds of audio.
        self._preroll_chunks: list[bytes] = []
        self._preroll_max_bytes = int(PREROLL_SECS * sample_rate * 2)

        # Utterance buffer: grows while VAD detects speech.
        self._utterance_buffer = bytearray()
        self._recording = False
        self._last_speech_time: float = 0.0  # last time VAD detected speech

        # State
        self._is_speaking: bool = False  # local VAD speech state
        self._silence_task: Optional[asyncio.Task] = None
        self._silence_published: set[int] = set()

        # Batch state
        self._pending_batch_task: Optional[asyncio.Task] = None
        self._batch_fired: bool = False
        self._last_committed_text: str = ""
        self._last_committed_at: float = 0.0

        # Speaker-ID gate config — top-K embeddings preferred, single
        # centroid wrapped as a 1-element list for backwards compat.
        if speaker_embeddings:
            self._speaker_embeddings = list(speaker_embeddings)
        elif speaker_centroid is not None:
            self._speaker_embeddings = [speaker_centroid]
        else:
            self._speaker_embeddings = []
        self._speaker_threshold = speaker_threshold
        self._speaker_gate_enabled = bool(
            speaker_gate_enabled and self._speaker_embeddings
        )

    async def start(self) -> None:
        self.bus.subscribe(EventType.AUDIO_RECEIVED, self._on_audio_received)
        # Realtime STT still runs (streams audio + opens the session) but we
        # don't consume its VAD or partial events — Local VAD + batch STT do
        # everything. No callbacks registered.
        self.stt.set_callbacks(
            on_partial=None,
            on_commit=None,
            on_speech_start=None,
            on_speech_stop=None,
        )
        await self.stt.connect(vad_silence_threshold=self.vad_silence_threshold_secs)
        self._silence_task = asyncio.create_task(self._silence_monitor())
        logger.info(
            "[STT-BATCH-ADAPTER] Started (threshold=%dms, preroll=%.1fs, %d keyterms, local VAD)",
            self._batch_silence_threshold_ms,
            PREROLL_SECS,
            len(self._batch_keyterms),
        )

    async def stop(self) -> None:
        if self._silence_task:
            self._silence_task.cancel()
            try:
                await self._silence_task
            except asyncio.CancelledError:
                pass
        self._cancel_pending_batch()
        await self.stt.disconnect()
        self.bus.unsubscribe(EventType.AUDIO_RECEIVED, self._on_audio_received)

    # -- Audio handling --

    async def _on_audio_received(self, event: AudioReceivedEvent) -> None:
        chunk = event.audio_data

        # Local VAD: check if this chunk contains speech
        chunk_is_speech = self._vad.is_speech(chunk)

        if chunk_is_speech:
            if not self._recording:
                # Speech just started — freeze pre-roll into utterance buffer
                self._utterance_buffer = bytearray(b"".join(self._preroll_chunks))
                self._preroll_chunks.clear()
                self._recording = True
                self._is_speaking = True
                self._vad.reset()
                logger.info("[STT-BATCH-ADAPTER] VAD: speech STARTED (preroll: %d bytes)", len(self._utterance_buffer))
                self.bus.publish_sync(SpeechStartedEvent())
            elif not self._is_speaking:
                # Was in inter-word silence, speech resumed
                self._is_speaking = True
                logger.info("[STT-BATCH-ADAPTER] VAD: speech RESUMED")

                # Cancel in-flight batch if user resumed
                if self._pending_batch_task and not self._pending_batch_task.done():
                    logger.info("[STT-BATCH-ADAPTER] User resumed, cancelling in-flight batch")
                    self._cancel_pending_batch()

            self._utterance_buffer.extend(chunk)
            self._last_speech_time = time.time()
            self._silence_published.clear()

        elif self._recording:
            # No speech but we're recording — keep buffering (could be
            # a brief pause between words). Silence monitor will decide
            # when to fire batch.
            self._utterance_buffer.extend(chunk)
            if self._is_speaking:
                self._is_speaking = False
                silence_since_speech = int((time.time() - self._last_speech_time) * 1000) if self._last_speech_time > 0 else 0
                logger.info("[STT-BATCH-ADAPTER] VAD: speech STOPPED (silence: %dms)", silence_since_speech)
                self.bus.publish_sync(SpeechStoppedEvent())
        else:
            # Not recording, not speech — feed pre-roll
            self._preroll_chunks.append(chunk)
            # Trim to max size
            total = sum(len(c) for c in self._preroll_chunks)
            while total > self._preroll_max_bytes and self._preroll_chunks:
                total -= len(self._preroll_chunks[0])
                self._preroll_chunks.pop(0)

        # Always stream to realtime STT (needed for realtime connection)
        await self.stt.send_audio(chunk)

    # -- Silence monitoring --

    async def _silence_monitor(self) -> None:
        """Monitor silence and fire batch at configured threshold."""
        check_interval = self.silence_check_interval_ms / 1000.0
        while True:
            try:
                await asyncio.sleep(check_interval)
                if not self._recording or self._last_speech_time <= 0:
                    continue

                silence_ms = int((time.time() - self._last_speech_time) * 1000)

                for threshold in SILENCE_THRESHOLDS_MS:
                    if silence_ms >= threshold and threshold not in self._silence_published:
                        self._silence_published.add(threshold)
                        self.bus.publish_sync(SilenceDetectedEvent(duration_ms=threshold))

                # Fire batch when silence exceeds threshold
                if (
                    silence_ms >= self._batch_silence_threshold_ms
                    and not self._batch_fired
                    and self._recording
                    and not self._is_speaking
                    and len(self._utterance_buffer) > 0
                ):
                    self._fire_batch()

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("[STT-BATCH-ADAPTER] Silence monitor error")

    # -- Batch transcription --

    def _fire_batch(self) -> None:
        """Fire batch STT. Turn detection runs on the final batch transcript."""
        audio_snapshot = bytes(self._utterance_buffer)
        min_bytes = int(0.3 * self._sample_rate * 2)  # 300ms
        if len(audio_snapshot) < min_bytes:
            logger.debug("[STT-BATCH-ADAPTER] Audio too short (%.1fs), skipping",
                        len(audio_snapshot) / (self._sample_rate * 2))
            self._reset_utterance()
            return
        self._batch_fired = True

        self._pending_batch_task = asyncio.get_running_loop().create_task(
            self._run_batch(audio_snapshot)
        )
        logger.info(
            "[STT-BATCH-ADAPTER] Fired batch (%d bytes, %.1fs audio)",
            len(audio_snapshot),
            len(audio_snapshot) / (self._sample_rate * 2),
        )

    async def _run_batch(self, audio_data: bytes) -> None:
        """Run batch transcription and publish STT_COMMIT on success."""
        start_time = time.time()
        try:
            # Duck-typed instead of isinstance(ElevenLabsSTT) so any STT
            # adapter exposing transcribe_batch (DeepgramSTT, future
            # alternatives) works. ElevenLabsSTT continues to satisfy
            # this check.
            if not hasattr(self.stt, "transcribe_batch"):
                logger.warning(
                    "[STT-BATCH-ADAPTER] Batch not supported for %s "
                    "(no transcribe_batch method)",
                    type(self.stt).__name__,
                )
                self._reset_utterance()
                return

            text = await self.stt.transcribe_batch(
                pcm_audio=audio_data,
                sample_rate=self._sample_rate,
                keyterms=self._batch_keyterms or None,
                temperature=self._batch_temperature,
            )

            duration_ms = (time.time() - start_time) * 1000

            # If user resumed speaking while batch was in-flight, discard.
            if self._is_speaking:
                logger.info("[STT-BATCH-ADAPTER] Discarding — user resumed speaking")
                self._batch_fired = False
                return

            if not text:
                logger.debug("[STT-BATCH-ADAPTER] Empty result")
                self._reset_utterance()
                return

            text = strip_noise_annotations(text)
            if not text:
                logger.debug("[STT-BATCH-ADAPTER] Noise-only result")
                self._reset_utterance()
                return

            # Deduplicate
            now = time.time()
            if text == self._last_committed_text and (now - self._last_committed_at) < 2.0:
                logger.info('[STT-BATCH] Dropped duplicate: "%s"', text[:60])
                self._reset_utterance()
                return

            # Speaker-ID gate — score the utterance and forward the
            # cosine downstream WITHOUT hard-rejecting. Previously we
            # dropped anything below threshold, which created context
            # gaps in the conversation history (chunks dropped, then
            # accepted, then dropped → LLM sees a discontinuous timeline).
            #
            # New design: always publish the commit with the voice_score
            # attached. Downstream LLMs (classifier in workout mode,
            # llm_handler in standard mode) decide what to do with it
            # based on the score band:
            #   CONFIDENT (>= 0.5)        → trust the user
            #   AMBIGUOUS (0.3-0.5)       → require strong content evidence
            #   NOT_USER  (< 0.3)         → ignore but keep in context
            #
            # Top-K verification: score = max cosine across all stored
            # enrollment embeddings. Captures voice variance (panting, mic
            # position, time of day) that a single mean centroid loses.
            #
            # Fail-open on any verifier error so we never strand the user.
            voice_score: Optional[float] = None
            if self._speaker_gate_enabled:
                try:
                    from calorify.voice.speaker_id.verifier import SpeakerVerifier
                    verifier = SpeakerVerifier.get()
                    passed, score, per_embedding = verifier.verify_topk(
                        audio_data,
                        self._speaker_embeddings,
                        threshold=self._speaker_threshold,
                    )
                except ValueError as e:
                    logger.warning("[SPEAKER-GATE] Skipped (%s); accepting", e)
                    passed, score, per_embedding = True, 0.0, []
                except Exception:
                    logger.exception("[SPEAKER-GATE] Unexpected failure; accepting")
                    passed, score, per_embedding = True, 0.0, []

                breakdown = (
                    f" per_embedding=[{', '.join(f'{s:+.3f}' for s in per_embedding)}]"
                    if per_embedding else ""
                )
                logger.info(
                    "[SPEAKER-GATE] best=%.3f threshold=%.3f passed=%s "
                    "k=%d%s text=%r",
                    score, self._speaker_threshold, passed,
                    len(self._speaker_embeddings), breakdown, text[:60],
                )
                # Forward the score regardless of `passed` — soft-reject
                # design. Downstream prompts use the band to decide.
                voice_score = score

            # NOT_USER hard-reject in code (Trapdoor T3 in
            # CLASSIFIER_CONTEXT_SPEC.md). A score below the NOT_USER
            # threshold is fully deterministic — there's no judgment for
            # the classifier LLM to add. Dropping in code saves an LLM
            # call AND makes the rule unbreakable. Note this only fires
            # when the gate is enabled (i.e., the user is enrolled);
            # unenrolled sessions skip the gate entirely.
            NOT_USER_THRESHOLD = 0.3
            if (
                self._speaker_gate_enabled
                and voice_score is not None
                and voice_score < NOT_USER_THRESHOLD
            ):
                logger.info(
                    '[SPEAKER-GATE] NOT_USER hard-reject (score=%.3f < %.2f) '
                    'text=%r',
                    voice_score, NOT_USER_THRESHOLD, text[:60],
                )
                self._last_committed_text = text
                self._last_committed_at = now
                self._reset_utterance()
                return

            self._last_committed_text = text
            self._last_committed_at = now

            logger.info('[STT-BATCH] "%s" (%.0fms)', text[:80], duration_ms)

            self._reset_utterance()
            await self.bus.publish(
                STTCommitEvent(
                    text=text, duration_ms=duration_ms, voice_score=voice_score,
                )
            )

        except asyncio.CancelledError:
            logger.debug("[STT-BATCH-ADAPTER] Batch cancelled (user resumed)")
            self._batch_fired = False
        except Exception:
            logger.exception("[STT-BATCH-ADAPTER] Batch error")
            self._reset_utterance()

    def _cancel_pending_batch(self) -> None:
        """Cancel in-flight batch. Utterance buffer preserved."""
        if self._pending_batch_task and not self._pending_batch_task.done():
            self._pending_batch_task.cancel()
        self._pending_batch_task = None
        self._batch_fired = False

    def _reset_utterance(self) -> None:
        """Reset state for the next utterance."""
        self._utterance_buffer.clear()
        self._recording = False
        self._batch_fired = False
        self._last_speech_time = 0.0
        self._pending_batch_task = None
        self._silence_published.clear()
        self._vad.reset()

    # -- Properties (same interface as STTAdapterComponent) --

    @property
    def current_partial(self) -> str:
        return ""

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking
