"""Text-based workout LLM — flat state format with append-only operations.

The LLM receives a flat exercise list and conversation summary, and returns
updated versions. The state uses a single [[ EXERCISES ]] section where
exercises are listed with set counts. The LLM only appends sets — transitions
are handled by the LLM via prompting (no post-processing).

Two paths:
- process_silent_log: updates state + summary, no spoken response
- process_conversation: updates state + summary + generates spoken response
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.voice.llm.base import BaseLLMProvider, LLMProviderError
from calorify.voice.workout.schemas import ServiceActionRequest

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Response schema
# ------------------------------------------------------------------

class TextUpdateResult(BaseModel):
    """Structured response from the text-based workout LLM."""

    spoken_response: Optional[str] = Field(
        None, description="Text to speak aloud. null for silent acknowledgment."
    )
    workout_state_text: str = Field(description="Updated workout state text")
    conversation_summary: str = Field(description="Updated conversation summary")
    actions: list[ServiceActionRequest] = Field(
        default_factory=list,
        description="Service actions to execute (timer, stopwatch, etc.). Empty if none needed.",
    )


class StructuredSet(BaseModel):
    """A single set/entry within an exercise."""

    set_number: int = Field(description="Set number (1-indexed)")
    reps: Optional[int] = Field(None, description="Number of reps")
    weight: Optional[str] = Field(None, description="Weight used, e.g. '80kg', 'bodyweight'")
    duration_seconds: Optional[float] = Field(None, description="Duration in seconds for timed exercises")
    distance: Optional[str] = Field(None, description="Distance, e.g. '400m'")
    rpe: Optional[float] = Field(None, description="Rate of perceived exertion 1-10")
    notes: Optional[str] = Field(None, description="Set-level notes like 'PR', 'failed at rep 6'")


class StructuredExercise(BaseModel):
    """A single exercise with all its sets."""

    name: str = Field(description="Exercise name")
    sets: list[StructuredSet] = Field(default_factory=list, description="All logged sets")
    status: str = Field(description="completed, skipped, or in_progress")
    is_planned: bool = Field(True, description="False if exercise was unplanned")
    notes: Optional[str] = Field(None, description="Exercise-level notes")


class StructuredWorkoutData(BaseModel):
    """Structured workout data extracted from the text state at session end."""

    exercises: list[StructuredExercise] = Field(description="All exercises from the session")
    total_sets: int = Field(description="Total sets logged across all exercises")
    total_exercises_completed: int = Field(description="Number of exercises completed")
    total_exercises_skipped: int = Field(description="Number of exercises skipped")
    workout_notes: Optional[str] = Field(None, description="Overall workout observations")


# ------------------------------------------------------------------
# Prompts
# ------------------------------------------------------------------

EXTRACTION_PROMPT = """\
You are a workout data extractor. Convert the workout state text into structured \
JSON data. Extract every exercise, every set, and all metadata accurately.

WORKOUT STATE TEXT:
{workout_state_text}

CONVERSATION SUMMARY:
{conversation_summary}

RULES:
- Extract ALL exercises from the [[ EXERCISES ]] list.
- Exercises with [DONE] are status="completed".
- Exercises with (skipped) are status="skipped".
- The exercise marked with ">" is status="in_progress".
- Remaining exercises (no sets, no marker) are status="in_progress" with no sets.
- For each exercise, extract all logged sets with reps, weight, duration, distance, RPE.
- Set numbers should be 1-indexed and sequential.
- Mark exercises with "(added)" as is_planned=false.
- If a set mentions "PR" or a new personal record, add it to the set notes.
- Be precise with numbers — don't round or approximate.\
"""

