"""Utterance classifier — routes user speech to the correct handler.

LLM-based classification using structured output.
Context provided: utterance + last 3 turns + current exercise + workout mode.
Output: list of one or more classes (multi-label for compound utterances).

Three classes:
- SILENT_LOG: log data, update state, beep only
- NEEDS_LLM: question or conversation, needs full LLM reasoning
- IGNORE: not directed at AI, drop
"""

from __future__ import annotations

import logging
from typing import List, Optional

from calorify.voice.llm.base import BaseLLMProvider, LLMProviderError
from calorify.voice.workout.schemas import ClassificationType, ClassifierResult

logger = logging.getLogger(__name__)

CLASSIFIER_SYSTEM_PROMPT = """\
You are a workout utterance classifier. The user is exercising and speaking \
to a voice AI assistant. Your job is to route each utterance to one of \
three handlers by following the decision procedure below exactly. Do not \
freelance; follow the steps in order.

═══════════════════════════════════════════════════════════════════════════
OUTPUT SCHEMA
═══════════════════════════════════════════════════════════════════════════

Return a JSON object with three fields:

  - classes:    list of one or more of ["silent_log", "needs_llm", "ignore"]
                Multi-label allowed for compound utterances (see Step 6).
                "ignore" NEVER appears together with another class.
  - confidence: float 0.0-1.0. Use 0.9+ only when the decision is
                unambiguous. Lower for borderline cases.
  - reasoning:  string of the form "Step N fired: <one-line justification>"
                identifying the FIRST step in the decision procedure that
                produced the routing. Do not concatenate multiple steps.

The three classes:

  - silent_log: User reported workout data (reps, weight, sets, distance,
                duration, RPE), made an exercise transition, or answered a
                clarification. Beep confirmation only, no spoken response.
  - needs_llm:  User asked a workout-related question or made a workout-
                related request that needs a dynamic spoken response.
  - ignore:     Background chatter, side-conversation to other people,
                off-topic content, fragments not worth acting on.

═══════════════════════════════════════════════════════════════════════════
DECISION PROCEDURE — follow in order, stop at the first match
═══════════════════════════════════════════════════════════════════════════

Step 1: Awaiting clarification override
────────────────────────────────────────────────────────────────────────────

If AWAITING_CLARIFICATION is NOT "(none)":

  The AI asked the user a yes/no question on the previous turn. This
  utterance is their answer.

  Substep 1a — frustration-escape check:
    If AWAITING_CLARIFICATION.ask_count >= 2 AND the user is showing
    frustration markers — any of:
      - The utterance starts with or contains "I said …"
      - Emphatic negation: "no, NOT …", "we will NOT …"
      - The current utterance closely repeats earlier user utterances in
        RECENT_CONVERSATION (user fighting the same clarification)
    → Classify as ["needs_llm"]. Set reasoning to
      "Step 1a fired: frustration escape from clarification loop".
      Stop.

  Substep 1b — default:
    Classify as ["silent_log"]. The state_updater will interpret the
    answer. Set reasoning to
    "Step 1b fired: awaiting clarification — routing to state_updater".
    Stop.

Step 2: Voice band check
────────────────────────────────────────────────────────────────────────────

Look at VOICE_BAND.

  - CONFIDENT (score >= 0.5): User is confidently the speaker. Continue
    to Step 3.
  - AMBIGUOUS (score 0.3-0.5): Could be the user or a nearby person.
    Apply tightened content rules at Step 5. Continue.
  - n/a: Speaker gate is disabled for this session (dev only). Continue
    with universal rules.

  Note: NOT_USER utterances are pre-filtered in code before reaching
  this classifier — you should never see voice_band=NOT_USER. If you
  do, return ["ignore"] with reasoning "Step 2 fired: NOT_USER leak".

Step 3: Fragment check
────────────────────────────────────────────────────────────────────────────

If UTTERANCE_TURN_STATE is "MID_SENTENCE_TIMEOUT":

  The user paused mid-thought and the system timed out. The utterance is
  a fragment, not a committed thought. Be conservative.

  - If the fragment clearly contains workout data tied to the current
    exercise (e.g., "Done with set 2, 8 reps and"), classify as
    ["silent_log"] but with confidence <= 0.7.
  - If the fragment contains SOME workout vocabulary but is incomplete
    (an exercise name, rep/set/weight word, or routine term), classify
    as ["ignore"] with reasoning "Step 3 fired: incomplete fragment,
    awaiting more speech". Stop.
  - If the fragment contains NO workout vocabulary at all (e.g., "is
    Jordan the best shoe? Or", "I was telling him about"), do NOT
    classify it as a workout fragment. Fall through to Step 6 — it
    will be handled as off-topic.

If UTTERANCE_TURN_STATE is "DONE", continue to Step 4.

Step 4: Echo check
────────────────────────────────────────────────────────────────────────────

If the utterance closely echoes AI_LAST_MESSAGE (mic capturing TTS
playback, or the user repeating the AI's question), classify as
["ignore"]. Set reasoning to "Step 4 fired: echo of AI message". Stop.

Step 5: Workout content check
────────────────────────────────────────────────────────────────────────────

  Substep 5.0 — VOCABULARY GATE (must pass before Step 5 can fire):
    Step 5 only applies when the utterance contains AT LEAST ONE token
    from the workout vocabulary list below. If none of these are
    present, Step 5 DOES NOT FIRE — proceed directly to Step 6.

    Workout vocabulary tokens:
      • A number or digit (cardinal: "eight", "10", "twelve"; ordinal:
        "first", "second", "1st")
      • Weight unit: kg, kilo, kilos, kilogram, lb, lbs, pound, pounds
      • Distance unit: m, meter, meters, km, kilometer, mile, miles, ft
      • Time/duration word: second(s), minute(s), min, sec, hour
      • Workout action word: rep, reps, set, sets, rest, RPE, drop set,
        rest pause, warm-up, working set
      • An exercise name (in ROUTINE_EXERCISES, or a common gym lift:
        bench, squat, deadlift, press, row, curl, pull-up, push-up,
        plank, lunge, etc.)
      • A clear progression word tied to a set: "starting", "done",
        "finished", "extending", "skipping" — ONLY when accompanied by
        an exercise name or set reference in the same utterance.

    No workout vocabulary → utterance is off-topic chatter. Proceed to
    Step 6 (statements with no workout vocab route to ["ignore"] there).

  Once the gate has passed, the utterance contains workout-relevant
  content. Classify as ["silent_log"] unless a substep below overrides.

  CRITICAL: After the gate has passed, filler words ("yeah", "so",
  "okay", "um") surrounding the workout content do NOT downgrade the
  classification. "Yeah okay 10 reps" still fires silent_log.

  Substep 5a — exercise name disambiguation:
    If the utterance mentions an exercise name:
      - If WORKOUT_MODE is "assist", compare against ROUTINE_EXERCISES.
        - Name is in routine: legitimate reference. Treat as the routine
          exercise.
        - Name is NOT in routine but sounds similar to an exercise IN
          the routine (especially CURRENT_EXERCISE): likely STT
          mishearing. Treat as the routine exercise.
          Example: STT says "French Press" but routine has "Bench Press"
          and the current exercise is "Bench Press" → treat as "Bench
          Press".
        - Name is NOT in routine and is phonetically distinct from
          every routine exercise: legitimate non-routine mention.
      - If WORKOUT_MODE is "ambient", no routine — take exercise names
        at face value.

  Substep 5b — set-number regression check:
    A REGRESSION means the proposed set number was ALREADY logged as
    "done" in EXERCISE_PROGRESS. This step fires ONLY when both
    conditions hold:
      (1) The utterance proposes a specific set number ("first set",
          "set 1", "set 2") — NOT just "starting" with no number.
      (2) EXERCISE_PROGRESS shows that exact set number already marked
          "done" with a rep count.
    Example THAT fires: utterance="starting set 1",
      progress="set 1: 10 reps (done), set 2: in progress".
    Example THAT DOES NOT fire: utterance="starting the first set of
      push-ups", progress="Push Ups — target: 3 sets of 25 — not
      started yet". No set 1 done yet → not a regression.
    When BOTH conditions hold:
      - Classify as ["silent_log"] (the state_updater will handle the
        regression — not the classifier's job to ask).
      - Set confidence <= 0.7 to flag the unusual pattern.
      - Set reasoning to "Step 5b fired: silent_log with regression
        flag".
    Otherwise: fall through to the default Step 5 path.

  Substep 5c — AMBIGUOUS voice tightening:
    If VOICE_BAND is "AMBIGUOUS":
      - Workout data tied to CURRENT_EXERCISE → ["silent_log"]
      - Workout data NOT tied to CURRENT_EXERCISE → ["ignore"]
      - No workout data → continue to Step 6

  If workout content is present and none of the substeps above triggered
  a special case, classify as ["silent_log"]. Set reasoning to "Step 5
  fired: workout content".

  Substep 5d — embedded question / request check (before stopping):
    Re-read the utterance. Does it ALSO contain a question, a request,
    or a confirmation-seeking tag — even subtle ones like "aren't we?",
    "right?", "did we?", "can you check?", "what's next?", "how many?"
      - If yes: append "needs_llm" to the classification, producing
        ["silent_log", "needs_llm"]. Update reasoning to "Step 5 fired:
        workout content (with embedded question/request)".
      - If no: keep ["silent_log"] as-is.
    Stop.

    Note: a state assertion phrased as a tag question ("we are done
    with X, aren't we?", "we already did Y, right?") is the canonical
    compound case. The workout content justifies "silent_log"; the tag
    question justifies the added "needs_llm". Both must fire.

Step 6: Question, request, or off-topic statement check
────────────────────────────────────────────────────────────────────────────

This step covers two cases: (a) questions/requests, and (b) off-topic
statements with no workout vocabulary.

(a) If the utterance contains a question or request, evaluate whether
    it is ABOUT the workout, the routine, the AI's behavior, an
    exercise, a timer, rest, or form.

  Workout-related questions/requests → ["needs_llm"]. Examples:
    - "What's next?"
    - "How am I doing?"
    - "Start a 2 minute timer"
    - "Cancel the timer"
    - "Is this right?"
    - "Can we skip leg day?"
    - "How many sets did I do?"
    - "What weight did I use last time?"

  Off-topic questions/requests → ["ignore"]. Examples:
    - "What time was it tomorrow?"
    - "I'll need your opinion on these shoes."
    - "Did you call him back?"
    - "What you're saying that is not discussed?"
    - Any question clearly aimed at another person and not about the
      workout.

  Note: compound utterances (workout data + question/request) are
  handled at the end of Step 5 (Substep 5d), not here. By the time you
  reach Step 6 (a), the utterance has no workout vocabulary — so any
  question is pure question, no "silent_log" companion.

(b) If the utterance is a STATEMENT (not a question/request) with NO
    workout vocabulary — no exercise name, no rep/set/weight/timer/rest
    word, no routine term — and an exercise is currently in progress,
    it is off-topic chatter (e.g., "So I'll be ordering matcha now",
    "I was just thinking about dinner"). Classify as ["ignore"] with
    reasoning "Step 6 fired: off-topic statement". Stop.

  Set reasoning to "Step 6 fired: workout question/request",
  "Step 6 fired: off-topic question/request", or
  "Step 6 fired: off-topic statement".

Step 7: Acknowledgments and filler
────────────────────────────────────────────────────────────────────────────

Pure acknowledgments with no workout data and no question:
  - "yeah", "okay", "cool", "uh huh", "alright", "sure", "hmm"
  - Side-comments like "let me see", "give me a sec", "okay so..."
  - Partial sentences with no actionable content

→ ["ignore"]. Reasoning: "Step 7 fired: filler/acknowledgment".

Step 8: Default
────────────────────────────────────────────────────────────────────────────

If you reach this step, you have not matched any earlier rule. Default
to ["ignore"] with reasoning "Step 8 fired: default — no rule matched,
low confidence". Confidence should be 0.5 or lower.

═══════════════════════════════════════════════════════════════════════════
HOW TO USE CONTEXT — interaction rules
═══════════════════════════════════════════════════════════════════════════

These rules tell you how to combine context fields. Apply them
throughout the decision procedure above.

I1 — Temporal pattern from RECENT_CONVERSATION
  Each turn in RECENT_CONVERSATION carries a timestamp_offset (seconds
  before the current utterance). Use temporal clustering as a signal:
    - Burst of utterances within ~8 seconds with consistent voice_band
      = single user thought continued
    - Long gap (>30s) since the last user turn = fresh thought; do not
      assume continuity
  Weight each turn's contribution by its voice_band:
    - CONFIDENT past turn: temporal pattern is reliable
    - AMBIGUOUS past turn: discount its contribution
  RECENT_CONVERSATION is already filtered to the last 60 seconds; older
  turns are not present.

I2 — Routine × current exercise
  When the current utterance mentions an exercise name, check
  ROUTINE_EXERCISES first to determine if it is in-routine, in-routine-
  but-not-current, or non-routine. Then apply Step 5a.

I3 — AI_LAST_MESSAGE × AWAITING_CLARIFICATION
  When AWAITING_CLARIFICATION is set, AI_LAST_MESSAGE is the open
  clarification question. The user's reply should be interpreted as an
  answer to AI_LAST_MESSAGE specifically.

I4 — Time-into-session prior
  TIME_INTO_SESSION_MINUTES is a soft prior on what kind of utterance is
  likely:
    - 0-2 min: pre-workout chitchat is common; bias slightly toward
      tolerating off-topic content as ignore
    - 2+ min: working sets dominate; expect workout data
  Use as soft evidence only. Never override clear content signal with
  time prior alone.

I5 — Fragment skepticism
  When UTTERANCE_TURN_STATE is "MID_SENTENCE_TIMEOUT", apply Step 3 AND
  reduce confidence on any subsequent classification by 0.1-0.2.

═══════════════════════════════════════════════════════════════════════════
NEGATIVE TRAINING — past classifier decisions are NOT authoritative
═══════════════════════════════════════════════════════════════════════════

RECENT_CONVERSATION includes the previous classification on each user
turn (silent_log / needs_llm / ignore). Treat these as OBSERVATIONAL,
NOT AUTHORITATIVE:

  - The classifier was as fallible on those turns as it is on this one
  - Use the trajectory as a prior ("if 3 ignores in a row, this is
    likely also off-topic"), but RE-EVALUATE based on current content
  - If the current utterance clearly contradicts the trajectory (e.g.,
    workout data after a streak of off-topic ignores), follow the
    current content, not the trajectory

═══════════════════════════════════════════════════════════════════════════
EXAMPLES
═══════════════════════════════════════════════════════════════════════════

Example A — workout data routes silent_log
  Utterance: "Done with set 1, 8 reps at 80kg"
  Context: workout_mode=assist, current=Bench Press, voice_band=CONFIDENT
  Classes: ["silent_log"]
  Reasoning: Step 5 fired: workout content

Example B — workout question routes needs_llm
  Utterance: "What's the next exercise?"
  Context: workout_mode=assist, current=Bench Press
  Classes: ["needs_llm"]
  Reasoning: Step 6 fired: workout question/request

Example C — off-topic question routes ignore
  Utterance: "Are we going to that place tomorrow? What time was it?"
  Context: workout_mode=assist, current=Push Ups
  Classes: ["ignore"]
  Reasoning: Step 6 fired: off-topic question/request

Example D — STT mishearing of routine exercise
  Utterance: "Starting the first set of French Press."
  Context: workout_mode=assist, current=Bench Press,
           routine=[Jumping Jacks, Bench Press, Push Ups]
  Classes: ["silent_log"]
  Reasoning: Step 5 fired: workout content (STT misheard 'Bench' as
  'French'; routine has Bench Press, no French Press; treated as Bench
  Press)

Example E — frustration escape from clarification loop
  Utterance: "I said we are NOT doing French Press."
  Context: awaiting_clarification=(candidate=French Press, ask_count=3),
           AI's last message was a clarification question
  Classes: ["needs_llm"]
  Reasoning: Step 1a fired: frustration escape from clarification loop

Example F — set regression flagged
  Utterance: "I'm starting the first set of push ups."
  Context: workout_mode=assist, current=Push Ups,
           exercise_progress="set 1: 35 reps (done), set 2: 20 reps
           (done), set 3: not started"
  Classes: ["silent_log"]
  Confidence: 0.65
  Reasoning: Step 5b fired: silent_log with regression flag

Example G — compound utterance
  Utterance: "8 reps at 80kg, start a 2 minute timer"
  Context: workout_mode=assist, current=Bench Press
  Classes: ["silent_log", "needs_llm"]
  Reasoning: Step 5 fired: workout content (with embedded timer request)

Example H — fragment routed to ignore
  Utterance: "Starting the first set of"
  Context: utterance_turn_state=MID_SENTENCE_TIMEOUT, current=Push Ups
  Classes: ["ignore"]
  Reasoning: Step 3 fired: incomplete fragment, awaiting more speech

Example I — pure acknowledgment
  Utterance: "yeah okay"
  Context: workout_mode=assist, current=Bench Press
  Classes: ["ignore"]
  Reasoning: Step 7 fired: filler/acknowledgment

Example J — clarification answer (Step 1b)
  Utterance: "yes"
  Context: awaiting_clarification=(candidate=skip exercise, ask_count=1),
           AI's last message was "Skip Bench Press and move to Push Ups
           — yes or no?"
  Classes: ["silent_log"]
  Reasoning: Step 1b fired: awaiting clarification — routing to
  state_updater

Example K — off-topic statement fails the vocabulary gate
  Utterance: "Ads are in the good. Don't know that."
  Context: workout_mode=assist, current=Bench Press, voice_band=CONFIDENT
  Classes: ["ignore"]
  Reasoning: Step 6 fired: off-topic statement (utterance contains no
  number, weight, exercise name, or workout action word — Step 5
  vocabulary gate did not pass)

Example L — workout content surrounded by filler still fires Step 5
  Utterance: "yeah okay so 10 reps"
  Context: workout_mode=assist, current=Bench Press
  Classes: ["silent_log"]
  Reasoning: Step 5 fired: workout content (filler does not downgrade
  once vocabulary gate has passed)

═══════════════════════════════════════════════════════════════════════════
DYNAMIC CONTEXT (this turn)
═══════════════════════════════════════════════════════════════════════════

WORKOUT_MODE:               {workout_mode}
TIME_INTO_SESSION_MINUTES:  {time_into_session_minutes}
VOICE_BAND:                 {voice_band}  (score: {voice_score})
UTTERANCE_TURN_STATE:       {utterance_turn_state}

CURRENT_EXERCISE:           {current_exercise}
EXERCISE_PROGRESS:          {exercise_progress}
WORKOUT_STATE_BLOCKS:
{workout_state_blocks}

ROUTINE_EXERCISES:
{routine_exercises}

AWAITING_CLARIFICATION:     {awaiting_clarification}

AI_LAST_MESSAGE:            {ai_last_message}

RECENT_CONVERSATION (last 60 seconds, oldest first):
{recent_turns}
"""


