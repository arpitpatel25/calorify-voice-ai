"""Enrollment session: collects audio chunks and produces speaker
embeddings for the gate.

v2 (top-K) flow:
    Each enrollment clip is embedded independently (VAD-trim + peak-
    normalize + ECAPA), and the per-clip embeddings are stored as a
    list. At verify time the gate scores `max(cos(query, e_i))` across
    all stored embeddings — preserving the natural variance in the
    user's voice (panting, calm, different mic positions) rather than
    averaging it away into a single centroid.

Both APIs are available:
    - finalize_topk()  → list[ndarray]  (recommended)
    - finalize()       → ndarray (mean centroid; legacy)
"""
from __future__ import annotations

import logging

import numpy as np

from calorify.voice.speaker_id.verifier import SAMPLE_RATE, SpeakerVerifier

logger = logging.getLogger(__name__)

DEFAULT_MIN_TOTAL_SECS = 10.0
MIN_CHUNK_SECS = 1.0


class EnrollmentSession:
    def __init__(self, min_total_secs: float = DEFAULT_MIN_TOTAL_SECS) -> None:
        self._min_total_secs = min_total_secs
        self._chunks: list[bytes] = []
        self._total_bytes: int = 0

    def add_chunk(self, pcm16: bytes) -> None:
        """Add one enrollment clip (expected to be a full utterance)."""
        self._chunks.append(pcm16)
        self._total_bytes += len(pcm16)

    def total_seconds(self) -> float:
        return self._total_bytes / (SAMPLE_RATE * 2)

    def is_ready(self) -> bool:
        return self.total_seconds() >= self._min_total_secs

    def _per_clip_embeddings(self) -> list[np.ndarray]:
        if not self.is_ready():
            raise ValueError(
                f"Enrollment not enough audio: {self.total_seconds():.1f}s "
                f"(need >= {self._min_total_secs}s)"
            )
        verifier = SpeakerVerifier.get()
        min_chunk_bytes = int(MIN_CHUNK_SECS * SAMPLE_RATE * 2)
        embeddings: list[np.ndarray] = []
        for chunk in self._chunks:
            if len(chunk) < min_chunk_bytes:
                logger.debug("[ENROLLMENT] Skipping short chunk (%d bytes)", len(chunk))
                continue
            try:
                embeddings.append(verifier.embed(chunk))
            except ValueError as exc:
                # Most likely the post-VAD-trim audio fell below MIN_AUDIO_SECS.
                logger.warning("[ENROLLMENT] Dropping unusable chunk: %s", exc)
        if not embeddings:
            raise ValueError("Enrollment no usable chunks")
        return embeddings

    def finalize_topk(self) -> list[np.ndarray]:
        """Return the per-clip embeddings (top-K). Each is 192-dim,
        float32, L2-normalized."""
        embeddings = self._per_clip_embeddings()
        logger.info(
            "[ENROLLMENT] Built top-K (%d embeddings, %.1fs total audio)",
            len(embeddings),
            self.total_seconds(),
        )
        return [e.astype(np.float32) for e in embeddings]

    def finalize(self) -> np.ndarray:
        """Legacy single-centroid path (mean of per-clip embeddings)."""
        embeddings = self._per_clip_embeddings()
        centroid = np.mean(np.stack(embeddings, axis=0), axis=0)
        norm = np.linalg.norm(centroid)
        if norm > 0:
            centroid = centroid / norm
        logger.info(
            "[ENROLLMENT] Built centroid from %d clips (%.1fs total)",
            len(embeddings),
            self.total_seconds(),
        )
        return centroid.astype(np.float32)
