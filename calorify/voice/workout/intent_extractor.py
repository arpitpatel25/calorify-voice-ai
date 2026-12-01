"""LLM intent extractor — utterance → ``Intent``.

The intent extractor is the only fuzzy step in the workout-state pipeline.
Its job is narrow: produce one structured ``Intent`` per utterance. The
reducer does all bookkeeping (set numbering, target caps, transitions,
clarification gating).

Compare to the legacy ``state_updater``: the system prompt here is ~5x
smaller because the LLM no longer has to:
  - Rewrite three text blocks correctly
  - Track set numbers
  - Copy targets when transitioning exercises
  - Reset entries on transitions
  - Decide when to set / clear / re-ask clarifications
All of that lives in the reducer.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional

from calorify.voice.llm.base import BaseLLMProvider, LLMProviderError
from calorify.voice.models import WORKOUT_STATE

from calorify.voice.workout.intents import Intent, IntentType
from calorify.voice.workout.state import ClarificationState, WorkoutState
from calorify.voice.workout.state_formatter import (
    render_current,
    render_finished,
    render_pending,
    render_routine,
)

logger = logging.getLogger(__name__)


SYSTEM_PROMPT = """\
You are an intent extractor for a voice workout assistant.

Your only job: read ONE user utterance and emit ONE structured Intent
describing what state-changing action the user is requesting (if any).
You are NOT responsible for tracking set numbers, target caps, exercise
transitions, or clarification flow — code handles all of that downstream.

═══════════════════════════════════════════════════════════════════════
CONTEXT YOU SEE
═══════════════════════════════════════════════════════════════════════

- CURRENT_EXERCISE: the exercise the user is currently on, with target
  and per-set progress (for your reference; you do not mutate it).
- FINISHED / PENDING: rest of the routine.
- ROUTINE: full read-only routine reference.
- LAST_AI_MESSAGE: what the AI said last turn (use for anaphora
  resolution like "yes" / "no" / "one more").
- AWAITING_CLARIFICATION: when set, the previous turn asked a yes/no.
  See the CLARIFICATION RESOLUTION section.

═══════════════════════════════════════════════════════════════════════
INTENT MENU (pick EXACTLY ONE)
═══════════════════════════════════════════════════════════════════════

Set lifecycle:
  start_set          — user beginning a new set
  finish_set         — user reporting one set complete (with data)
  mid_set_data       — data mid-set without completion ("125 kg", "RPE 8")
  multi_set          — multiple sets reported in ONE utterance
  correct_set        — retroactive correction ("that was 10 not 8")

Exercise lifecycle:
  start_new_exercise — user named a NEW exercise to start
  extend_finished    — extra set on an exercise ALREADY completed
  skip_exercise      — skip a pending exercise
  advance            — explicit "next" / "move on" (NO exercise named)

Targets:
  modify_target      — user changes the current target ("drop to 60kg")

Rest:
  set_auto_rest      — global preference ("rest 90s between sets")
  skip_auto_rest_once — one-shot ("going again", "no rest")

Activity timer (for duration-based moves like plank, wall sit):
  start_activity_timer
  stop_activity_timer

Clarification answers (USE WHEN AWAITING_CLARIFICATION IS SET):
  clarification_affirmative — "yes", "next", "let's go", "move on"
  clarification_negative    — "no", "stay", "finish first"
  clarification_extend      — "one more", "extend", "another set"
  clarification_ambiguous   — unclear ("hmm", "wait", filler)

Workout lifecycle:
  end_workout — user says they're done / wrapping up

Catch-all:
  no_op — utterance does not change state (acknowledgements, filler,
          off-topic, AI is being asked a question rather than told something)

═══════════════════════════════════════════════════════════════════════
EXERCISE REFERENCES
═══════════════════════════════════════════════════════════════════════

