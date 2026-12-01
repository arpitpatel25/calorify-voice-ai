"""Workout state updater — public interface preserved, internals replaced.

The previous implementation asked an LLM to rewrite three text blocks
(current_exercise / finished / pending) and emit clarification flow as
side-channel signals. That design conflated LLM judgment with state
bookkeeping and produced the bugs documented in the 2026-05-31 test call
(carry-over on exercise rename, target-cap overruns, clarification gates
leaking across turns, talker/tracker divergence).

This module now thin-wraps the intent extractor + reducer pipeline:

  utterance ──► IntentExtractor (LLM) ──► Intent
                                            │
                            WorkoutState ───►  reducer.apply ──► (new state, side effects)
                                            │
                                            └─► WorkoutStateUpdate (text diffs)

The public types ``WorkoutStateUpdater``, ``WorkoutStateUpdate``, and
``ClarificationContext`` keep their original shapes so the engine,
eval-capture wiring, and tests don't have to change.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.app.routine.schema import Routine
from calorify.voice.llm.base import BaseLLMProvider, LLMProviderError
from calorify.voice.models import WORKOUT_STATE

from calorify.voice.workout.intent_extractor import IntentExtractor
from calorify.voice.workout.intents import Intent
from calorify.voice.workout.reducer import ReducerResult, apply
from calorify.voice.workout.routine_loader import state_from_routine
from calorify.voice.workout.state import (
    ClarificationState as _ClarificationState,
)
from calorify.voice.workout.state import WorkoutState
from calorify.voice.workout.state_formatter import (
    render_current,
    render_finished,
    render_pending,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public types — preserved for engine.py compatibility
# ---------------------------------------------------------------------------


class ClarificationContext(BaseModel):
    """Public view of an outstanding yes/no clarification.

    The engine surfaces these to telemetry and uses them to recognise
    awaiting state across turns. Internals live in
    ``calorify.voice.workout.state.ClarificationState``.
    """

    clarification_type: str = Field(default="mid_set_switch")
    candidate_exercise: str
    in_progress_exercise: str
    in_progress_set_index: int
    ask_count: int = 1

    @classmethod
    def from_internal(cls, c: _ClarificationState) -> "ClarificationContext":
        return cls(
            clarification_type=c.type,
            candidate_exercise=c.candidate_exercise or "",
            in_progress_exercise=c.in_progress_exercise,
            in_progress_set_index=c.in_progress_set_index,
            ask_count=c.ask_count,
        )


class WorkoutStateUpdate(BaseModel):
    """Engine-facing diff. Only changed text blocks are non-None; side
    effects (timers, rest, clarification) are flat fields."""

    current_exercise: Optional[str] = None
    finished: Optional[str] = None
    pending: Optional[str] = None
    reason: str = ""

    # Activity timer
    start_activity_timer: bool = False
    activity_timer_name: Optional[str] = None
    stop_activity_timer: bool = False

    # Auto-rest
    auto_rest_seconds: Optional[int] = None
    skip_auto_rest_this_time: bool = False

    # Skip event
    skipped_exercise: Optional[str] = None

    # Clarification flow
    set_awaiting_clarification: Optional[ClarificationContext] = None
    clear_awaiting_clarification: bool = False
    mark_set_skipped: bool = False
    clarification_speak: Optional[str] = None


# ---------------------------------------------------------------------------
# Updater
# ---------------------------------------------------------------------------


class WorkoutStateUpdater:
    """Stateful service: holds the canonical ``WorkoutState`` for one session.

    ``process_utterance`` accepts the legacy text-block arguments for
    backwards compatibility but does NOT trust them — internal state is
    the source of truth. The legacy args are kept so engine.py and the
    eval-capture wiring don't have to change in this commit.
    """

    def __init__(
        self,
        provider: BaseLLMProvider,
        *,
        routine: Optional[Routine] = None,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self._extractor = IntentExtractor(
            provider, model=model, reasoning_effort=reasoning_effort
        )
        self._model = model or WORKOUT_STATE.model
        self._provider = provider
        self._state: WorkoutState = state_from_routine(routine)
        # Cache last rendered blocks so we can emit None for unchanged ones.
        self._rendered_current = render_current(self._state.current)
        self._rendered_finished = render_finished(self._state)
        self._rendered_pending = render_pending(self._state)

    # ---------- introspection (used by tests, telemetry) ----------

    @property
    def state(self) -> WorkoutState:
        """Read-only view of the canonical state. Do not mutate."""
        return self._state

    def reset(self, routine: Optional[Routine] = None) -> None:
        """Reset state to the routine baseline (used at session start)."""
        self._state = state_from_routine(routine)
        self._rendered_current = render_current(self._state.current)
        self._rendered_finished = render_finished(self._state)
        self._rendered_pending = render_pending(self._state)

    # ---------- the main entry ----------

    async def process_utterance(
        self,
        utterance: str,
        current_exercise: str = "",  # unused — internal state wins
        finished: str = "",          # unused
        pending: str = "",           # unused
        routine: str = "",           # unused
        last_ai_message: Optional[str] = None,
        awaiting_clarification: Optional[ClarificationContext] = None,
        on_capture: Optional[Any] = None,
    ) -> WorkoutStateUpdate:
        """Extract intent → apply reducer → render diff."""
        t0 = time.monotonic()

        # Engine may pass back its view of awaiting_clarification; treat it
        # as authoritative if internal state has none (defensive — engine
        # is the surface that survives across awaits).
        if (
            awaiting_clarification is not None
            and self._state.awaiting_clarification is None
        ):
            self._state.awaiting_clarification = _ClarificationState(
                type=awaiting_clarification.clarification_type,  # type: ignore[arg-type]
                in_progress_exercise=awaiting_clarification.in_progress_exercise,
                candidate_exercise=awaiting_clarification.candidate_exercise or None,
                in_progress_set_index=awaiting_clarification.in_progress_set_index,
                ask_count=awaiting_clarification.ask_count,
            )

        try:
            intent: Intent = await self._extractor.extract(
                utterance,
                self._state,
                last_ai_message=last_ai_message,
                on_capture=on_capture,
            )
        except LLMProviderError as exc:
            logger.error("[STATE-UPDATER] extractor failed: %s", exc)
            return WorkoutStateUpdate(reason=f"extractor error: {exc}")

        prev_clarification = self._state.awaiting_clarification
        result: ReducerResult = apply(self._state, intent)
        # Adopt the new state.
        self._state = result.state

        update = self._render_diff(result, prev_clarification)
        elapsed_ms = (time.monotonic() - t0) * 1000
        changed = _changed_sections(update)
        logger.info(
            "[TEXT-STATE-LLM] %.0fms | model=%s | changed=%s | reason='%s' | utterance='%s'",
            elapsed_ms,
            self._model,
            changed,
            (update.reason or result.note)[:60],
            utterance[:60],
        )
        return update

    # ---------- internals ----------

    def _render_diff(
        self,
        result: ReducerResult,
        prev_clarification: Optional[_ClarificationState],
    ) -> WorkoutStateUpdate:
        new_current = render_current(self._state.current)
        new_finished = render_finished(self._state)
        new_pending = render_pending(self._state)

        update = WorkoutStateUpdate(reason=result.note)
        if new_current != self._rendered_current:
            update.current_exercise = new_current
            self._rendered_current = new_current
        if new_finished != self._rendered_finished:
            update.finished = new_finished
            self._rendered_finished = new_finished
        if new_pending != self._rendered_pending:
            update.pending = new_pending
            self._rendered_pending = new_pending

        # Clarification transitions
        cur_c = self._state.awaiting_clarification
        if cur_c is not None and (prev_clarification is None or cur_c is not prev_clarification):
            update.set_awaiting_clarification = ClarificationContext.from_internal(cur_c)
        if prev_clarification is not None and cur_c is None:
            update.clear_awaiting_clarification = True

        # Side effects
        if result.clarification_speak:
            update.clarification_speak = result.clarification_speak
        if result.skipped_exercise:
            update.skipped_exercise = result.skipped_exercise
        if result.skip_auto_rest_once:
            update.skip_auto_rest_this_time = True
        if result.activity_timer_start:
            update.start_activity_timer = True
            update.activity_timer_name = result.activity_timer_start
        if result.activity_timer_stop:
            update.stop_activity_timer = True
        if result.auto_rest_seconds_changed:
            update.auto_rest_seconds = self._state.auto_rest_seconds

        return update


def _changed_sections(u: WorkoutStateUpdate) -> str:
    parts: list[str] = []
    if u.current_exercise is not None:
        parts.append("current")
    if u.finished is not None:
        parts.append("finished")
    if u.pending is not None:
        parts.append("pending")
    return ", ".join(parts) or "none"
