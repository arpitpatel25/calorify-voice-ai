"""
Question Tracker Component — monitors conversation and updates question coverage.

After each AI response, runs a background LLM call to determine which
pending questions have been covered by the conversation so far.

The LLM receives:
- The recent transcript (last N turns)
- The full question set (pending + covered)
- Current pending/covered status

It returns structured output identifying which questions are now covered
and how they were covered.  The component updates QuestionTrackingState
accordingly, so the next system prompt rebuild reflects the latest state.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import EventType, LLMCompleteEvent
from calorify.voice.prompt_builder import QuestionTrackingState

logger = logging.getLogger(__name__)

# Only run tracking if there are pending questions and enough transcript
MIN_TRANSCRIPT_TURNS_FOR_CHECK = 2

# Max recent transcript turns to include in the LLM prompt
MAX_TRANSCRIPT_TURNS = 10


# ------------------------------------------------------------------
# Structured output model for the LLM response
# ------------------------------------------------------------------


class CoveredQuestion(BaseModel):
    """A question that has been covered in the conversation."""

    intent_id: str
    covered_how: str = ""  # Brief description of how it was covered


class QuestionTrackingResponse(BaseModel):
    """Structured response from the question tracking LLM call."""

    newly_covered: list[CoveredQuestion] = Field(default_factory=list)


# ------------------------------------------------------------------
# Component
# ------------------------------------------------------------------


class QuestionTrackerComponent:
    """Monitors conversation transcript and tracks question coverage.

    Subscribes to LLM_COMPLETE events and runs a background LLM call
    to check which pending questions have been addressed.
    """

    def __init__(
        self,
        event_bus: EventBus,
        question_tracking: QuestionTrackingState,
        transcript_fn: Any = None,
        model: Optional[str] = None,
        on_coverage_change: Any = None,
    ) -> None:
        """
        Args:
            event_bus: The pipeline event bus.
            question_tracking: Mutable reference to the session's tracking state.
                               Updated in-place when questions are covered.
            transcript_fn: Callable that returns the current transcript
                           (list of dicts with "speaker" and "text").
            model: LLM model override. If None, uses
                   calorify.voice.models.QUESTION_TRACKER (the canonical
                   source of truth, configurable via
                   VOICE_QUESTION_TRACKER_MODEL env var).
            on_coverage_change: Optional callback fired after questions move
                                from pending to covered. Used to trigger a
                                system prompt rebuild so the LLM sees the
                                updated Layer 6 on the next turn.
        """
        from calorify.voice.models import QUESTION_TRACKER

        self.bus = event_bus
        self.tracking = question_tracking
        self._get_transcript = transcript_fn
        self._model = model or QUESTION_TRACKER.model
        self._check_count = 0
        self._on_coverage_change = on_coverage_change
        # Optional callback fired exactly once when `tracking.pending`
        # transitions from non-empty to empty (i.e. all initial questions
        # have been covered). Used by ws_server to kick off the assist-mode
        # workout routine after pre-questions complete. See
        # docs/VOICE_ASSIST_FIXES.md issue #75.
        self.on_all_covered: Optional[Any] = None
        self._all_covered_fired: bool = False

    async def start(self) -> None:
        self.bus.subscribe(EventType.LLM_COMPLETE, self._on_llm_complete)
        logger.debug("[QUESTION-TRACKER] Started with %d pending questions",
                     len(self.tracking.pending))

    async def stop(self) -> None:
        self.bus.unsubscribe(EventType.LLM_COMPLETE, self._on_llm_complete)

    async def _on_llm_complete(self, event: LLMCompleteEvent) -> None:
        """Called after each AI response. Fires coverage check in background.

        The check runs as an asyncio task so it doesn't block TTS from
        starting immediately. The coverage result only matters for the
        NEXT turn's prompt, not the current one.
        """
        if not self.tracking.pending:
            return

        transcript = self._get_transcript() if self._get_transcript else []
        if len(transcript) < MIN_TRANSCRIPT_TURNS_FOR_CHECK:
            return

        # Run in background — don't block TTS generation
        import asyncio
        asyncio.create_task(self._check_coverage_async(transcript))

    async def _check_coverage_async(self, transcript: list) -> None:
        """Background task for coverage check."""
        try:
            # Run the synchronous LLM call in a thread to avoid
            # blocking the event loop.
            import asyncio
            newly_covered = await asyncio.get_event_loop().run_in_executor(
                None, self._check_coverage, transcript,
            )
            if newly_covered:
                self._apply_coverage(newly_covered)
                logger.info(
                    "[QUESTION-TRACKER] %d question(s) newly covered, %d remaining",
                    len(newly_covered),
                    len(self.tracking.pending),
                )
                if self._on_coverage_change:
                    try:
                        self._on_coverage_change()
                    except Exception:
                        logger.warning(
                            "[QUESTION-TRACKER] on_coverage_change callback failed",
                            exc_info=True,
                        )
                # Fire on_all_covered exactly once when pending hits zero.
                if (
                    not self.tracking.pending
                    and not self._all_covered_fired
                    and self.on_all_covered is not None
                ):
                    self._all_covered_fired = True
                    try:
                        result = self.on_all_covered()
                        # Allow callbacks to be coroutines.
                        if asyncio.iscoroutine(result):
                            asyncio.create_task(result)
                        logger.info("[QUESTION-TRACKER] All questions covered — fired on_all_covered")
                    except Exception:
                        logger.warning(
                            "[QUESTION-TRACKER] on_all_covered callback failed",
                            exc_info=True,
                        )
        except Exception:
            logger.warning("[QUESTION-TRACKER] Coverage check failed", exc_info=True)

    def _check_coverage(
        self, transcript: list[dict[str, Any]]
    ) -> list[CoveredQuestion]:
        """Run the LLM call to check question coverage.

        This is a synchronous call (not streaming) using the core LLM provider.
        It's lightweight and fast since it uses a small model with structured output.
        """
        from calorify.core.llm import get_llm_provider

        self._check_count += 1

        # Build the prompt
        recent_turns = transcript[-MAX_TRANSCRIPT_TURNS:]
        transcript_text = "\n".join(
            f"{t['speaker'].upper()}: {t['text']}" for t in recent_turns
        )

        pending_text = "\n".join(
            f"- [{q.get('intent_id', '?')}] {q.get('question_text', '')}"
            for q in self.tracking.pending
        )

        covered_text = "\n".join(
            f"- [{q.get('intent_id', '?')}] {q.get('question_text', '')} — {q.get('covered_how', '')}"
            for q in self.tracking.covered
        ) if self.tracking.covered else "(none yet)"

        prompt = f"""Analyze this voice conversation transcript and determine which PENDING questions have been covered.

