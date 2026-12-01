"""
Question engine orchestrator.

Coordinates all five phases of question generation:
  Phase 1 (code): Module gap detection + pattern tracking
  Phase 2 (LLM): Situational module relevance check
  Phase 3 (LLM): Memory follow-up relevance check
  Phase 4 (code): Merge, deduplicate, assign priorities
  Phase 5 (LLM): Natural language question generation
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.voice.question_engine.question_formatter import (
    FormattedQuestion,
    FormattedQuestionsResponse,
)
from calorify.voice.question_engine.question_intents import (
    QuestionIntent,
    apply_priority_modifiers,
    deduplicate_intents,
    merge_intents,
    sort_intents_by_priority,
)
from calorify.voice.question_engine.shared_context import (
    SharedContextBlock,
    build_shared_context,
)

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Result model
# ------------------------------------------------------------------


class QuestionSetResult(BaseModel):
    questions: list[FormattedQuestion] = Field(default_factory=list)
    conversation_opener: str = ""
    tone_guidance: str = ""
    topics_to_avoid: list[str] = Field(default_factory=list)
    intents_generated: int = 0
    raw_intents: list[QuestionIntent] = Field(default_factory=list)
    phases_completed: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Module -> collection name mapping for filtering today's events
# ------------------------------------------------------------------

_MODULE_COLLECTION_MAP = {
    "nutrition": "CalorieEvent",
    "training": "TrainingEvent",
    "sleep": "SleepEvent",
    "caffeine": "CaffeineEvent",
    "supplements": "SupplementsEvent",
    "alcohol": "AlcoholEvent",
    "competition": "CompetitionEvent",
}


# ------------------------------------------------------------------
# Main orchestrator
# ------------------------------------------------------------------


def generate_question_set(
    voice_ai_memory: Any,
    recent_events: dict[str, list[dict[str, Any]]],
    module_memories: dict[Any, Any],
    active_patterns: list[Any],
    call_metadata: Optional[dict[str, Any]] = None,
) -> QuestionSetResult:
    """Run the full 5-phase question generation pipeline.

    Each phase is wrapped in try/except so the pipeline continues on failure.
    """
    meta = call_metadata or {}
    phases_completed: list[str] = []
    all_intents: list[QuestionIntent] = []

    # ---- Build shared context ----
    try:
        shared_ctx = build_shared_context(
            voice_ai_memory=voice_ai_memory,
            recent_events=recent_events,
            active_patterns=active_patterns,
            module_memories=module_memories,
            call_metadata=meta,
        )
        logger.info(
            "[QUESTION-ENGINE] Context: time=%s, call #%d today, "
            "events_today=%d (%s), insights=%d, patterns=%d",
            shared_ctx.time_session.current_time,
            shared_ctx.call_context.call_sequence,
            shared_ctx.events_summary.total_events_today,
            ", ".join(f"{m}:{c}" for m, c in shared_ctx.events_summary.today_event_counts.items()) or "none",
            len(shared_ctx.on_the_fly_insights),
            len(active_patterns),
        )
        if shared_ctx.on_the_fly_insights:
            for insight in shared_ctx.on_the_fly_insights:
                logger.info("[QUESTION-ENGINE]   insight: %s — %s", insight.get("type"), insight.get("detail"))
    except Exception:
        logger.error("Failed to build shared context", exc_info=True)
        shared_ctx = SharedContextBlock()

    # ---- Phase 1a: Module gap detection ----
    try:
        gap_intents = _run_module_gap_checks(
            module_memories, recent_events, shared_ctx
        )
        all_intents.extend(gap_intents)
        phases_completed.append("phase_1a_module_gaps")
        if gap_intents:
            logger.info("[QUESTION-ENGINE] Phase 1a: %d module gap intents", len(gap_intents))
            for gi in gap_intents:
                logger.info("[QUESTION-ENGINE]   gap: %s.%s (tier %d, %s) — %s",
                            gi.module, gi.data_needed, gi.priority_tier, gi.framing, gi.reason)
        else:
            logger.info("[QUESTION-ENGINE] Phase 1a: no module gaps detected")
    except Exception:
        logger.error("Phase 1a (module gaps) failed", exc_info=True)

    # ---- Phase 1b: Pattern tracking ----
    try:
        from calorify.voice.question_engine.pattern_tracking import (
            check_pattern_data_points,
        )

        pattern_intents = check_pattern_data_points(
            active_patterns, recent_events, shared_ctx
        )
        all_intents.extend(pattern_intents)
        phases_completed.append("phase_1b_pattern_tracking")
        logger.info("[QUESTION-ENGINE] Phase 1b: %d pattern intents from %d active patterns",
                    len(pattern_intents), len(active_patterns))
    except Exception:
        logger.error("Phase 1b (pattern tracking) failed", exc_info=True)

    # ---- Phase 2 + Phase 3 (run in parallel) ----
    # Phase 2 (situational module check) and Phase 3 (memory follow-ups)
    # are independent LLM calls — both read shared_ctx, neither depends
    # on the other's output. Running them concurrently roughly halves the
    # question-engine compute time on cold starts, which directly trims
    # the 15s ``MAX_POLL_SECONDS`` ceiling in CheckInContextService.
    #
    # Each phase keeps its own try/except — a failure in one doesn't
    # block the other from contributing intents.
    from concurrent.futures import ThreadPoolExecutor

    def _run_phase_2() -> list[QuestionIntent]:
        from calorify.voice.question_engine.situational_module_check import (
            check_situational_modules,
        )
        return check_situational_modules(module_memories, recent_events, shared_ctx)

    def _run_phase_3() -> list[QuestionIntent]:
        from calorify.voice.question_engine.memory_followups import (
            check_memory_followups,
        )
        return check_memory_followups(voice_ai_memory, shared_ctx)

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="qe-phase") as pool:
        fut_situational = pool.submit(_run_phase_2)
        fut_memory = pool.submit(_run_phase_3)

        # ---- Phase 2 result ----
        try:
            situational_intents = fut_situational.result()
            all_intents.extend(situational_intents)
            phases_completed.append("phase_2_situational")
            if situational_intents:
                logger.info("[QUESTION-ENGINE] Phase 2: %d situational intents", len(situational_intents))
                for si in situational_intents:
                    logger.info("[QUESTION-ENGINE]   situational: %s.%s (tier %d) — %s",
                                si.module, si.data_needed, si.priority_tier, si.reason)
            else:
                logger.info("[QUESTION-ENGINE] Phase 2: no situational intents")
        except Exception:
            logger.error("Phase 2 (situational) failed", exc_info=True)

        # ---- Phase 3 result ----
        try:
            memory_intents = fut_memory.result()
            all_intents.extend(memory_intents)
            phases_completed.append("phase_3_memory_followups")
            if memory_intents:
                logger.info("[QUESTION-ENGINE] Phase 3: %d memory follow-up intents", len(memory_intents))
                for mi in memory_intents:
                    logger.info("[QUESTION-ENGINE]   followup: %s.%s (tier %d) — %s",
                                mi.module, mi.data_needed, mi.priority_tier, mi.reason)
            else:
                logger.info("[QUESTION-ENGINE] Phase 3: no memory follow-ups")
        except Exception:
            logger.error("Phase 3 (memory followups) failed", exc_info=True)

    # ---- Phase 4: Deduplicate, merge, prioritize ----
    pre_dedup_count = len(all_intents)
    pre_dedup_keys = {i.intent_id for i in all_intents}
    try:
        after_dedup = deduplicate_intents(all_intents)
        after_merge = merge_intents(after_dedup)
        all_intents = apply_priority_modifiers(after_merge, shared_ctx)
        all_intents = sort_intents_by_priority(all_intents)
        phases_completed.append("phase_4_merge_prioritize")
        dropped_by_dedup = pre_dedup_count - len(after_dedup)
        dropped_by_merge = len(after_dedup) - len(after_merge)
        kept_ids = {i.intent_id for i in all_intents}
        dropped_ids = pre_dedup_keys - kept_ids
        logger.info(
            "[QUESTION-ENGINE] Phase 4: %d → %d (dedup_dropped=%d, "
            "merge_dropped=%d, total_dropped_ids=%d)",
            pre_dedup_count,
            len(all_intents),
            dropped_by_dedup,
            dropped_by_merge,
            len(dropped_ids),
        )
        if dropped_ids:
            logger.info(
                "[QUESTION-ENGINE]   dropped intent_ids: %s",
                ",".join(sorted(list(dropped_ids))[:20]),
            )
        for idx, intent in enumerate(all_intents):
            logger.info("[QUESTION-ENGINE]   #%d: [tier %d] %s.%s (%s, %s) — %s",
                        idx + 1, intent.priority_tier, intent.module, intent.data_needed,
                        intent.source, intent.framing, intent.reason[:80])
    except Exception:
        logger.error("Phase 4 (merge/prioritize) failed", exc_info=True)

    # ---- Phase 5: Format questions (LLM) ----
    formatted = FormattedQuestionsResponse()
    try:
        from calorify.voice.question_engine.question_formatter import format_questions

        formatted = format_questions(all_intents, shared_ctx)
        phases_completed.append("phase_5_format")
        logger.info("[QUESTION-ENGINE] Phase 5: %d formatted questions, opener=%s",
                    len(formatted.questions), repr(formatted.conversation_opener[:60]) if formatted.conversation_opener else "none")
        for idx, q in enumerate(formatted.questions):
            logger.info("[QUESTION-ENGINE]   Q%d (p%d): %s [intents: %s]",
                        idx + 1, q.priority, q.question_text,
                        ", ".join(q.intent_ids) if q.intent_ids else "none")
    except Exception:
        logger.error("Phase 5 (formatting) failed", exc_info=True)

    logger.info("[QUESTION-ENGINE] Done: %d questions, phases=%s",
                len(formatted.questions), ", ".join(phases_completed))

    return QuestionSetResult(
        questions=formatted.questions,
        conversation_opener=formatted.conversation_opener,
        tone_guidance=formatted.tone_guidance,
        topics_to_avoid=formatted.topics_to_avoid,
        intents_generated=len(all_intents),
        raw_intents=all_intents,
        phases_completed=phases_completed,
    )


# ------------------------------------------------------------------
# Phase 1a: Module gap checks
# ------------------------------------------------------------------


def _run_module_gap_checks(
    module_memories: dict[Any, Any],
    recent_events: dict[str, list[dict[str, Any]]],
    shared_ctx: SharedContextBlock,
) -> list[QuestionIntent]:
    """Run all 7 module gap checkers."""
    from calorify.voice.question_engine.module_questions.alcohol import (
        check_alcohol_gaps,
    )
    from calorify.voice.question_engine.module_questions.caffeine import (
        check_caffeine_gaps,
    )
    from calorify.voice.question_engine.module_questions.competition import (
        check_competition_gaps,
    )
    from calorify.voice.question_engine.module_questions.nutrition import (
        check_nutrition_gaps,
    )
    from calorify.voice.question_engine.module_questions.sleep import check_sleep_gaps
    from calorify.voice.question_engine.module_questions.supplements import (
        check_supplements_gaps,
    )
    from calorify.voice.question_engine.module_questions.training import (
        check_training_gaps,
    )

    intents: list[QuestionIntent] = []
    today = shared_ctx.time_session.date

    # Module checkers: (function, module_name, collection_name)
    checkers = [
        (check_nutrition_gaps, "nutrition", "CalorieEvent", True),
        (check_training_gaps, "training", "TrainingEvent", True),
        (check_sleep_gaps, "sleep", "SleepEvent", True),
        (check_caffeine_gaps, "caffeine", "CaffeineEvent", True),
        (check_supplements_gaps, "supplements", "SupplementsEvent", True),
        (check_alcohol_gaps, "alcohol", "AlcoholEvent", True),
        (check_competition_gaps, "competition", "CompetitionEvent", False),  # uses last 3 days
    ]

    denied = set(shared_ctx.call_context.denied_modules_today)

    for check_fn, module_name, collection_name, today_only in checkers:
        if module_name in denied:
            continue
        try:
            memory = _find_memory(module_name, module_memories)
            if today_only:
                events = _filter_todays_events(
                    recent_events.get(collection_name, []), today
                )
            else:
                # Pass all recent events (last 3 days) for this module
                events = recent_events.get(collection_name, [])
            result = check_fn(memory, events, shared_ctx)
            intents.extend(result)
        except Exception:
            logger.warning("Module gap check failed for %s", module_name, exc_info=True)

    return intents


def _find_memory(module_name: str, memories: dict[Any, Any]) -> Any:
    """Find a module memory by module name string."""
    for key, mem in memories.items():
        key_str = key.value if hasattr(key, "value") else str(key)
        if key_str == module_name:
            return mem
    return None


def _filter_todays_events(
    events: list[dict[str, Any]],
    today_str: str,
) -> list[dict[str, Any]]:
    """Filter events to today only."""
    result = []
    for evt in events:
        evt_date = evt.get("event_date")
        if evt_date:
            if hasattr(evt_date, "strftime"):
                if evt_date.strftime("%Y-%m-%d") == today_str:
                    result.append(evt)
            elif str(evt_date)[:10] == today_str:
                result.append(evt)
    return result