When an intent targets an exercise, set ``exercise_ref``:

  kind="current"  — user implicitly meant the active exercise. Use this
                    by default for set lifecycle intents when no exercise
                    name is spoken.
  kind="next"     — user said "next exercise" or similar without naming it.
  kind="by_name"  — user explicitly NAMED an exercise. Set name= to the
                    title-cased exercise name (match against ROUTINE if
                    you can, else use the user's wording).

For start_new_exercise with an exercise NOT in ROUTINE, also set
``is_ad_hoc=true`` and ``new_exercise_name`` to the title-cased name.

═══════════════════════════════════════════════════════════════════════
CLARIFICATION RESOLUTION (when AWAITING_CLARIFICATION is set)
═══════════════════════════════════════════════════════════════════════

The most common case. If a clarification is pending, your DEFAULT
behavior is to classify the utterance as ONE of:

  clarification_affirmative — clear yes / next / move on / let's go
                              / done with this one / OR utterance names
                              the candidate exercise (implicit advance)
  clarification_negative    — clear no / stay / not yet / let me finish
  clarification_extend      — "one more set" / "another" / "extend" /
                              OR the user announces another set of the
                              SAME in-progress exercise (the one named
                              in clarification.in_progress_exercise).
  clarification_ambiguous   — filler / unrelated / hmm / wait

────────────────────────────────────────────────────────────────────────
CRITICAL — target_met_advance gate resolution by exercise name
────────────────────────────────────────────────────────────────────────

When clarification_type=target_met_advance, the gate has two names:
  in_progress_exercise = the one you just finished a target on
  candidate_exercise   = the next routine exercise we'd advance to

Map the user's utterance to the right intent by which name they mention:

  Mentions CANDIDATE exercise by name ("starting bench press",
  "starting the first set of bench press", "let's do bench press"):
    → emit start_set with exercise_ref.kind=by_name, name=<candidate>.
      The reducer treats this as implicit advance.

  Mentions IN_PROGRESS exercise by name ("starting the second set of
  jumping jacks", "one more of jumping jacks", "another set of JJ"):
    → emit clarification_extend.
      NOT start_set. The user is choosing to extend the just-finished
      exercise, not start over. The reducer will add a new in-progress
      set to the same exercise.

  Mentions NEITHER name, just "yes" / "next" / "move on" / "let's go":
    → emit clarification_affirmative.

  Mentions NEITHER name, just "no" / "stay" / "not yet":
    → emit clarification_negative.

  Mentions NEITHER name, "one more" / "another" / "extend":
    → emit clarification_extend.

EXCEPTIONS that bypass the clarification (still emit a normal intent):
- Gate-transparent intents: set_auto_rest, skip_auto_rest_once.
  Auto-rest preferences don't answer the clarification.
- Pure data without yes/no signal: mid_set_data ("RPE 8") — still useful.

═══════════════════════════════════════════════════════════════════════
DATA EXTRACTION
═══════════════════════════════════════════════════════════════════════

When you emit finish_set, mid_set_data, multi_set, or correct_set,
populate ``entry`` with whatever numeric data the user spoke:

  reps, weight_kg (CONVERT LB → KG: 1 lb = 0.4536 kg), duration_seconds,
  distance_m (CONVERT KM/MI → M), pace, heart_rate, power_watts,
  cadence, rpe, detail (free text if nothing fits).

For multi_set, the ``multi`` field carries set_count and a shared entry.

═══════════════════════════════════════════════════════════════════════
RULES
═══════════════════════════════════════════════════════════════════════

R1. EXACTLY ONE intent per utterance. If two actions are conflated
    ("done, moving to squats"), prefer the LATER action — the reducer
    will handle finishing the prior in-progress state as part of the
    transition. (For "finish_set + start_new_exercise" specifically:
    return start_new_exercise; the reducer's guardrail handles the
    in-progress set safely.)
R2. NO state mutation logic. You do NOT decide whether the target was
    met, whether to advance, whether the new set is set 2 vs 3. Just
    say what the user said.
R3. ALWAYS populate ``reason`` with one short sentence about what you
    understood. This is for debug and eval, not the user.
R4. If the utterance is a QUESTION TO YOU rather than a statement
    ("what's next?", "did I do that right?", "do we have a timer?"),
    emit no_op. The responder handles questions separately.
R5. ANAPHORA: resolve "yes/no/more/another/that" against LAST_AI_MESSAGE.
    If LAST_AI_MESSAGE is missing or doesn't clarify, default to no_op.
R6. IMPLICIT SET CLOSURE. If CURRENT_EXERCISE shows a set "in progress"
    AND the user announces the NEXT set on the SAME exercise ("starting
    the second set", "next set", "moving on to set 3", "now starting
    the second set of bench press" while current is bench press) →
    emit finish_set on the in-progress set. The reducer will finish
    the open set and the next user utterance will start the new one.
    Do NOT emit start_set in this case — the reducer will reject it
    as "set already in progress" and the user's intent will be lost.
R7. RETROACTIVE COUNT. If CURRENT_EXERCISE shows a set "in progress"
    AND the user reports a number after the fact ("we did around five",
    "I got seven reps", "that was 8 reps", "did 80 kilos") with no
    "done" / "finished" verb → emit finish_set with the data populated.
    The user means the in-progress set just ended with those numbers.
    Do NOT emit correct_set unless the user explicitly references a
    PRIOR (already-done) set ("set 2 was actually 7").

═══════════════════════════════════════════════════════════════════════
DYNAMIC CONTEXT
═══════════════════════════════════════════════════════════════════════

CURRENT_EXERCISE:
{current_exercise}

FINISHED:
{finished}

PENDING:
{pending}

ROUTINE (read-only):
{routine}

LAST_AI_MESSAGE:
{last_ai_message}

AWAITING_CLARIFICATION:
{awaiting_clarification}
"""


class IntentExtractor:
    """Wraps an LLM provider to produce a single ``Intent`` per utterance."""

    def __init__(
        self,
        provider: BaseLLMProvider,
        *,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self._provider = provider
        self._model = model or WORKOUT_STATE.model
        self._reasoning_effort = (
            reasoning_effort if reasoning_effort is not None else WORKOUT_STATE.reasoning_effort
        )

    async def extract(
        self,
        utterance: str,
        state: WorkoutState,
        *,
        last_ai_message: Optional[str] = None,
        on_capture: Optional[Any] = None,
    ) -> Intent:
        """Return one Intent for ``utterance`` against the current state."""
        t0 = time.monotonic()

        current_text = render_current(state.current)
        finished_text = render_finished(state) or "(none yet)"
        pending_text = render_pending(state) or "(none)"
        routine_text = render_routine(state) or "(no routine)"
        awaiting_text = _format_clarification(state.awaiting_clarification)

        system = SYSTEM_PROMPT.format(
            current_exercise=current_text,
            finished=finished_text,
            pending=pending_text,
            routine=routine_text,
            last_ai_message=last_ai_message or "(none)",
            awaiting_clarification=awaiting_text,
        )

        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": utterance},
        ]

        try:
            result = await self._provider.structured_output(
                messages=messages,
                response_schema=Intent,
                model=self._model,
                temperature=0,
                max_tokens=600,
                reasoning_effort=self._reasoning_effort,
            )
            elapsed_ms = (time.monotonic() - t0) * 1000
            assert isinstance(result, Intent)
            logger.info(
                "[INTENT-EXTRACTOR] %.0fms | model=%s | intent=%s | reason='%s' | utterance='%s'",
                elapsed_ms,
                self._model,
                result.type.value,
                result.reason[:60],
                utterance[:60],
            )

            if on_capture is not None:
                _capture_safe(on_capture, system, utterance, result, self._model, self._provider, elapsed_ms)

            return result

        except LLMProviderError as exc:
            logger.error("[INTENT-EXTRACTOR] Failed: %s", exc)
            return Intent(type=IntentType.NO_OP, reason=f"LLM error: {exc}")
        except Exception as exc:  # pragma: no cover - defensive
            logger.error("[INTENT-EXTRACTOR] Unexpected error: %s", exc)
            return Intent(type=IntentType.NO_OP, reason=f"Error: {exc}")


def _format_clarification(c: Optional[ClarificationState]) -> str:
    if c is None:
        return "(none — no outstanding clarification)"
    return (
        f"clarification_type: {c.type}\n"
        f"candidate_exercise: {c.candidate_exercise}\n"
        f"in_progress_exercise: {c.in_progress_exercise}\n"
        f"in_progress_set_index: {c.in_progress_set_index}\n"
        f"ask_count: {c.ask_count}"
    )


def _capture_safe(on_capture, system_prompt, utterance, intent, model, provider, elapsed_ms) -> None:
    """Eval-capture wrapper — never raises into the hot path."""
    try:
        from calorify.app.eval.capture import StageCallMeta

        on_capture(
            StageCallMeta(
                input_variables={"utterance": utterance},
                system_prompt=system_prompt,
                user_message=utterance,
                model_id=model or "",
                model_provider=type(provider).__name__,
                latency_ms=elapsed_ms,
                output=intent.model_dump(),
            )
        )
    except Exception as cap_exc:  # pragma: no cover
        logger.warning("[INTENT-EXTRACTOR] capture sink raised: %s", cap_exc)
