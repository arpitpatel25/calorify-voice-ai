"""
Voice Enrollment Terminal App — one-time speaker-ID enrollment from a local mic.

Records 3 short phrases from the default microphone, builds the ECAPA
centroid, and writes it to User.voice_embedding in Mongo. After this,
runs of terminal_app / ws_server with VOICE_SPEAKER_GATE_ENABLED=true
will gate on this voice.

Usage:
    STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.enroll_app \\
        --user-id dev-smoke

Options:
    --user-id USER_ID       Firebase uid to enroll. Must exist in User collection.
    --clips N               Number of clips to record (default 3).
    --min-seconds SECS      Minimum total audio required (default 10).
    --threshold F           Cosine threshold to persist (default 0.65).

Requirements:
    pip install pyaudio python-dotenv
"""
from __future__ import annotations

import argparse
import audioop
import os
import sys
import time
from typing import Optional

# ---------------------------------------------------------------------------
# Bootstrap env (same pattern as terminal_app)
# ---------------------------------------------------------------------------

def _bootstrap_env() -> None:
    from dotenv import load_dotenv
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
    for env_name in [".env.dev", ".env"]:
        env_file = os.path.join(project_root, env_name)
        if os.path.exists(env_file):
            load_dotenv(env_file, override=True)
            print(f"Loaded env from {env_file}")
            break
    os.environ.setdefault("STAGE", "dev")


_bootstrap_env()

import pyaudio  # noqa: E402

from calorify.app.user.repository import UserRepository  # noqa: E402
from calorify.core.database import get_db  # noqa: E402
from calorify.voice.speaker_id.enrollment import EnrollmentSession  # noqa: E402
from calorify.voice.speaker_id.verifier import DEFAULT_THRESHOLD  # noqa: E402

LOCAL_SAMPLE_RATE = 24000
PIPELINE_SAMPLE_RATE = 16000
CHANNELS = 1
FORMAT = pyaudio.paInt16
CHUNK_FRAMES = 960  # 40ms @ 24kHz

PROMPTS = [
    # Clips 1-3: relaxed, mic at normal distance
    "My name is ... and I train regularly with Calorify.",
    "Today I am logging my workout and my meals.",
    "Bench press, squats, and deadlifts are some of my main lifts.",
    # Clip 4: louder / closer to mic
    "(louder, closer to mic) Eight reps at one hundred kilos, that was heavy.",
    # Clip 5: like you're panting / mid-set
    "(slightly out of breath) Done with the set, three sets of ten, RPE eight.",
    # Clip 6: quieter / further from mic
    "(quieter, mic at arm's length) Five minutes on the treadmill, easy pace.",
]


def _resample_24k_to_16k(pcm_24k: bytes) -> bytes:
    """Match AudioAdapter's resampling so enrollment embeds the same
    audio characteristics as the runtime pipeline."""
    resampled, _ = audioop.ratecv(
        pcm_24k, 2, CHANNELS, LOCAL_SAMPLE_RATE, PIPELINE_SAMPLE_RATE, None
    )
    return resampled


def _list_input_devices(pa: pyaudio.PyAudio) -> None:
    """Print all available input devices with their index."""
    print("Available input devices:")
    print(f"  default input index = {pa.get_default_input_device_info().get('index')}")
    for i in range(pa.get_device_count()):
        info = pa.get_device_info_by_index(i)
        if int(info.get("maxInputChannels", 0)) > 0:
            print(
                f"  [{i:>2}] {info.get('name')!r}  "
                f"(channels={info.get('maxInputChannels')}, "
                f"defaultSampleRate={info.get('defaultSampleRate')})"
            )


