"""
Session Recorder — captures mic + AI audio into a stereo WAV file.

Left channel  = user (microphone)
Right channel = AI (TTS speech + beep cues)

Both mic and speaker callbacks fire at a steady rate (24kHz, 40ms chunks),
so chunks are simply concatenated in order — no timestamp math needed.

Usage:
    recorder = SessionRecorder()
    recorder.start()
    # ... feed audio via record_mic() and record_ai() ...
    recorder.stop()
    recorder.save("session.wav")
"""

from __future__ import annotations

import array
import logging
import threading
import wave

logger = logging.getLogger(__name__)

SAMPLE_RATE = 24000
SAMPLE_WIDTH = 2  # bytes per sample (PCM16)


class SessionRecorder:
    """Records mic and AI audio into a stereo WAV file."""

    def __init__(self) -> None:
        self._mic_buffer = bytearray()
        self._ai_buffer = bytearray()
        self._lock = threading.Lock()
        self._recording = False

    def start(self) -> None:
        self._recording = True
        logger.info("[RECORDER] Started")

    def stop(self) -> None:
        self._recording = False
        logger.info(
            "[RECORDER] Stopped — mic: %d bytes, ai: %d bytes",
            len(self._mic_buffer),
            len(self._ai_buffer),
        )

    def record_mic(self, pcm16_24k: bytes) -> None:
        """Record a chunk of mic audio (PCM16 24kHz mono)."""
        if not self._recording:
            return
        with self._lock:
            self._mic_buffer.extend(pcm16_24k)

    def record_ai(self, pcm16_24k: bytes) -> None:
        """Record a chunk of AI audio (PCM16 24kHz mono)."""
        if not self._recording:
            return
        with self._lock:
            self._ai_buffer.extend(pcm16_24k)

    def save(self, filepath: str) -> None:
        """Mix mic + AI tracks into a stereo WAV and write to disk."""
        with self._lock:
            mic_data = bytes(self._mic_buffer)
            ai_data = bytes(self._ai_buffer)

        if not mic_data and not ai_data:
            logger.warning("[RECORDER] No audio captured, skipping save")
            return

        # Ensure both are even length (PCM16 = 2 bytes per sample)
        if len(mic_data) % SAMPLE_WIDTH != 0:
            mic_data = mic_data[: len(mic_data) - (len(mic_data) % SAMPLE_WIDTH)]
        if len(ai_data) % SAMPLE_WIDTH != 0:
            ai_data = ai_data[: len(ai_data) - (len(ai_data) % SAMPLE_WIDTH)]

        # Pad shorter track with silence to match length
        max_len = max(len(mic_data), len(ai_data))
        mic_data = mic_data + bytes(max_len - len(mic_data))
        ai_data = ai_data + bytes(max_len - len(ai_data))

        # Interleave into stereo: left=mic, right=ai
        num_samples = max_len // SAMPLE_WIDTH

        mic_arr = array.array("h")
        mic_arr.frombytes(mic_data)

        ai_arr = array.array("h")
        ai_arr.frombytes(ai_data)

        stereo = array.array("h", [0]) * (num_samples * 2)
        stereo[0::2] = mic_arr
        stereo[1::2] = ai_arr

        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(SAMPLE_WIDTH)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(stereo.tobytes())

        duration_s = num_samples / SAMPLE_RATE
        size_mb = (num_samples * 2 * SAMPLE_WIDTH) / (1024 * 1024)
        logger.info(
            "[RECORDER] Saved %.1fs stereo WAV (%.1f MB) → %s",
            duration_s,
            size_mb,
            filepath,
        )
        print(f"\n  Recording saved: {filepath} ({duration_s:.0f}s, {size_mb:.1f} MB)")