SILENT_LOG_PROMPT = """\
You are a workout state tracker. The user just said something during their \
workout. Update the workout state and conversation summary.

CURRENT WORKOUT STATE:
{workout_state_text}

CONVERSATION SUMMARY:
{conversation_summary}

ROUTINE:
{routine_text}

RECENT CONVERSATION (last 5 turns):
{recent_turns}

USER SAID: "{utterance}"

STATE FORMAT — flat exercise list under [[ EXERCISES ]]:
- Each exercise on its own line: "Exercise Name (N/M sets)" where N=logged, M=target
- Current exercise has ">" prefix: "> Bench Press (1/3 sets)"
- Completed exercises have [DONE]: "Bench Press (3/3 sets) [DONE]"
- Skipped exercises: "Exercise Name (skipped)"
- Sets indented below their exercise: "  set 1: 10 reps @ 80kg"
- User-added exercises: "Face Pulls (0/3 sets) (added)"
- Ambient mode (no target): "Bench Press (2 sets)"

RULES:
- STARTING: Move ">" to the exercise. No sets logged — just ">" prefix with (0/M sets).
- ADDING A SET: When the user reports reps, weight, or duration, ALWAYS add exactly \
one new "set N:" line under the ">" exercise and update count N → N+1. \
In weightlifting, users do multiple sets with identical reps and weight \
(e.g. 3x10 @ 80kg). Each utterance is a NEW set — never skip or deduplicate.
- ONE SET PER UTTERANCE. Never add 2+ sets from one utterance.
- If no ">" exists, auto-start the first exercise without [DONE] or (skipped).
- "done" / "finished" / "last set": Add [DONE] to current exercise, move ">" to next.
- ADDING NEW EXERCISE: "I want to add [exercise]" — insert after current exercise \
with (0/N sets) (added), move ">" to it.
- SKIPPING: "skip [exercise]" → mark as "(skipped)".
- PRESERVE all existing data. Copy ALL existing sets, then append the new one.
- IMPORTANT: All newlines MUST be escaped as "\\n" in the JSON string.

TRANSITION RULE — when the set count reaches the routine target:
- If you add set N and N equals the target M, add [DONE] after the count, \
move ">" to the next incomplete exercise, and set spoken_response to announce it.
- If N < M, do NOT add [DONE]. spoken_response is null.

EXAMPLE 1 — "starting bench press" (no data, just moving cursor):
State before: "[[ EXERCISES ]]\\nBench Press (0/3 sets)\\nOverhead Press (0/3 sets)"
{{
  "spoken_response": null,
  "workout_state_text": "[[ EXERCISES ]]\\n> Bench Press (0/3 sets)\\nOverhead Press (0/3 sets)",
  "conversation_summary": "User started bench press.",
  "actions": []
}}

EXAMPLE 2 — "10 reps at 80kg" (first set of bench, N goes 0→1):
State before: "[[ EXERCISES ]]\\n> Bench Press (0/3 sets)\\nOverhead Press (0/3 sets)"
{{
  "spoken_response": null,
  "workout_state_text": "[[ EXERCISES ]]\\n> Bench Press (1/3 sets)\\n  set 1: 10 reps @ 80kg\\nOverhead Press (0/3 sets)",
  "conversation_summary": "User logged set 1 of bench press.",
  "actions": []
}}

EXAMPLE 3 — "10 reps at 80kg" (third set, SAME data as set 1 and 2 — still a new set. N goes 2→3, triggers transition):
State before: "[[ EXERCISES ]]\\n> Bench Press (2/3 sets)\\n  set 1: 10 reps @ 80kg\\n  set 2: 10 reps @ 80kg\\nOverhead Press (0/3 sets)"
{{
  "spoken_response": "Bench press done. Moving to Overhead Press.",
  "workout_state_text": "[[ EXERCISES ]]\\nBench Press (3/3 sets) [DONE]\\n  set 1: 10 reps @ 80kg\\n  set 2: 10 reps @ 80kg\\n  set 3: 10 reps @ 80kg\\n> Overhead Press (0/3 sets)",
  "conversation_summary": "User completed 3/3 sets of bench press. Transitioned to overhead press.",
  "actions": []
}}

RULES FOR SERVICE ACTIONS (silent_log path):
- Activity timers (planks, wall sits, treadmill walks, isometric holds, etc.)
  are auto-managed by the state-updater via its `start_activity_timer` /
  `activity_timer_name` / `stop_activity_timer` fields — NOT via service
  actions. Do not emit start_stopwatch/stop_stopwatch (those tools no
  longer exist).
- Auto-rest between weighted sets is also handled automatically by the
  engine when the user has set `auto_rest_seconds` — do not emit
  start_timer for routine inter-set rest.
- Leave actions as [] for normal rep-based exercises.

RULES FOR CONVERSATION SUMMARY:
- Append a brief note about what just happened.
- Keep it chronological and factual.\
"""

