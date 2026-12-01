"""Offline benchmark — measures FAR/FRR sweep over thresholds.

Usage:
    python -m calorify.voice.speaker_id.benchmark \
        --enrolled 'path/to/enrolled_*.wav' \
        --impostor 'path/to/impostor_*.wav' \
        --enroll-count 3
"""
from __future__ import annotations

import argparse
import glob
from pathlib import Path

import numpy as np
import soundfile as sf

from calorify.voice.speaker_id.enrollment import EnrollmentSession
from calorify.voice.speaker_id.verifier import SpeakerVerifier


def _load(p: Path) -> bytes:
    data, sr = sf.read(str(p), dtype="int16")
    assert sr == 16000, f"Expected 16kHz, got {sr} in {p}"
    if data.ndim == 2:
        data = data[:, 0]
    return data.tobytes()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--enrolled", nargs="+", required=True,
                    help="Glob(s) for enrolled user WAVs (16kHz mono PCM16)")
    ap.add_argument("--impostor", nargs="+", required=True,
                    help="Glob(s) for impostor WAVs")
    ap.add_argument("--enroll-count", type=int, default=3,
                    help="How many enrolled clips to use for centroid")
    args = ap.parse_args()

    enrolled = sorted(sum([glob.glob(g) for g in args.enrolled], []))
    impostor = sorted(sum([glob.glob(g) for g in args.impostor], []))
    assert len(enrolled) > args.enroll_count, (
        f"Need at least {args.enroll_count + 1} enrolled clips, got {len(enrolled)}"
    )

    session = EnrollmentSession(min_total_secs=4.0)
    for f in enrolled[: args.enroll_count]:
        session.add_chunk(_load(Path(f)))
    centroid = session.finalize()

    verifier = SpeakerVerifier.get()
    held_out = enrolled[args.enroll_count:]

    true_scores = [
        verifier.cosine(verifier.embed(_load(Path(f))), centroid) for f in held_out
    ]
    false_scores = [
        verifier.cosine(verifier.embed(_load(Path(f))), centroid) for f in impostor
    ]

    print(f"Enrolled held-out ({len(true_scores)}): "
          f"{[f'{s:.3f}' for s in true_scores]}")
    print(f"Impostor          ({len(false_scores)}): "
          f"{[f'{s:.3f}' for s in false_scores]}")
    print()
    print(f"{'threshold':>10} {'FAR':>8} {'FRR':>8}")
    for t in np.arange(0.30, 0.95, 0.05):
        far = sum(1 for s in false_scores if s >= t) / max(len(false_scores), 1)
        frr = sum(1 for s in true_scores if s < t) / max(len(true_scores), 1)
        print(f"{t:>10.2f} {far:>8.2%} {frr:>8.2%}")


if __name__ == "__main__":
    main()
