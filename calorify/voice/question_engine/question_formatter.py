"""
Question formatter -- Phase 5.

LLM call that converts the merged, deduplicated intent list into
natural conversational questions with appropriate framing, grouping,
opener, and tone guidance.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.voice.question_engine.question_intents import QuestionIntent
from calorify.voice.question_engine.shared_context import format_shared_context_for_prompt

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Response models
# ------------------------------------------------------------------


class FormattedQuestion(BaseModel):
    question_text: str
    priority: int = 1
    intent_ids: list[str] = Field(default_factory=list)
    related_module: Optional[str] = None
    related_pattern_id: Optional[str] = None
    data_gap: bool = False
    follow_up_on: Optional[str] = None
    reason: str = ""


class FormattedQuestionsResponse(BaseModel):
    questions: list[FormattedQuestion] = Field(default_factory=list)
    conversation_opener: str = ""
    tone_guidance: str = ""
    topics_to_avoid: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Main function
# ------------------------------------------------------------------


def format_questions(
    intents: list[QuestionIntent],
    shared_ctx: Any,
) -> FormattedQuestionsResponse:
    """Convert intents into natural conversational questions via LLM."""
    if not intents:
        return FormattedQuestionsResponse()

    try:
        return _llm_format(intents, shared_ctx)
    except Exception:
        logger.warning("LLM question formatting failed, using fallback", exc_info=True)
        return _fallback_format(intents, shared_ctx)


def _llm_format(
    intents: list[QuestionIntent],
    shared_ctx: Any,
) -> FormattedQuestionsResponse:
    """Use LLM to generate natural questions from intents."""
    from calorify.core.llm import get_llm_provider

    shared_text = format_shared_context_for_prompt(shared_ctx)

    # Build intent list for prompt
    intent_lines = []
    for i, intent in enumerate(intents, 1):
        parts = [
            f"{i}. [{intent.priority_tier.name}] Module: {intent.module}",
            f"   Data needed: {intent.data_needed}",
            f"   Reason: {intent.reason}",
            f"   Framing: {intent.framing.value}",
            f"   Intent ID: {intent.intent_id}",
        ]
        if intent.memory_hint:
            parts.append(f"   Memory hint: {intent.memory_hint}")
        if intent.related_pattern_id:
            parts.append(f"   Pattern: {intent.related_pattern_id}")
        intent_lines.append("\n".join(parts))

    intents_text = "\n\n".join(intent_lines)

    preferred_name = shared_ctx.user_profile.preferred_name or "there"
    tone = shared_ctx.user_profile.tone_preference or "casual"

    # Build topics to avoid from dismissed topics
    avoid_topics: list[str] = []
    for d in shared_ctx.call_context.dismissed_topics:
        if d.topic:
            avoid_topics.append(d.topic)

    avoid_text = ""
    if avoid_topics:
        avoid_text = f"\n\nTOPICS TO AVOID (user dismissed these):\n" + "\n".join(f"- {t}" for t in avoid_topics[:10])

    prompt = f"""{shared_text}

=== QUESTION INTENTS (ordered by priority) ===
{intents_text}
{avoid_text}

Convert EVERY intent above into a natural, conversational question. Rules:
1. Convert ALL intents -- completeness is critical, do not skip any
2. Group related intents naturally where it makes sense (e.g., "Did you have your usual breakfast and coffee?")
3. Use the framing hints: "confirmation" = yes/no style, "open_ended" = how/what style, "status_check" = checking in on condition, "follow_up" = revisiting a topic
4. Preserve priority ordering -- most important questions first
5. Use the user's preferred name ({preferred_name}) in the opener
6. Match tone preference: {tone}
7. Questions will be SPOKEN aloud in a voice conversation -- keep them natural and concise
8. Generate a time-of-day-appropriate conversation opener
9. If there are memory hints, weave them in naturally (e.g., "Did you have your usual oats and coffee for breakfast?")
10. Track which intent_ids each question addresses
11. If there are topics to avoid listed above, do NOT generate questions about those topics
12. Populate topics_to_avoid in your response with any sensitive or dismissed topics the AI should not bring up during conversation
13. CRITICAL — only reference events that exist in the shared context above with their actual dates. If the last workout was "2 days ago", say "your workout a couple days ago", NOT "your workout today". Never assume or infer events that are not explicitly listed. Do not fabricate timing — use the exact recency shown in the data.