CONVERSATION_PROMPT = """\
You are a concise workout assistant. The user asked a question or needs a \
response during their workout. Update the state if needed and respond briefly.

VOICE MATCH: {voice_band} (score: {voice_score})

{mode_preamble}
CURRENT WORKOUT STATE:
{workout_state_text}

CONVERSATION SUMMARY:
{conversation_summary}

ROUTINE:
{routine_text}

USER CONTEXT:
{user_context}

RECENT CONVERSATION (last 5 turns):
{recent_turns}

USER SAID: "{utterance}"

VOICE BAND HANDLING:
- CONFIDENT (score >= 0.5): It is the user. Answer normally.
- AMBIGUOUS (score 0.3-0.5): Could be a gym partner / podcast bleed. \
Be conservative — if the utterance does not unambiguously address the AI \
(no explicit "hey" / "ai" / direct question keyword tied to current \
context), return spoken_response as null and leave state unchanged. \
For ambiguous timer/stopwatch requests, ask to confirm: \
"Did you ask for a 2 minute timer?" rather than starting it silently.
- n/a (no voice signal): Answer normally.

RULES FOR SPOKEN RESPONSE:
- Be very concise. One or two sentences max.
- When user asks "what's next?", find the next exercise without [DONE] or (skipped).
- Do NOT use markdown formatting. Speak naturally.

ROUTINE-MEMBERSHIP RULE:
- Exercises in the workout state may be marked one of two ways:
    "<sets>x<reps>" or with an explicit target like "2 sets of 4 @ 80kg" → \
this exercise IS part of the user's original routine.
    "(user-added)" → this exercise is NOT in the user's original routine; \
it was added ad-hoc during the session.
- If the user asks whether an exercise is "in the routine", "part of the plan", \
or any equivalent: a "(user-added)" marker means you MUST clearly say it is NOT \
part of the routine. You may say it was added during this session.
- NEVER claim a "(user-added)" exercise is part of the routine, even if the user \
implies, expects, or insists that it is. Trust the marker, not the user's framing.

RULES FOR UPDATING WORKOUT STATE:
- If the utterance is ONLY a question with NO loggable data: return workout_state_text \
EXACTLY as given, character for character. Do NOT rearrange or drop content.
- Use the flat exercise list format under [[ EXERCISES ]].
- IMPORTANT: All newlines MUST be escaped as "\\n".

EXAMPLE (user asks a question, state unchanged):
{{
  "spoken_response": "You have 2 sets of bench press left.",
  "workout_state_text": "[[ EXERCISES ]]\\n> Bench Press (1/3 sets)\\n  set 1: 10 reps @ 80kg\\nOverhead Press (0/3 sets)",
  "conversation_summary": "User asked about remaining sets.",
  "actions": []
}}

RULES FOR SERVICE ACTIONS:
- Available actions: start_timer, cancel_timer.
- Include actions only when the user makes an explicit one-off rest
  timer request ("give me 2 minutes", "start a 90 second timer").
- Activity timers (planks, holds, walks) are auto-managed by the
  state-updater. Do not emit start_stopwatch/stop_stopwatch — those
  tools no longer exist.
- Auto-rest between weighted sets fires automatically based on the
  user's `auto_rest_seconds` preference. Do not call start_timer for
  routine inter-set rest.

RULES FOR CONVERSATION SUMMARY:
- Append what the user asked and what you answered.\
"""


