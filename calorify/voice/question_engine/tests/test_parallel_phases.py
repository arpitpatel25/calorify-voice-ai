"""Tests for Phase 2 + Phase 3 parallel execution in the question engine.

Tier 5a from the audit: these phases are independent LLM calls; running
them concurrently roughly halves the cold-start compute time. The tests
verify:

* Both phases' intents land in the final intent set.
* They actually overlap in time (not just executed sequentially).
* A failure in one does NOT block the other from contributing.
"""

from __future__ import annotations

import time
from unittest.mock import patch

import pytest

import calorify.app._module_imports  # noqa: F401 — load registry

from calorify.voice.question_engine.engine import generate_question_set
from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)


def _intent(module: str, data_needed: str, source: IntentSource) -> QuestionIntent:
    return QuestionIntent(
        source=source,
        module=module,
        data_needed=data_needed,
        reason=f"{module}.{data_needed} test",
        priority_tier=PriorityTier.MEDIUM,
        framing=IntentFraming.OPEN_ENDED,
    )


@patch("calorify.voice.question_engine.question_formatter.format_questions")
@patch("calorify.voice.question_engine.memory_followups.check_memory_followups")
@patch(
    "calorify.voice.question_engine.situational_module_check.check_situational_modules"
)
def test_phase_2_and_phase_3_results_both_appear(
    mock_situational, mock_memory_followups, mock_format
):
    """Both phases' intents must show up in the final ``raw_intents``."""
    mock_situational.return_value = [_intent("energy", "feel_now", IntentSource.SITUATIONAL)]
    mock_memory_followups.return_value = [_intent("training", "soreness", IntentSource.MEMORY_FOLLOWUP)]
    # Phase 5 (format_questions) is itself an LLM call; stub it.
    from calorify.voice.question_engine.question_formatter import (
        FormattedQuestionsResponse,
    )
    mock_format.return_value = FormattedQuestionsResponse(
        questions=[], conversation_opener="", tone_guidance="", topics_to_avoid=[],
    )

    result = generate_question_set(
        voice_ai_memory=object(),
        recent_events={},
        module_memories={},
        active_patterns=[],
        call_metadata={},
    )

    sources = {i.source for i in result.raw_intents}
    assert IntentSource.SITUATIONAL in sources
    assert IntentSource.MEMORY_FOLLOWUP in sources


@patch("calorify.voice.question_engine.question_formatter.format_questions")
@patch("calorify.voice.question_engine.memory_followups.check_memory_followups")
@patch(
    "calorify.voice.question_engine.situational_module_check.check_situational_modules"
)
def test_phases_actually_run_in_parallel(
    mock_situational, mock_memory_followups, mock_format
):
    """Each phase sleeps for SLEEP_S; total elapsed must be less than
    2*SLEEP_S (with margin) if they overlap, vs ~2*SLEEP_S if sequential.
    """
    SLEEP_S = 0.5

    def slow_situational(*_a, **_kw):
        time.sleep(SLEEP_S)
        return [_intent("energy", "feel_now", IntentSource.SITUATIONAL)]

    def slow_memory(*_a, **_kw):
        time.sleep(SLEEP_S)
        return [_intent("training", "soreness", IntentSource.MEMORY_FOLLOWUP)]

    mock_situational.side_effect = slow_situational
    mock_memory_followups.side_effect = slow_memory
    from calorify.voice.question_engine.question_formatter import (
        FormattedQuestionsResponse,
    )
    mock_format.return_value = FormattedQuestionsResponse(
        questions=[], conversation_opener="", tone_guidance="", topics_to_avoid=[],
    )

    start = time.monotonic()
    generate_question_set(
        voice_ai_memory=object(),
        recent_events={},
        module_memories={},
        active_patterns=[],
        call_metadata={},
    )
    elapsed = time.monotonic() - start

    # Parallel: ~SLEEP_S total. Sequential: ~2*SLEEP_S. Allow generous margin
    # for thread spin-up + the synchronous Phase 1a/1b/4/5 work surrounding.
    assert elapsed < (2 * SLEEP_S) - 0.1, (
        f"Phases ran sequentially: elapsed={elapsed:.2f}s vs SLEEP_S={SLEEP_S}s "
        f"(expected < {2 * SLEEP_S - 0.1:.2f}s if parallel)"
    )


@patch("calorify.voice.question_engine.question_formatter.format_questions")
@patch("calorify.voice.question_engine.memory_followups.check_memory_followups")
@patch(
    "calorify.voice.question_engine.situational_module_check.check_situational_modules"
)
def test_one_phase_failing_does_not_block_the_other(
    mock_situational, mock_memory_followups, mock_format
):
    """If Phase 2 raises, Phase 3's intents still land (and vice versa)."""
    mock_situational.side_effect = RuntimeError("phase 2 boom")
    mock_memory_followups.return_value = [_intent("training", "x", IntentSource.MEMORY_FOLLOWUP)]
    from calorify.voice.question_engine.question_formatter import (
        FormattedQuestionsResponse,
    )
    mock_format.return_value = FormattedQuestionsResponse(
        questions=[], conversation_opener="", tone_guidance="", topics_to_avoid=[],
    )

    result = generate_question_set(
        voice_ai_memory=object(),
        recent_events={},
        module_memories={},
        active_patterns=[],
        call_metadata={},
    )

    sources = {i.source for i in result.raw_intents}
    assert IntentSource.MEMORY_FOLLOWUP in sources
    assert "phase_3_memory_followups" in result.phases_completed
    assert "phase_2_situational" not in result.phases_completed
