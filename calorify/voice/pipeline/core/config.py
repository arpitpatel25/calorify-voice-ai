"""
Configuration for the voice pipeline.

Centralised configuration with sensible defaults.
Values can be overridden from ``calorify.core.config.settings``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from calorify.voice.models import CONVERSATION, TURN_DETECTION

# Default keyterm floor — universally useful terms biased on every session.
#
# Vendor caps (verify here, not in PRs):
#   - ElevenLabs Scribe v2 batch: 1000 unique keyterms, ≤50 chars each.
#     Verified 2026-05-22 by direct API probe: returns 400 with
#     {"message": "Number of unique keywords cannot exceed 1000"} at 1001,
#     and {"message": "All keywords must be less than 50 characters."} at 51.
#     Marketing blog cites "100"; that figure is outdated.
#     Docs: https://elevenlabs.io/docs/cookbooks/speech-to-text/keyterm-prompting
#   - Deepgram Nova-3 keyterm: 500 tokens total.
#     Docs: https://developers.deepgram.com/docs/keyterm
#
# Why ElevenLabs is the target provider: its keyterm decoding is context-aware —
# the same keyterm `ElevenLabs` will still transcribe correctly as lowercase
# "eleven labs" when the surrounding speech context calls for that. Deepgram's
# mechanism is a flatter probability boost. See PR #116 review for details.
#
# Anything narrower (specific exercise names, food items, etc.) belongs in
# per-session biasing computed by `compute_keyterms_for_session()` so we don't
# bias toward terms the user isn't actually using. See VOICE_ASSIST_FIXES.md
# issues #76, #77.
#
# Note: cardinals like `one`, `two`, `ten` are technically "common words"
# (Deepgram docs warn against biasing those). They are intentionally biased
# here because workout STT routinely mangles them — "ten reps" → "attend reps",
# "one twenty" → "want 20" — and the context-aware nature of ElevenLabs
# keyterms avoids spurious capitalisations.
DEFAULT_BATCH_KEYTERMS: list[str] = [
    # Units / domain markers
    "reps", "sets", "set",
    "kg", "lbs", "pounds", "grams",
    "minutes", "seconds",
    "starting", "done",
    # Cardinals 1–30
    "one", "two", "three", "four", "five",
    "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen",
    "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
    "twenty-one", "twenty-two", "twenty-three", "twenty-four", "twenty-five",
    "twenty-six", "twenty-seven", "twenty-eight", "twenty-nine", "thirty",
    # Tens up to 200
    "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
    "hundred", "one hundred", "one fifty", "two hundred",
    # Ordinals 1st–10th
    "first", "second", "third", "fourth", "fifth",
    "sixth", "seventh", "eighth", "ninth", "tenth",
    # Rep phrases 1–30 — exhaustive (context-aware keyterms won't over-fire)
    "1 rep", "2 reps", "3 reps", "4 reps", "5 reps",
    "6 reps", "7 reps", "8 reps", "9 reps", "10 reps",
    "11 reps", "12 reps", "13 reps", "14 reps", "15 reps",
    "16 reps", "17 reps", "18 reps", "19 reps", "20 reps",
    "21 reps", "22 reps", "23 reps", "24 reps", "25 reps",
    "26 reps", "27 reps", "28 reps", "29 reps", "30 reps",
]


@dataclass
class STTConfig:
    """STT adapter configuration."""

    provider: str = "elevenlabs"  # "elevenlabs" or "cartesia"
    sample_rate: int = 16000
    encoding: str = "pcm16"
    language: str = "en"
    vad_silence_threshold_secs: float = 1.0
    batch_enabled: bool = True  # False = V1 realtime-only, True = V2 batch+VAD
    batch_silence_threshold_ms: int = 200  # silence duration before firing batch (configurable)
    batch_keyterms: list[str] = field(default_factory=list)  # domain keyterms for batch accuracy
    batch_temperature: float = 0.0  # batch API temperature (0 = deterministic)


@dataclass
class TTSConfig:
    """TTS adapter configuration."""

    voice_id: str = ""
    sample_rate: int = 16000
    output_format: str = "pcm_s16le"
    speed: float = 0.85


@dataclass
class LLMConfig:
    """LLM configuration for conversation responses.

    Source of truth: calorify.voice.models.CONVERSATION.
    """

    provider: str = CONVERSATION.provider
    model: str = CONVERSATION.model
    max_tokens: int = 300
    temperature: float = 0.8
    reasoning_effort: Optional[str] = CONVERSATION.reasoning_effort


@dataclass
class TurnDetectionConfig:
    """Turn detection — always uses Groq; see pipeline.py:112 for rationale."""

    model: str = TURN_DETECTION.model
    timeout_secs: float = 2.0


@dataclass
class SpeakerGateConfig:
    """Speaker-ID gate: reject utterances that don't match the enrolled user.

    Gate is only active when ``enabled`` is True AND ``embeddings`` is
    non-empty. ``embeddings`` is normally loaded from the User document
    at session-build time (see session_factory.build_session) — a list
    of one or more 192-dim float32 L2-normalized vectors. The verifier
    scores ``max(cos(query, e_i))`` across all stored embeddings.

    ``centroid`` is kept as a back-compat shim — when set without
    ``embeddings``, it is promoted to ``[centroid]`` at gate construction.
    """

    enabled: bool = False
    threshold: float = 0.3
    # list[np.ndarray] in practice — typed Any to avoid importing numpy
    # at config import time.
    embeddings: Optional[list] = None
    # Legacy single-centroid field. Prefer ``embeddings``.
    centroid: Optional[object] = None


@dataclass
class SpeculationConfig:
    """Speculation latency optimisation configuration."""

    enabled: bool = True
    silence_trigger_ms: int = 200
    min_transcript_length: int = 3


@dataclass
class PipelineConfig:
    """Main pipeline configuration."""

    stt: STTConfig = field(default_factory=STTConfig)
    tts: TTSConfig = field(default_factory=TTSConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    turn_detection: TurnDetectionConfig = field(default_factory=TurnDetectionConfig)
    speculation: SpeculationConfig = field(default_factory=SpeculationConfig)
    speaker_gate: SpeakerGateConfig = field(default_factory=SpeakerGateConfig)

    # System prompt (assembled per-session by prompt_builder)
    system_prompt: str = ""

    # Tool definitions for LLM function calling (JSON schemas)
    tool_definitions: Optional[list[dict]] = None

    # Session metadata
    conversation_id: Optional[str] = None
    user_id: Optional[str] = None

    debug: bool = False

    @classmethod
    def from_settings(cls) -> PipelineConfig:
        """Create config from application settings."""
        from calorify.core.config import settings

        return cls(
            stt=STTConfig(
                vad_silence_threshold_secs=settings.VOICE_VAD_SILENCE_THRESHOLD,
                batch_enabled=settings.VOICE_BATCH_ENABLED,
                batch_silence_threshold_ms=settings.VOICE_BATCH_SILENCE_THRESHOLD_MS,
                batch_keyterms=list(DEFAULT_BATCH_KEYTERMS),
                batch_temperature=settings.VOICE_BATCH_TEMPERATURE,
            ),
            tts=TTSConfig(
                voice_id=settings.CARTESIA_VOICE_ID,
                speed=settings.VOICE_TTS_SPEED,
            ),
            # LLM provider/model are sourced from calorify.voice.models
            # (via LLMConfig defaults). Don't override from env — models.py
            # is the single source of truth for per-role routing.
            llm=LLMConfig(
                max_tokens=settings.VOICE_LLM_MAX_TOKENS,
                temperature=settings.VOICE_LLM_TEMPERATURE,
            ),
            turn_detection=TurnDetectionConfig(),
            speculation=SpeculationConfig(
                enabled=settings.VOICE_SPECULATION_ENABLED,
                silence_trigger_ms=settings.VOICE_SPECULATION_SILENCE_MS,
            ),
        )