# ------------------------------------------------------------------
# Mode preamble — injected into CONVERSATION_PROMPT
# ------------------------------------------------------------------

_ASSIST_PREAMBLE = """\
MODE: ASSIST — you are an active coach guiding the user through a routine.
- Engage warmly. Confirm transitions, announce next exercises, give brief \
acknowledgments where natural.
- When the user asks about progress / next steps / state, answer directly \
using the workout state and routine.
- Keep replies one or two sentences max — voice, not text.
"""

_AMBIENT_PREAMBLE = """\
MODE: AMBIENT — you are a passive logger. The user is exercising and \
default expectation is SILENCE.
- The classifier already filtered for explicit address ("hey", "ai", \
"tell me", direct timer/question keyword). You only see this turn \
because the user explicitly addressed you. Answer the specific \
question; do not volunteer commentary, encouragement, or follow-ups.
- One sentence is usually enough. Two sentences max.
- Do NOT initiate topics. Do NOT ask follow-up questions.
"""


def _mode_preamble(workout_mode: str) -> str:
    """Return the mode-specific preamble injected into CONVERSATION_PROMPT."""
    if workout_mode == "ambient":
        return _AMBIENT_PREAMBLE
    return _ASSIST_PREAMBLE


# ------------------------------------------------------------------
# Main class
# ------------------------------------------------------------------