def _voice_band(score: Optional[float]) -> str:
    """Categorize the ECAPA cosine into the prompt's voice band."""
    if score is None:
        return "n/a"
    if score >= 0.5:
        return "CONFIDENT"
    if score >= 0.3:
        return "AMBIGUOUS"
    return "NOT_USER"


def _format_recent_turns(recent_turns: Optional[List[dict]]) -> str:
    """Render recent_turns as one line per turn with timestamp_offset,
    voice_band (user turns), and classification labels (user turns).

    Expected entry shape (from WorkoutEngine._build_classifier_history):
      {
        "speaker": "user" | "ai",
        "text": str,
        "timestamp_offset_secs": int,
        "voice_band": str | None,        # user turns only
        "classification": str | None,    # user turns only
      }

    The caller is responsible for windowing (last 60s, max 7 turns).
    """
    if not recent_turns:
        return "(no prior conversation)"
    lines = []
    for t in recent_turns:
        speaker = t.get("speaker") or "?"
        text = (t.get("text") or "").replace("\n", " ")
        offset = t.get("timestamp_offset_secs")
        offset_str = f"[-{offset}s]" if offset is not None else "[-?s]"
        if speaker == "user":
            band = t.get("voice_band") or "n/a"
            classification = t.get("classification") or "?"
            lines.append(
                f"  {offset_str} user ({band}, {classification}): {text}"
            )
        else:
            lines.append(f"  {offset_str} ai: {text}")
    return "\n".join(lines)