A question is "covered" ONLY if:
- The AI explicitly asked about that specific topic AND the user gave a direct answer containing the specific data the question seeks
- The user volunteered the exact information the question asks for without being prompted (e.g., question asks about sleep and user says "I slept 7 hours")
- The user explicitly declined to answer that specific topic (e.g., "I don't want to talk about that")

A question is NOT covered if:
- The user answered a DIFFERENT question and you think the topics are related — each question must be answered on its own terms
- The topic was only mentioned in passing without the specific data point being provided
- The conversation moved on and the question was never asked — unanswered is not covered
- The user's answer was about a different module entirely (e.g., answering about training does NOT cover hunger, weight, or energy questions)
- You think the question is low priority or the conversation is wrapping up — priority does not affect coverage

Be STRICT. When in doubt, keep the question as PENDING. It is far better to re-ask a question than to mark it covered when the user never actually provided the information.

=== RECENT TRANSCRIPT ===
{transcript_text}

=== PENDING QUESTIONS ===
{pending_text}

=== ALREADY COVERED ===
{covered_text}

Return ONLY questions that are NOW covered based on the transcript above.
For each, provide the intent_id and a brief description of how it was covered.
If no new questions were covered, return an empty list."""

        messages = [
            {
                "role": "system",
                "content": (
                    "You are a question coverage analyzer for a voice AI health tracker. "
                    "Your job is to determine which planned questions have been addressed "
                    "in the conversation. Be accurate — only mark questions as covered "
                    "if there is clear evidence in the transcript."
                ),
            },
            {"role": "user", "content": prompt},
        ]

        llm = get_llm_provider("openai")
        result = llm.complete_structured(
            messages=messages,
            response_model=QuestionTrackingResponse,
            model=self._model,
        )

        newly_covered = []
        for item in result.newly_covered:
            if isinstance(item, CoveredQuestion):
                newly_covered.append(item)
            elif isinstance(item, dict):
                newly_covered.append(CoveredQuestion(**item))

        return newly_covered

    def _apply_coverage(self, newly_covered: list[CoveredQuestion]) -> None:
        """Move newly covered questions from pending to covered."""
        covered_ids = {c.intent_id for c in newly_covered}
        covered_how_map = {c.intent_id: c.covered_how for c in newly_covered}

        still_pending = []
        for q in self.tracking.pending:
            intent_id = q.get("intent_id", "")
            if intent_id in covered_ids:
                # Move to covered with how it was covered
                covered_entry = dict(q)
                covered_entry["covered_how"] = covered_how_map.get(intent_id, "")
                self.tracking.covered.append(covered_entry)
            else:
                still_pending.append(q)

        self.tracking.pending = still_pending

    @property
    def check_count(self) -> int:
        """Number of coverage checks performed."""
        return self._check_count

    @property
    def pending_count(self) -> int:
        return len(self.tracking.pending)

    @property
    def covered_count(self) -> int:
        return len(self.tracking.covered)