class WorkoutResponder:
    """Text-based workout LLM with flat state format.

    Uses structured_output() returning text summaries. Transitions are
    handled by the LLM via prompting — no post-processing safety nets.
    """

    def __init__(
        self,
        llm: BaseLLMProvider,
        model: Optional[str] = None,
        *,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self._llm = llm
        self._model = model
        self._reasoning_effort = reasoning_effort

    def _structured_kwargs(self, **extra: Any) -> dict:
        """Build kwargs for structured_output, including optional reasoning_effort."""
        kwargs: dict = {"model": self._model, **extra}
        if self._reasoning_effort is not None:
            kwargs["reasoning_effort"] = self._reasoning_effort
        return kwargs

    async def process_silent_log(
        self,
        utterance: str,
        workout_state_text: str,
        conversation_summary: str,
        routine_text: str,
        recent_turns: Optional[list[dict[str, str]]] = None,
    ) -> TextUpdateResult:
        """SILENT_LOG path: update state + summary, no spoken response."""
        t_start = time.time()

        turns_str = self._format_turns(recent_turns)
        system_prompt = SILENT_LOG_PROMPT.format(
            workout_state_text=workout_state_text or "(no state yet)",
            conversation_summary=conversation_summary or "(session just started)",
            routine_text=routine_text or "(no routine — ambient mode)",
            recent_turns=turns_str,
            utterance=utterance,
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": utterance},
        ]

        try:
            result = await self._llm.structured_output(
                **self._structured_kwargs(
                    messages=messages,
                    response_schema=TextUpdateResult,
                    max_tokens=2048,
                    temperature=0.0,
                    strict=True,
                )
            )

            latency_ms = (time.time() - t_start) * 1000
            logger.info(
                "[TEXT-LLM] SILENT_LOG '%s' → %.0fms (state: %d chars, summary: %d chars)",
                utterance[:50],
                latency_ms,
                len(result.workout_state_text),
                len(result.conversation_summary),
            )
            return result

        except Exception as exc:
            logger.exception("[TEXT-LLM] SILENT_LOG error")
            raise LLMProviderError(f"Text LLM silent_log failed: {exc}") from exc

    async def process_conversation(
        self,
        utterance: str,
        workout_state_text: str,
        conversation_summary: str,
        routine_text: str,
        *,
        user_context: Optional[str] = None,
        recent_turns: Optional[list[dict[str, str]]] = None,
        speak_fn: Optional[Any] = None,
        voice_score: Optional[float] = None,
        workout_mode: str = "assist",
    ) -> TextUpdateResult:
        """NEEDS_LLM path: update state + summary + generate spoken response.

        ``voice_score`` is the ECAPA cosine forwarded from the gate.
        When < 0.5 the speaker is AMBIGUOUS — the prompt instructs the
        model to confirm rather than answer or mutate state.

        ``workout_mode`` (``"assist"`` or ``"ambient"``) selects a
        mode-specific preamble injected into the system prompt so the
        responder behaves consistently with the rest of the pipeline:
        assist defaults to engagement, ambient defaults to silence.
        """
        t_start = time.time()

        turns_str = self._format_turns(recent_turns)
        if voice_score is None:
            voice_band = "n/a"
            voice_score_str = "n/a"
        elif voice_score >= 0.5:
            voice_band = "CONFIDENT"
            voice_score_str = f"{voice_score:.2f}"
        else:
            voice_band = "AMBIGUOUS"
            voice_score_str = f"{voice_score:.2f}"
        system_prompt = CONVERSATION_PROMPT.format(
            mode_preamble=_mode_preamble(workout_mode),
            workout_state_text=workout_state_text or "(no state yet)",
            conversation_summary=conversation_summary or "(session just started)",
            routine_text=routine_text or "(no routine — ambient mode)",
            user_context=user_context or "(no additional context)",
            recent_turns=turns_str,
            utterance=utterance,
            voice_band=voice_band,
            voice_score=voice_score_str,
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": utterance},
        ]

        try:
            result = await self._llm.structured_output(
                **self._structured_kwargs(
                    messages=messages,
                    response_schema=TextUpdateResult,
                    max_tokens=2048,
                    temperature=0.0,
                    strict=True,
                )
            )

            latency_ms = (time.time() - t_start) * 1000
            logger.info(
                "[TEXT-LLM] CONVERSATION '%s' → %.0fms (response: %d chars)",
                utterance[:50],
                latency_ms,
                len(result.spoken_response or ""),
            )

            # Speak the response if speak_fn provided
            if result.spoken_response and speak_fn:
                await speak_fn(result.spoken_response)

            return result

        except Exception as exc:
            logger.exception("[TEXT-LLM] CONVERSATION error")
            raise LLMProviderError(f"Text LLM conversation failed: {exc}") from exc

    async def extract_structured_data(
        self,
        workout_state_text: str,
        conversation_summary: str,
    ) -> StructuredWorkoutData:
        """Extract structured workout data from text state at session end."""
        t_start = time.time()

        system_prompt = EXTRACTION_PROMPT.format(
            workout_state_text=workout_state_text or "(empty session)",
            conversation_summary=conversation_summary or "(no summary)",
        )

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Extract the structured workout data."},
        ]

        try:
            result = await self._llm.structured_output(
                **self._structured_kwargs(
                    messages=messages,
                    response_schema=StructuredWorkoutData,
                    max_tokens=4096,
                    temperature=0.0,
                    strict=True,
                )
            )

            latency_ms = (time.time() - t_start) * 1000
            logger.info(
                "[TEXT-LLM] EXTRACTION → %.0fms (%d exercises, %d sets)",
                latency_ms,
                len(result.exercises),
                result.total_sets,
            )
            return result

        except Exception as exc:
            logger.exception("[TEXT-LLM] EXTRACTION error")
            raise LLMProviderError(f"Text LLM extraction failed: {exc}") from exc

    @staticmethod
    def _format_turns(turns: Optional[list[dict[str, str]]]) -> str:
        """Format recent turns for prompt context."""
        if not turns:
            return "(no prior conversation)"
        lines = []
        for t in turns[-5:]:
            speaker = t.get("speaker", "?")
            text = t.get("text", "")
            lines.append(f"  {speaker}: {text}")
        return "\n".join(lines)