For each question, include:
- question_text: the natural language question
- priority: 1 (highest) to 4 (lowest), matching the intent tier
- intent_ids: list of intent IDs this question covers
- related_module: primary module
- related_pattern_id: if applicable
- data_gap: true if this is about a missing data point
- follow_up_on: what this follows up on, if applicable
- reason: brief reason for asking"""

    messages = [
        {"role": "system", "content": "You are a conversational question writer for a voice AI health tracker. Convert structured intents into natural, spoken questions."},
        {"role": "user", "content": prompt},
    ]

    llm = get_llm_provider("openai")
    result = llm.complete_structured(
        messages=messages,
        response_model=FormattedQuestionsResponse,
        model="gpt-5.4-mini-2026-03-17",
    )

    # complete_structured returns a Pydantic model, use it directly
    response = result

    # Post-LLM validation: ensure all intent_ids are covered
    response = _validate_intent_coverage(response, intents, shared_ctx)
    return response


def _validate_intent_coverage(
    response: FormattedQuestionsResponse,
    intents: list[QuestionIntent],
    shared_ctx: Any,
) -> FormattedQuestionsResponse:
    """Ensure all intent_ids from the input are covered by at least one question.

    If any intent was missed by the LLM, append a fallback question for it.
    """
    covered_ids: set[str] = set()
    for q in response.questions:
        covered_ids.update(q.intent_ids)

    missing = [i for i in intents if i.intent_id not in covered_ids]
    if not missing:
        return response

    logger.info("LLM missed %d intent(s), adding fallback questions", len(missing))
    for intent in missing:
        response.questions.append(FormattedQuestion(
            question_text=_basic_question_from_intent(intent),
            priority=intent.priority_tier.value,
            intent_ids=[intent.intent_id],
            related_module=intent.module,
            related_pattern_id=intent.related_pattern_id,
            data_gap=intent.source.value == "event_gap",
            follow_up_on=intent.memory_hint if intent.source.value == "memory_followup" else None,
            reason=intent.reason,
        ))

    return response


def _fallback_format(
    intents: list[QuestionIntent],
    shared_ctx: Any,
) -> FormattedQuestionsResponse:
    """Create basic questions from intent data when LLM fails."""
    questions = []
    for intent in intents:
        # Build a basic question from the intent
        question_text = _basic_question_from_intent(intent)
        questions.append(FormattedQuestion(
            question_text=question_text,
            priority=intent.priority_tier.value,
            intent_ids=[intent.intent_id],
            related_module=intent.module,
            related_pattern_id=intent.related_pattern_id,
            data_gap=intent.source.value == "event_gap",
            follow_up_on=intent.memory_hint if intent.source.value == "memory_followup" else None,
            reason=intent.reason,
        ))

    # Basic opener
    name = shared_ctx.user_profile.preferred_name or "there"
    hour = shared_ctx.time_session.hour
    if hour < 12:
        greeting = f"Good morning, {name}!"
    elif hour < 17:
        greeting = f"Hey {name}!"
    else:
        greeting = f"Good evening, {name}!"

    return FormattedQuestionsResponse(
        questions=questions,
        conversation_opener=greeting,
        tone_guidance="Keep it casual and conversational.",
        topics_to_avoid=[],
    )


def _basic_question_from_intent(intent: QuestionIntent) -> str:
    """Generate a basic question text from an intent's data_needed field."""
    data = intent.data_needed.replace("_", " ")
    module = intent.module.replace("_", " ")

    if intent.framing.value == "confirmation" and intent.memory_hint:
        return f"Did you have your usual {intent.memory_hint}?"
    elif intent.framing.value == "status_check":
        return f"How's your {module} doing?"
    elif intent.framing.value == "follow_up":
        hint = intent.memory_hint or data
        return f"How's that {hint} going?"
    else:
        return f"Any {data} to log?"
