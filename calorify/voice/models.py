"""Single source of truth for voice-pipeline model identities.

Each LLM role in the voice stack maps to a ModelSpec, built from settings.
Defaults live in calorify.core.config.Settings (the canonical values we've
tested). Override via env vars when deploying to a different mix.

Example env overrides:
    VOICE_CONVERSATION_PROVIDER=groq VOICE_CONVERSATION_MODEL=llama-3.3-70b-versatile

Provider and model are bound together because they're not independent —
`llama-3.3-70b-versatile` doesn't exist on OpenAI, `gpt-4.1` doesn't exist
on Groq.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from calorify.core.config import settings


@dataclass(frozen=True)
class ModelSpec:
    provider: str  # "groq", "openai", or "cerebras"
    model: str
    # Reasoning effort for reasoning models (gpt-oss, gpt-5). Values:
    # "minimal", "low", "medium", "high". None = provider default.
    reasoning_effort: Optional[str] = None
    # Request strict JSON schema compliance on structured output calls.
    # Requires provider support (Cerebras + OpenAI honor it; Groq partial).
    strict: bool = False


def _maybe(value: str) -> Optional[str]:
    """Pydantic settings return "" for unset; normalize to None."""
    return value or None


# ---------------------------------------------------------------------------
# Pipeline roles (standard / onboarding conversation)
# ---------------------------------------------------------------------------

TURN_DETECTION = ModelSpec(
    provider=settings.VOICE_TURN_DETECTION_PROVIDER,
    model=settings.VOICE_TURN_DETECTION_MODEL,
)

# Main conversation reply + tool calling. OpenAI constrained decoding gives
# reliable tool-call argument schemas. reasoning_effort=minimal keeps TTFT
# fast on GPT-5 family (default "medium" burns tokens on internal thinking).
CONVERSATION = ModelSpec(
    provider=settings.VOICE_CONVERSATION_PROVIDER,
    model=settings.VOICE_CONVERSATION_MODEL,
    reasoning_effort=_maybe(settings.VOICE_CONVERSATION_REASONING_EFFORT),
)

# QuestionTracker — async background coverage check. Lightweight task
# (just decides which pending questions have been answered), so a small
# fast model is right-sized. Defaults to OpenAI gpt-4o-mini per
# settings.VOICE_QUESTION_TRACKER_*.
QUESTION_TRACKER = ModelSpec(
    provider=settings.VOICE_QUESTION_TRACKER_PROVIDER,
    model=settings.VOICE_QUESTION_TRACKER_MODEL,
)

# ---------------------------------------------------------------------------
# Workout roles (three calls per ambient turn)
# ---------------------------------------------------------------------------

# Classifier: simple 3-way enum decision. Cerebras strict mode guarantees
# schema compliance; was Groq gpt-oss-20b which silently ignored json_schema.
WORKOUT_CLASSIFIER = ModelSpec(
    provider=settings.VOICE_WORKOUT_CLASSIFIER_PROVIDER,
    model=settings.VOICE_WORKOUT_CLASSIFIER_MODEL,
    strict=True,
)

# Responder: same reasoning model as before (gpt-oss-120b) but on a provider
# that honors json_schema. reasoning_effort=low keeps TTFT fast for voice.
WORKOUT_RESPONDER = ModelSpec(
    provider=settings.VOICE_WORKOUT_RESPONDER_PROVIDER,
    model=settings.VOICE_WORKOUT_RESPONDER_MODEL,
    reasoning_effort=_maybe(settings.VOICE_WORKOUT_RESPONDER_REASONING_EFFORT),
    strict=True,
)

# State updater: text-diff transformation, fire-and-forget. Switched from
# gpt-5.4 non-mini to gpt-5.4-mini with reasoning_effort=none after the
# 2026-05-22 test call showed 2.4–5.7s per call on the non-mini path —
# the slowest stage in every silent_log turn. The state-updater prompt
# (rewritten in PR #118 per the engineering guide) is structured enough
# that the mini model handles it correctly.
WORKOUT_STATE = ModelSpec(
    provider=settings.VOICE_WORKOUT_STATE_PROVIDER,
    model=settings.VOICE_WORKOUT_STATE_MODEL,
    reasoning_effort=_maybe(settings.VOICE_WORKOUT_STATE_REASONING_EFFORT),
)
