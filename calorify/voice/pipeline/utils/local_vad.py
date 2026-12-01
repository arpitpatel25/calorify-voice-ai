"""
Local VAD using Silero — lightweight speech detection on raw PCM16 audio.

Runs in ~1ms per chunk on CPU. Used as a pre-filter before trusting
the ElevenLabs realtime VAD's speech_start events, which fire on
ambient noise and cause false batch transcription triggers.

Usage:
    vad = LocalVAD(sample_rate=16000)
    is_speech = vad.is_speech(pcm16_chunk)  # True/False
    prob = vad.speech_probability(pcm16_chunk)  # 0.0-1.0
"""

from __future__ import annotations

import logging
import struct
import time
from typing import Optional

import torch

logger = logging.getLogger(__name__)

# Silero VAD accepts specific window sizes: 512 (32ms at 16kHz) or 256 (16ms)
SILERO_WINDOW_SAMPLES = 512  # 32ms at 16kHz


class LocalVAD:
    """Lightweight local VAD using Silero model."""

    def __init__(
        self,
        sample_rate: int = 16000,
        threshold: float = 0.5,
    ) -> None:
        self._sample_rate = sample_rate
        self._threshold = threshold
        self._model: Optional[object] = None
        self._loaded = False
        self._call_count: int = 0

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        try:
            from silero_vad import load_silero_vad
            self._model = load_silero_vad()
            self._loaded = True
            logger.info("[LOCAL-VAD] Silero VAD loaded (threshold=%.2f)", self._threshold)
        except Exception:
            logger.exception("[LOCAL-VAD] Failed to load Silero VAD")
            self._loaded = True  # don't retry on every call

    def speech_probability(self, pcm16_audio: bytes) -> float:
        """Get speech probability (0.0-1.0) for a PCM16 audio chunk.

        Accepts any chunk size — internally processes in 32ms windows
        and returns the max probability across windows.
        """
        self._ensure_loaded()
        if self._model is None:
            return 0.0

        # Convert PCM16 bytes to float32 tensor
        if len(pcm16_audio) < 2:
            return 0.0
        n_samples = len(pcm16_audio) // 2
        samples = struct.unpack(f"<{n_samples}h", pcm16_audio[:n_samples * 2])
        audio = torch.tensor(samples, dtype=torch.float32) / 32768.0

        # Process in SILERO_WINDOW_SAMPLES windows, take max probability
        max_prob = 0.0
        start_time = time.monotonic()
        n_windows = 0
        for i in range(0, len(audio) - SILERO_WINDOW_SAMPLES + 1, SILERO_WINDOW_SAMPLES):
            window = audio[i:i + SILERO_WINDOW_SAMPLES]
            try:
                prob = self._model(window, self._sample_rate).item()
                max_prob = max(max_prob, prob)
                n_windows += 1
            except Exception:
                pass

        # Handle remaining samples if chunk doesn't divide evenly
        # by padding with zeros
        remaining = len(audio) % SILERO_WINDOW_SAMPLES
        if remaining > 0 and n_windows == 0:
            # Chunk smaller than one window — pad to window size
            padded = torch.zeros(SILERO_WINDOW_SAMPLES)
            padded[:len(audio)] = audio
            try:
                prob = self._model(padded, self._sample_rate).item()
                max_prob = max(max_prob, prob)
                n_windows += 1
            except Exception:
                pass

        elapsed_ms = (time.monotonic() - start_time) * 1000
        is_speech = max_prob >= self._threshold

        # Log: every speech detection + sampled silence (every 50th)
        self._call_count += 1
        if is_speech or self._call_count % 50 == 0:
            logger.debug(
                "[LOCAL-VAD] prob=%.2f %s (%.1fms, %d win)",
                max_prob,
                "SPEECH" if is_speech else "silent",
                elapsed_ms,
                n_windows,
            )

        return max_prob

    def is_speech(self, pcm16_audio: bytes) -> bool:
        """Check if audio chunk contains speech."""
        return self.speech_probability(pcm16_audio) >= self._threshold

    def reset(self) -> None:
        """Reset the model's internal state (between utterances)."""
        if self._model is not None:
            try:
                self._model.reset_states()
            except Exception:
                pass
