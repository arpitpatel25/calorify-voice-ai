"""
Centralised configuration for CalorifyAI.

All environment variables are read once and exposed as typed attributes on a
singleton ``Settings`` instance.  Application code should never call
``os.getenv`` directly — instead::

    from calorify.core.config import settings

    db_name = settings.DB_NAME
    stage   = settings.STAGE

Settings are loaded lazily on first attribute access so that importing this
module has no side-effects (safe for tests and tooling).
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Optional

from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings sourced from environment variables.

    Pydantic-settings reads each field name (case-insensitive) from the
    environment automatically.  Explicit ``env=`` aliases are used only when
    the env var name differs from the attribute name.
    """

    # ------------------------------------------------------------------
    # General
    # ------------------------------------------------------------------
    STAGE: str = Field(default="dev", description="Deployment stage (dev / staging / prod)")
    LOG_LEVEL: str = Field(default="INFO", description="Root log level")
    DEBUG: bool = Field(default=False, description="Enable debug mode")
    ADMIN_API_KEY: str = Field(
        default="",
        description="Secret key for admin API access (bypasses Firebase auth)",
    )

    # ------------------------------------------------------------------
    # MongoDB Atlas
    # ------------------------------------------------------------------
    MONGODB_ATLAS_USER_PASSWORD: str = Field(
        default="",
        description="Atlas cluster password",
    )
    DB_NAME: str = Field(
        default="",
        description="Logical database name (stage suffix added automatically)",
    )
    MONGODB_CLUSTER_HOST: str = Field(
        default="",
        description="Atlas cluster host",
    )
    MONGODB_CLUSTER_USER: str = Field(
        default="",
        description="Atlas cluster username",
    )

    # ------------------------------------------------------------------
    # Firebase / AWS Secrets Manager
    # ------------------------------------------------------------------
    FIREBASE_SECRET_NAME: str = Field(
        default="firebase-admin-credentials",
        description="Secrets Manager secret ID for Firebase credentials",
    )
    MY_AWS_REGION: str = Field(
        default="ap-south-1",
        description="AWS region for Secrets Manager",
    )

    # ------------------------------------------------------------------
    # SQS Queues (Phase 3 — leave empty until needed)
    # ------------------------------------------------------------------
    EVENT_QUEUE_URL: str = Field(default="", description="SQS FIFO queue URL for event processing")
    NIGHTLY_QUEUE_URL: str = Field(default="", description="SQS FIFO queue URL for nightly jobs")
    PATTERN_QUEUE_URL: str = Field(default="", description="SQS FIFO queue URL for pattern jobs")
    REPORT_QUEUE_URL: str = Field(default="", description="SQS FIFO queue URL for report jobs")
    TEACHER_EVAL_QUEUE_URL: str = Field(
        default="",
        description=(
            "SQS FIFO queue URL for teacher-LLM eval jobs. Voice service "
            "(EC2) enqueues a {trace_id, stage} message after each trace "
            "is persisted; teacherEvalWorker Lambda consumes."
        ),
    )

    # ------------------------------------------------------------------
    # LLM Providers (Phase 2)
    # ------------------------------------------------------------------
    OPENAI_API_KEY: str = Field(default="", description="OpenAI API key")
    OPENAI_MODEL: str = Field(default="gpt-5", description="Default OpenAI model for LLM calls")
    GROQ_API_KEY: str = Field(default="", description="Groq API key")
    CEREBRAS_API_KEY: str = Field(default="", description="Cerebras API key")
    GEMINI_API_KEY: str = Field(default="", description="Google Gemini API key")

    # ------------------------------------------------------------------
    # Voice Pipeline — STT / TTS / Twilio
    # ------------------------------------------------------------------
    ELEVENLABS_API_KEY: str = Field(default="", description="ElevenLabs API key for STT")
    CARTESIA_API_KEY: str = Field(default="", description="Cartesia API key for TTS")
    CARTESIA_VOICE_ID: str = Field(
        default="f9836c6e-a0bd-460e-9d3c-f7299fa60f94",
        description="Default Cartesia voice ID for TTS",
    )
    TWILIO_ACCOUNT_SID: str = Field(default="", description="Twilio account SID")
    TWILIO_AUTH_TOKEN: str = Field(default="", description="Twilio auth token")

    # ------------------------------------------------------------------
    # Voice pipeline — per-role model routing.
    # Defaults below are the canonical, tested values. Override via env
    # only when you know what you're doing.
    # ------------------------------------------------------------------
    VOICE_TURN_DETECTION_PROVIDER: str = Field(default="groq")
    VOICE_TURN_DETECTION_MODEL: str = Field(default="llama-3.3-70b-versatile")

    VOICE_CONVERSATION_PROVIDER: str = Field(default="openai")
    VOICE_CONVERSATION_MODEL: str = Field(default="gpt-5.4-mini-2026-03-17")
    VOICE_CONVERSATION_REASONING_EFFORT: str = Field(default="none")

    VOICE_WORKOUT_CLASSIFIER_PROVIDER: str = Field(default="cerebras")
    VOICE_WORKOUT_CLASSIFIER_MODEL: str = Field(default="gpt-oss-120b")

    VOICE_WORKOUT_RESPONDER_PROVIDER: str = Field(default="openai")
    VOICE_WORKOUT_RESPONDER_MODEL: str = Field(default="gpt-5.4-mini-2026-03-17")
    VOICE_WORKOUT_RESPONDER_REASONING_EFFORT: str = Field(default="low")

    VOICE_WORKOUT_STATE_PROVIDER: str = Field(default="openai")
    VOICE_WORKOUT_STATE_MODEL: str = Field(default="gpt-5.4-mini-2026-03-17")
    VOICE_WORKOUT_STATE_REASONING_EFFORT: str = Field(default="none")

    VOICE_QUESTION_TRACKER_PROVIDER: str = Field(default="openai")
    VOICE_QUESTION_TRACKER_MODEL: str = Field(default="gpt-5.4-mini-2026-03-17")

    # Deployment tuning (not per-role)
    VOICE_LLM_TEMPERATURE: float = Field(default=0.8, description="LLM temperature for voice")
    VOICE_LLM_MAX_TOKENS: int = Field(default=300, description="Max tokens per LLM response")
    VOICE_CHECK_IN_CONTEXT_FRESHNESS_MINUTES: int = Field(
        default=120,
        description=(
            "Max age (minutes) of a READY pre-conversation context before "
            "it is treated as stale at session start. Lower = fresher data "
            "but more inline fallbacks when no login fires; higher = more "
            "cache hits but potentially out-of-date time-of-day framing."
        ),
    )
    VOICE_TTS_SPEED: float = Field(default=0.85, description="TTS speech speed")
    VOICE_VAD_SILENCE_THRESHOLD: float = Field(
        default=1.0,
        description="VAD silence threshold in seconds for STT commit",
    )
    VOICE_SPECULATION_ENABLED: bool = Field(
        default=True,
        description="Enable speculative turn detection + LLM pre-fetch",
    )
    VOICE_SPECULATION_SILENCE_MS: int = Field(
        default=200,
        description="Silence duration in ms to trigger speculation",
    )
    VOICE_BATCH_ENABLED: bool = Field(
        default=True,
        description="True = V2 batch STT, False = V1 realtime-only (rollback switch)",
    )
    VOICE_BATCH_SILENCE_THRESHOLD_MS: int = Field(
        default=200,
        description="Silence duration in ms before firing batch STT",
    )
    VOICE_BATCH_TEMPERATURE: float = Field(
        default=0.0,
        description="Batch STT temperature (0 = deterministic)",
    )
    VOICE_STT_PROVIDER: str = Field(
        default="",
        description=(
            "Server-side override for the STT provider used by the voice "
            "pipeline. Empty (default) = honour whatever the client sends "
            "in the WS config. Set to 'elevenlabs', 'deepgram', or "
            "'cartesia' to force all sessions onto that provider regardless "
            "of client request — useful for an A/B rollout or emergency "
            "vendor swap."
        ),
    )
    VOICE_SPEAKER_GATE_ENABLED: bool = Field(
        default=True,
        description=(
            "Reject utterances whose voice doesn't match the enrolled user. "
            "Safe default: users without a voice_embedding automatically "
            "fail-open (gate skipped for that session) — so enabling this "
            "globally doesn't break anyone who hasn't enrolled yet."
        ),
    )
    VOICE_SPEAKER_THRESHOLD: float = Field(
        default=0.3,
        description=(
            "Speaker-ID cosine threshold applied to every session. "
            "Default 0.3 — permissive but rejects clearly different "
            "speakers (their cosines tend to land below 0.3). Wins over "
            "the per-user value stored on User.voice_embedding_threshold. "
            "Real cosine scores fall in [-1, 1]; production-useful range "
            "is 0.3-0.8. Lower = more permissive, higher = stricter."
        ),
    )

    # ------------------------------------------------------------------
    # Teacher-LLM evaluation (monitoring layer)
    # ------------------------------------------------------------------
    #
    # Side-channel observability over the LLM-heavy voice pipeline stages
    # (classifier, state_updater). Capture happens on EC2; teacher runs on
    # Lambda. Zero impact on the live loop's critical path.
    VOICE_TEACHER_ENABLED: bool = Field(
        default=False,
        description=(
            "Master switch for the teacher-LLM eval layer. When False, "
            "trace capture in classifier/state_updater is skipped entirely "
            "(no Mongo write, no SQS enqueue). Default False so the layer "
            "ships dark and gets enabled per environment via the GitHub "
            "variable VOICE_TEACHER_ENABLED."
        ),
    )
    VOICE_TEACHER_PROVIDER: str = Field(
        default="openai",
        description="LLM provider for the teacher (default openai).",
    )
    VOICE_TEACHER_MODEL: str = Field(
        default="gpt-5.5-reasoning",
        description=(
            "Model ID for the teacher LLM. Must be a strong reasoning model "
            "(stronger than the stages it judges) for the spec-as-judge "
            "pattern to work without confirmation bias."
        ),
    )
    VOICE_TEACHER_REASONING_EFFORT: str = Field(
        default="high",
        description="Reasoning effort hint passed to the teacher LLM call.",
    )

    # ------------------------------------------------------------------
    # Feature flags
    # ------------------------------------------------------------------
    #
    # PATTERNS_ENABLED — master kill switch for the Pattern / ActivePattern
    # subsystem. When ``False`` (default), every pattern-related LLM call
    # is skipped:
    #   • post_conversation_worker: pattern_activation + pattern_update LLM calls
    #   • nightly_worker: pattern_lifecycle LLM evaluation
    #   • recovery_engine: active_patterns_formatted is forced to "(disabled)"
    #     so no pattern text pads the morning assessment prompt
    #   • voice pre_conversation_context: active_patterns fetch returns []
    # The underlying Pattern / ActivePatternInstance collections are NOT
    # touched — existing docs stay in Mongo, the code paths simply short-
    # circuit. Flip this to True (or set PATTERNS_ENABLED=true in env) to
    # re-enable without redeploying new code.
    PATTERNS_ENABLED: bool = Field(
        default=False,
        description=(
            "Master kill switch for pattern detection / activation / lifecycle. "
            "False = skip all pattern LLM calls (saves tokens). Default False."
        ),
    )

    # ------------------------------------------------------------------
    # FCM / Notifications (Phase 6)
    # ------------------------------------------------------------------
    FCM_SECRET_NAME: str = Field(
        default="",
        description="Secrets Manager secret ID for FCM credentials",
    )

    # ------------------------------------------------------------------
    # Derived helpers
    # ------------------------------------------------------------------
    @property
    def database_name(self) -> str:
        """Full database name including stage suffix (e.g. ``calorify_dev``)."""
        return f"{self.DB_NAME}_{self.STAGE}"

    @property
    def mongodb_uri(self) -> str:
        """Fully-formed MongoDB Atlas connection URI."""
        return (
            f"mongodb+srv://{self.MONGODB_CLUSTER_USER}:{self.MONGODB_ATLAS_USER_PASSWORD}"
            f"@{self.MONGODB_CLUSTER_HOST}/{self.database_name}"
            f"?retryWrites=true&w=majority"
        )

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the cached ``Settings`` singleton.

    The first call reads from the environment; subsequent calls return the
    same instance.
    """
    return Settings()


settings: Settings = get_settings()
