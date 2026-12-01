"""
Memory follow-up relevance check -- Phase 3.

LLM call that decides which active recent mentions and memory notes
are worth following up on in today's conversation.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)
from calorify.voice.question_engine.shared_context import format_shared_context_for_prompt

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# LLM response models
# ------------------------------------------------------------------


class MemoryFollowupDecision(BaseModel):
    mention: str = ""
    should_follow_up: bool = False
    reason: str = ""
    suggested_angle: str = ""
    priority_tier: int = 3
    related_module: Optional[str] = None


class MemoryFollowupResponse(BaseModel):
    decisions: list[MemoryFollowupDecision] = Field(default_factory=list)


# ------------------------------------------------------------------
# Main function
# ------------------------------------------------------------------


def check_memory_followups(
    voice_ai_memory: Any,
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check memory for items worth following up on."""
    if not voice_ai_memory:
        return []

    # Extract active recent mentions
    active_mentions = [
        m for m in (voice_ai_memory.recent_mentions or [])
        if _is_active(m)
    ]

    if not active_mentions:
        return []

    try:
        return _llm_followup_check(active_mentions, shared_ctx)
    except Exception:
        logger.warning("LLM memory followup check failed", exc_info=True)
        return []


def _llm_followup_check(
    mentions: list[Any],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Call LLM to assess which mentions deserve follow-up."""
    from calorify.core.llm import get_llm_provider

    now = datetime.now(timezone.utc)

    # Build per-mention data
    mention_parts = []
    for m in mentions:
        first = m.first_mentioned
        if first and first.tzinfo is None:
            first = first.replace(tzinfo=timezone.utc)
        days_ago = (now - first).days if first else 0
        last = m.last_mentioned
        if last and last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        last_mentioned_ago = (now - last).days if last else days_ago
        category = m.category.value if m.category and hasattr(m.category, "value") else str(m.category) if m.category else "other"
        related = m.related_module or "none"

        status_val = m.status.value if hasattr(m.status, "value") else str(m.status)
        mention_parts.append(
            f"- \"{m.mention}\" | category: {category} | related_module: {related} "
            f"| status: {status_val} | first_mentioned: {days_ago}d ago "
            f"| last_mentioned: {last_mentioned_ago}d ago "
            f"| mention_count: {m.mention_count} | actionable: {m.actionable}"
        )

    shared_text = format_shared_context_for_prompt(shared_ctx)
    mentions_text = "\n".join(mention_parts)

    prompt = f"""{shared_text}

=== ACTIVE RECENT MENTIONS ===
{mentions_text}

For each mention, decide whether it's worth following up on in today's conversation.

RULES:
- Fresh mentions (1-3 days old, never followed up): likely worth asking about
- Mentions followed up 3+ times: probably stop, UNLESS it's illness/injury/travel (these are ongoing)
- Goal-related mentions: follow up weekly at most
- Lifestyle/dietary changes: follow up once after 3-5 days to check how it's going
- Don't follow up on things that were just mentioned yesterday unless they're time-sensitive
- Illness/injury mentions: ALWAYS follow up until resolved
- Vague or casual mentions: usually one follow-up at most, use your judgment
- Check mention status: only follow up on "active" mentions

Return your assessment for each mention."""

    messages = [
        {"role": "system", "content": "You are a memory follow-up engine for a health tracker. Decide which user mentions deserve follow-up in today's conversation."},
        {"role": "user", "content": prompt},
    ]

    llm = get_llm_provider("openai")
    result = llm.complete_structured(
        messages=messages,
        response_model=MemoryFollowupResponse,
        model="gpt-5.4-mini-2026-03-17",
    )

    intents: list[QuestionIntent] = []
    for decision in result.decisions:
        if isinstance(decision, dict):
            d = MemoryFollowupDecision(**decision)
        else:
            d = decision

        if not d.should_follow_up:
            continue

        tier = PriorityTier(min(max(d.priority_tier, 1), 4))

        intents.append(QuestionIntent(
            source=IntentSource.MEMORY_FOLLOWUP,
            module=d.related_module or "general",
            data_needed=f"followup_{d.mention[:30]}",
            reason=d.reason,
            priority_tier=tier,
            framing=IntentFraming.FOLLOW_UP,
            memory_hint=d.suggested_angle or d.mention,
            context={"original_mention": d.mention},
        ))

    return intents


def _is_active(mention: Any) -> bool:
    """Check if a mention is currently active."""
    status = mention.status
    status_val = status.value if hasattr(status, "value") else str(status)
    return status_val == "active"
