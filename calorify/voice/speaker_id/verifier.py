"""Speaker verifier using SpeechBrain ECAPA-TDNN.

Loaded once per process (class-level singleton via `SpeakerVerifier.get()`).
Produces 192-dim L2-normalized embeddings from 16kHz mono PCM16 audio
and compares them to one or more stored embeddings via cosine similarity.

v2 enhancements (Phase 1):
    - Pre-processing: VAD-trim leading/trailing silence + peak-normalize
      volume before embedding. Cleaner input → less noisy embedding.
    - Multi-embedding verify (top-K): score = max cosine across all
      stored enrollment samples. A single-mean-centroid loses the
      natural variance in the user's voice (panting vs talking, mic
      position, time of day); top-K preserves it.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Iterable, Optional, Sequence, Union

import numpy as np
import torch

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MIN_AUDIO_SECS = 0.8  # ECAPA is unreliable below this
EMBEDDING_DIM = 192
# Permissive default — real-world ECAPA cosines for the same speaker on
# short workout-style utterances cluster in 0.4-0.8; clearly different
# speakers tend to land <0.3. Tighten via VOICE_SPEAKER_THRESHOLD if
# needed; stored per-user on User.voice_embedding_threshold for
# enrollment-time records.
DEFAULT_THRESHOLD = 0.3

# Volume normalization target peak (-3 dBFS = ~0.707).
_NORM_PEAK = 0.707


_vad_singleton: Optional[object] = None


def _get_trim_vad():
    """Lazy-cache a single LocalVAD instance for trim usage."""
    global _vad_singleton
    if _vad_singleton is not None:
        return _vad_singleton
    try:
        from calorify.voice.pipeline.utils.local_vad import LocalVAD
    except Exception:
        return None
    vad = LocalVAD(sample_rate=SAMPLE_RATE, threshold=0.5)
    vad._ensure_loaded()
    if vad._model is None:
        return None
    _vad_singleton = vad
    return _vad_singleton


def _vad_trim(pcm16: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Trim leading and trailing non-speech using Silero VAD.

    Falls back to the original audio if VAD is unavailable (no silero
    install) or fails — never throws on the verify path.
    """
    from calorify.voice.pipeline.utils.local_vad import SILERO_WINDOW_SAMPLES

    bytes_per_window = SILERO_WINDOW_SAMPLES * 2
    if len(pcm16) < bytes_per_window * 2:
        return pcm16  # too short to trim meaningfully

    vad = _get_trim_vad()
    if vad is None:
        return pcm16

    n_windows = len(pcm16) // bytes_per_window
    speech_mask: list[bool] = []
    for i in range(n_windows):
        chunk = pcm16[i * bytes_per_window:(i + 1) * bytes_per_window]
        try:
            prob = vad.speech_probability(chunk)
        except Exception:
            prob = 1.0  # fail-open: keep this window
        speech_mask.append(prob >= 0.5)

    if not any(speech_mask):
        return pcm16  # nothing detected — keep original rather than emptying

    first = next(i for i, s in enumerate(speech_mask) if s)
    last = len(speech_mask) - 1 - next(i for i, s in enumerate(reversed(speech_mask)) if s)
    start = first * bytes_per_window
    end = (last + 1) * bytes_per_window
    return pcm16[start:end]


def _peak_normalize(samples: np.ndarray) -> np.ndarray:
    """Peak-normalize float32 samples in [-1, 1] to ~-3 dBFS.

    No-op on near-silence (peak < 1e-3). Reduces variance in the
    embedding caused purely by recording level differences between
    enrollment and verification.
    """
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak < 1e-3:
        return samples
    gain = _NORM_PEAK / peak
    return samples * gain


class SpeakerVerifier:
    _instance: Optional["SpeakerVerifier"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        from speechbrain.inference.speaker import EncoderClassifier

        cache_dir = Path.home() / ".cache" / "calorify" / "speechbrain-ecapa"
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._model = EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir=str(cache_dir),
            run_opts={"device": "cpu"},
        )
        self._model.eval()
        logger.info("[SPEAKER-VERIFIER] ECAPA model loaded (cpu)")

    @classmethod
    def get(cls) -> "SpeakerVerifier":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def embed(self, pcm16: bytes, *, preprocess: bool = True) -> np.ndarray:
        """Compute a 192-dim L2-normalized embedding from 16kHz mono PCM16.

        ``preprocess=True`` (default) VAD-trims leading/trailing silence
        and peak-normalizes volume before the embed call. Pass False for
        the rare case where you have already preprocessed the audio.
        """
        if preprocess:
            pcm16 = _vad_trim(pcm16)
        min_bytes = int(MIN_AUDIO_SECS * SAMPLE_RATE * 2)
        if len(pcm16) < min_bytes:
            raise ValueError(
                f"Audio too short for embedding: {len(pcm16)} bytes "
                f"(need >= {min_bytes} for {MIN_AUDIO_SECS}s)"
            )
        samples = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32768.0
        if preprocess:
            samples = _peak_normalize(samples)
        wav = torch.from_numpy(samples).unsqueeze(0)
        with torch.no_grad():
            emb = self._model.encode_batch(wav).squeeze().cpu().numpy()
        norm = np.linalg.norm(emb)
        if norm > 0:
            emb = emb / norm
        return emb.astype(np.float32)

    @staticmethod
    def cosine(a: np.ndarray, b: np.ndarray) -> float:
        return float(np.dot(a, b))

    def verify(
        self,
        pcm16: bytes,
        centroid_or_embeddings: Union[np.ndarray, Sequence[np.ndarray]],
        threshold: float = DEFAULT_THRESHOLD,
    ) -> tuple[bool, float]:
        """Return (passed, best_cosine).

        Backwards-compatible: accepts either a single ndarray (legacy
        single-centroid path) or a sequence of ndarrays (top-K path).
        Score is `max(cos(query_emb, e) for e in embeddings)` — the
        best match across the user's enrollment samples.
        """
        passed, score, _ = self.verify_topk(pcm16, centroid_or_embeddings, threshold)
        return passed, score

    def verify_topk(
        self,
        pcm16: bytes,
        embeddings: Union[np.ndarray, Sequence[np.ndarray]],
        threshold: float = DEFAULT_THRESHOLD,
    ) -> tuple[bool, float, list[float]]:
        """Top-K verification.

        Returns (passed, best_cosine, per_embedding_cosines). Useful for
        logging which enrollment sample matched best.
        """
        embs = self._coerce_embeddings(embeddings)
        if not embs:
            raise ValueError("verify_topk requires at least one embedding")
        query = self.embed(pcm16)
        scores = [float(np.dot(query, e)) for e in embs]
        best = max(scores)
        return best >= threshold, best, scores

    @staticmethod
    def _coerce_embeddings(
        embeddings: Union[np.ndarray, Sequence[np.ndarray]],
    ) -> list[np.ndarray]:
        if isinstance(embeddings, np.ndarray):
            if embeddings.ndim == 1:
                return [embeddings.astype(np.float32)]
            if embeddings.ndim == 2:
                return [row.astype(np.float32) for row in embeddings]
            raise ValueError(
                f"Unexpected embedding ndim: {embeddings.ndim} (want 1 or 2)"
            )
        return [np.asarray(e, dtype=np.float32) for e in embeddings]