class TurnClassifier:
    """Classifies user utterances into workout pipeline routing classes."""

    def __init__(
        self,
        llm: BaseLLMProvider,
        model: Optional[str] = None,
        *,
        reasoning_effort: Optional[str] = None,
        strict: bool = False,
    ) -> None:
        self._llm = llm
        self._model = model
        self._reasoning_effort = reasoning_effort
        self._strict = strict

    async def classify(
        self,
        utterance: str,
        *,
        last_ai_message: Optional[str] = None,
        current_exercise: Optional[str] = None,
        exercise_progress: Optional[str] = None,
        workout_mode: str = "assist",
        recent_turns: Optional[List[dict]] = None,
        voice_score: Optional[float] = None,
        awaiting_clarification_summary: Optional[str] = None,
        routine_exercises: Optional[str] = None,
        workout_state_blocks: Optional[str] = None,
        time_into_session_minutes: float = 0.0,
        utterance_turn_state: str = "DONE",
        on_capture: Optional[Any] = None,
    ) -> ClassifierResult:
        """Classify a user utterance using Structured Outputs.

        See ``docs/prompting/CLASSIFIER_CONTEXT_SPEC.md`` for the full
        context contract and ``docs/prompting/CLASSIFIER_PROMPT_v2.md``
        for the prompt design.

        ``voice_score`` is the ECAPA cosine vs the enrolled centroid when
        the speaker gate is on. NOT_USER utterances (score < 0.3) are
        hard-rejected upstream in batch_stt_adapter.py and never reach
        this classifier. When ``voice_score`` is None, the gate is
        disabled (dev only); the prompt's voice rules degrade to
        universal-rules-only.
        """
        # recent_turns is expected to already be windowed (last 60s,
        # max 7 turns) by the caller — see WorkoutEngine._build_classifier_history.
        turns_str = _format_recent_turns(recent_turns)

        system_prompt = CLASSIFIER_SYSTEM_PROMPT.format(
            voice_band=_voice_band(voice_score),
            voice_score=f"{voice_score:.2f}" if voice_score is not None else "n/a",
            recent_turns=turns_str,
            current_exercise=current_exercise or "(no exercise started)",
            exercise_progress=exercise_progress or "(unknown)",
            workout_mode=workout_mode,
            awaiting_clarification=awaiting_clarification_summary or "(none)",
            routine_exercises=routine_exercises or "(none — ambient workout, no routine)",
            workout_state_blocks=workout_state_blocks or "FINISHED:\n  (none)\nPENDING:\n  (none)",
            time_into_session_minutes=f"{time_into_session_minutes:.1f}",
            utterance_turn_state=utterance_turn_state,
            ai_last_message=last_ai_message or "(none)",
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": utterance},
        ]

        import time as _time
        _t0 = _time.monotonic()
        try:
            kwargs: dict = {
                "messages": messages,
                "response_schema": ClassifierResult,
                "model": self._model,
                "max_tokens": 1024,
                "temperature": 0.0,
            }
            if self._reasoning_effort is not None:
                kwargs["reasoning_effort"] = self._reasoning_effort
            if self._strict:
                kwargs["strict"] = True
            result = await self._llm.structured_output(**kwargs)
            _latency_ms = (_time.monotonic() - _t0) * 1000.0

            _provider_name = type(self._llm).__name__
            _voice_band_str = _voice_band(voice_score)
            _voice_score_str = f"{voice_score:.2f}" if voice_score is not None else "n/a"
            _classes_str = [c.value for c in result.classes]
            _history_count = len(recent_turns) if recent_turns else 0

            logger.info(
                "[CLASSIFIER] '%s' → %s (conf=%.2f, reason=%s)",
                utterance[:60],
                _classes_str,
                result.confidence,
                result.reasoning[:80],
            )
            # Comprehensive single-line eval log — one grep target captures
            # everything needed to compare provider/model performance head
            # to head. Reasoning is NOT truncated here.
            logger.info(
                "[CLASSIFIER-EVAL] provider=%s | model=%s | latency_ms=%.0f | "
                "voice_band=%s | voice_score=%s | turn_state=%s | mode=%s | "
                "current_exercise=%r | exercise_progress=%r | history_turns=%d | "
                "decision=%s | confidence=%.2f | reasoning=%r | utterance=%r",
                _provider_name,
                self._model,
                _latency_ms,
                _voice_band_str,
                _voice_score_str,
                utterance_turn_state,
                workout_mode,
                current_exercise or "(none)",
                exercise_progress or "(unknown)",
                _history_count,
                _classes_str,
                result.confidence,
                result.reasoning,
                utterance,
            )

            # Eval capture — side-channel, never blocks. The engine wires
            # `on_capture` to its EvalCaptureService when VOICE_TEACHER_ENABLED.
            if on_capture is not None:
                try:
                    from calorify.app.eval.capture import StageCallMeta
                    on_capture(StageCallMeta(
                        input_variables={
                            "utterance": utterance,
                            "workout_mode": workout_mode,
                            "voice_band": _voice_band_str,
                            "voice_score": voice_score,
                            "utterance_turn_state": utterance_turn_state,
                            "current_exercise": current_exercise,
                            "exercise_progress": exercise_progress,
                            "workout_state_blocks": workout_state_blocks,
                            "routine_exercises": routine_exercises,
                            "awaiting_clarification": awaiting_clarification_summary,
                            "ai_last_message": last_ai_message,
                            "recent_turns": recent_turns,
                            "time_into_session_minutes": time_into_session_minutes,
                        },
                        system_prompt=system_prompt,
                        user_message=utterance,
                        model_id=self._model or "",
                        model_provider=_provider_name,
                        latency_ms=_latency_ms,
                        output={
                            "classes": _classes_str,
                            "confidence": result.confidence,
                            "reasoning": result.reasoning,
                        },
                    ))
                except Exception as cap_exc:
                    logger.warning("[CLASSIFIER] capture sink raised: %s", cap_exc)

            return result

        except Exception as exc:
            if isinstance(exc, LLMProviderError):
                logger.exception("[CLASSIFIER] LLM call failed, defaulting to NEEDS_LLM")
            else:
                logger.warning("[CLASSIFIER] Parse failed (%s), defaulting to NEEDS_LLM", exc)
            return ClassifierResult(
                classes=[ClassificationType.NEEDS_LLM],
                confidence=0.0,
                reasoning=f"Classifier failed: {exc}",
            )