def _record_clip(
    pa: pyaudio.PyAudio,
    prompt: str,
    index: int,
    total: int,
    input_device_index: Optional[int] = None,
) -> bytes:
    print()
    print(f"─── Clip {index}/{total} ───────────────────────────────")
    print(f"Prompt: {prompt}")
    input("Press Enter to START recording… ")
    open_kwargs = dict(
        format=FORMAT,
        channels=CHANNELS,
        rate=LOCAL_SAMPLE_RATE,
        input=True,
        frames_per_buffer=CHUNK_FRAMES,
    )
    if input_device_index is not None:
        open_kwargs["input_device_index"] = input_device_index
    stream = pa.open(**open_kwargs)
    print("Recording… press Enter again to STOP.")

    frames: list[bytes] = []
    start = time.time()

    import threading
    stop_flag = {"stop": False}
    def _wait_for_enter():
        input()
        stop_flag["stop"] = True
    threading.Thread(target=_wait_for_enter, daemon=True).start()

    try:
        while not stop_flag["stop"]:
            data = stream.read(CHUNK_FRAMES, exception_on_overflow=False)
            frames.append(data)
    finally:
        stream.stop_stream()
        stream.close()

    duration = time.time() - start
    pcm_24k = b"".join(frames)
    pcm_16k = _resample_24k_to_16k(pcm_24k)
    size_secs_16k = len(pcm_16k) / (PIPELINE_SAMPLE_RATE * 2)
    print(f"  → captured {duration:.1f}s (16kHz payload: {size_secs_16k:.1f}s)")
    if size_secs_16k < 2.0:
        print("  ⚠️  that was short — aim for 4-6 seconds per clip.")
    return pcm_16k


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user-id", default=None,
                    help="Firebase uid of the user to enroll (must exist in User collection). "
                         "Required for enrollment; not required with --list-devices.")
    ap.add_argument("--clips", type=int, default=6,
                    help="Number of clips to record (default 6 for top-K). Vary "
                         "voice/distance/loudness across clips for best coverage.")
    ap.add_argument("--min-seconds", type=float, default=18.0,
                    help="Minimum total audio across all clips (default 18s)")
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    ap.add_argument("--legacy-centroid", action="store_true",
                    help="Store a single mean-pooled centroid instead of top-K. "
                         "Only use if rolling back the gate. Default off.")
    ap.add_argument("--list-devices", action="store_true",
                    help="List available audio input devices with their indices and exit. "
                         "Use this to find your USB mic, then pass --device-index N.")
    ap.add_argument("--device-index", type=int, default=None,
                    help="Input device index to record from (e.g. your USB mic). "
                         "If omitted, uses the OS default input device. "
                         "Run --list-devices first to find the index.")
    args = ap.parse_args()

    # --list-devices is a one-shot — print and exit before any DB or recording work.
    if args.list_devices:
        pa = pyaudio.PyAudio()
        try:
            _list_input_devices(pa)
        finally:
            pa.terminate()
        return

    # --user-id is required for actual enrollment.
    if not args.user_id:
        ap.error("--user-id is required (omit only when using --list-devices)")

    db = get_db()
    repo = UserRepository(db)
    _, created = repo.get_or_create(user_id=args.user_id)
    if created:
        print(f"ℹ️  Created minimal User document for {args.user_id} "
              f"(no Firebase onboarding needed for dev enrollment).")

    existing_record = repo.get_voice_embedding(args.user_id)
    if existing_record is not None:
        print(f"ℹ️  User {args.user_id} is already enrolled "
              f"(at {existing_record.enrolled_at.isoformat()}, "
              f"threshold={existing_record.threshold:.2f}).")
        if input("Re-enroll and overwrite? [y/N] ").strip().lower() != "y":
            print("Aborted.")
            return

    print()
    print(f"Enrolling user: {args.user_id}")
    print(f"Will record {args.clips} clips, ≥{args.min_seconds:.0f}s total.")
    print("Speak naturally — the words don't matter, only the voice.")

    pa = pyaudio.PyAudio()
    if args.device_index is not None:
        try:
            dev_info = pa.get_device_info_by_index(args.device_index)
            print(
                f"Using input device [{args.device_index}]: {dev_info.get('name')!r} "
                f"(channels={dev_info.get('maxInputChannels')}, "
                f"defaultSampleRate={dev_info.get('defaultSampleRate')})"
            )
        except Exception as e:
            print(f"⚠️  Could not read device index {args.device_index}: {e}")
            print("    Run with --list-devices to see available indices.")
            pa.terminate()
            return
    session = EnrollmentSession(min_total_secs=args.min_seconds)
    try:
        for i in range(args.clips):
            prompt = PROMPTS[i] if i < len(PROMPTS) else "Say anything for a few seconds."
            clip = _record_clip(
                pa, prompt, i + 1, args.clips,
                input_device_index=args.device_index,
            )
            session.add_chunk(clip)
            print(f"  total so far: {session.total_seconds():.1f}s "
                  f"(ready={session.is_ready()})")
    finally:
        pa.terminate()

    if not session.is_ready():
        print(f"\n❌  Only {session.total_seconds():.1f}s captured; "
              f"need ≥{args.min_seconds:.0f}s. Run again and hold Enter longer.")
        sys.exit(2)

    print("\nBuilding embeddings (ECAPA-TDNN — first run downloads ~20MB)…")
    if args.legacy_centroid:
        centroid = session.finalize()
        print(f"  legacy centroid shape: {centroid.shape}, norm: "
              f"{float((centroid**2).sum()**0.5):.4f}")
        repo.set_voice_embedding(
            user_id=args.user_id,
            embedding=centroid,
            threshold=args.threshold,
        )
        print(f"\n✅  Enrolled {args.user_id} (legacy single-centroid, "
              f"threshold={args.threshold:.2f})")
    else:
        embeddings = session.finalize_topk()
        print(f"  top-K: {len(embeddings)} embedding(s) of shape {embeddings[0].shape}")
        # Quick intra-speaker stats — helpful sanity check at enrollment.
        if len(embeddings) >= 2:
            import numpy as _np
            sims = []
            for i in range(len(embeddings)):
                for j in range(i + 1, len(embeddings)):
                    sims.append(float(_np.dot(embeddings[i], embeddings[j])))
            print(f"  intra-speaker cosine: min={min(sims):+.3f} "
                  f"max={max(sims):+.3f} mean={sum(sims)/len(sims):+.3f}  "
                  f"(higher = more consistent voice across clips)")
        repo.set_voice_embeddings(
            user_id=args.user_id,
            embeddings=embeddings,
            threshold=args.threshold,
        )
        print(f"\n✅  Enrolled {args.user_id} (top-K={len(embeddings)}, "
              f"threshold={args.threshold:.2f})")
    print("Now run terminal_app with VOICE_SPEAKER_GATE_ENABLED=true to test the gate.")


if __name__ == "__main__":
    main()
