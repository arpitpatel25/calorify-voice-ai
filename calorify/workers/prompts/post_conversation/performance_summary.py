"""
Prompt builder for post-workout Performance Summary generation.

After a workout conversation, generates a contextual summary that captures:
1. What the user DID (factual — exercises, volume, duration, RPE)
2. How it COMPARED to their usual (relative — vs template/recent sessions)
3. WHY it was what it was (contextual — sleep, energy, user comments, intent)

The summary is stored on the Conversation document as `performance_summary`
and consumed by:
- Recovery Engine (fingerprint learning, historical parallels)
- Workout View (enrichment beyond raw sets/reps)
- Pattern Engine (training performance correlations)
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Structured Output Model
# ---------------------------------------------------------------------------


class PerformanceSummaryResponse(BaseModel):
    """LLM response for post-workout performance summary."""

    summary: str = Field(
        description=(
            "3-5 sentence contextual summary of the workout session. "
            "Must include: what was done (exercises, volume), how it "
            "compared to the user's recent similar sessions, what "
            "contextual factors affected it (sleep, energy, soreness), "
            "and whether the session was intentionally light or "
            "performance was limited by fatigue/recovery state. "
            "Be specific — reference actual numbers and the user's "
            "own words where available."
        ),
    )
    session_quality: str = Field(
        description=(
            "One of: 'strong' (above recent baseline), 'normal' "
            "(at baseline), 'below_normal' (below baseline but not "
            "intentional), 'intentional_light' (user chose to go easy), "
            "'insufficient_data' (can't determine)."
        ),
    )
    volume_vs_baseline: Optional[str] = Field(
        None,
        description=(
            "How today's volume compared to recent similar sessions. "
            "Example: '+12% above last 3 push days' or '-20% below usual' "
            "or 'no comparison available (first session of this type)'."
        ),
    )
    key_observation: str = Field(
        description=(
            "The single most important takeaway from this session for "
            "recovery and future planning. One sentence. Example: "
            "'RPE was higher than usual for the same weight — possible "
            "accumulated fatigue.' or 'New PR on bench — progressive "
            "overload working.'"
        ),
    )
    limiting_factors: list[str] = Field(
        default_factory=list,
        description=(
            "Factors that may have limited performance. Examples: "
            "'poor sleep (5.5h)', 'low energy (4/10)', 'shoulder soreness'. "
            "Empty list if no limiting factors detected."
        ),
    )
    was_intentional_light: bool = Field(
        default=False,
        description=(
            "True if the user explicitly indicated this was a planned "
            "easy/deload session, NOT a performance issue."
        ),
    )


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are the workout performance analyst for CalorifyAI. After each "
    "workout, you generate a concise summary that captures what happened, "
    "how it compared to the user's recent history, and what contextual "
    "factors influenced the session.\n\n"
    "Rules:\n"
    "- Be factual and specific — reference actual numbers, exercises, "
    "and the user's own words.\n"
    "- Compare to their recent similar sessions, not generic standards.\n"
    "- Distinguish between 'performance was limited' and 'user chose to "
    "go light' — this distinction is critical for recovery assessment.\n"
    "- If the user said something about how they felt, include it.\n"
    "- If data is insufficient for comparison, say so — don't guess.\n"
    "- Keep the summary to 3-5 sentences. Lead with the most important "
    "observation."
)


def build_performance_summary_prompt(
    today_training_events: list[dict[str, Any]],
    historical_similar_sessions: list[dict[str, Any]],
    pre_workout_context: dict[str, Any],
    user_comments_during_workout: list[str],
    workout_state_text: Optional[str],
    training_templates: Optional[dict[str, Any]],
) -> tuple[list[dict], type]:
    """Build the prompt for generating a workout performance summary.

    Args:
        today_training_events: TrainingEvent(s) extracted from today's workout.
        historical_similar_sessions: Last 3-5 similar sessions for comparison.
        pre_workout_context: Sleep, energy, soreness from this morning.
        user_comments_during_workout: Things the user said about how they felt.
        workout_state_text: The workout state text (for workout mode sessions).
        training_templates: The user's training templates (usual workouts).

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    user_parts = []

    user_parts.append(
        "TASK: Generate a performance summary for today's workout session."
    )

    # Today's workout data
    user_parts.append(
        f"\n{'='*55}\nTODAY'S WORKOUT\n{'='*55}\n"
    )
    if workout_state_text:
        user_parts.append(f"Workout State:\n{workout_state_text}")
    elif today_training_events:
        for event in today_training_events:
            cleaned = _clean_event(event)
            user_parts.append(json.dumps(cleaned, default=str, ensure_ascii=False))
    else:
        user_parts.append("(no training events extracted)")

    # Historical comparison
    user_parts.append(
        f"\n{'='*55}\nRECENT SIMILAR SESSIONS (for comparison)\n{'='*55}\n"
    )
    if historical_similar_sessions:
        for i, session in enumerate(historical_similar_sessions[:5]):
            cleaned = _clean_event(session)
            date = session.get("event_date", "?")
            if isinstance(date, datetime):
                date = date.strftime("%Y-%m-%d")
            user_parts.append(f"\nSession {i+1} ({date}):")
            user_parts.append(json.dumps(cleaned, default=str, ensure_ascii=False))
    else:
        user_parts.append(
            "(no similar sessions found — this may be the user's first "
            "session of this type or they haven't trained recently)"
        )

    # Training template
    if training_templates:
        user_parts.append(
            f"\n{'='*55}\nUSER'S TRAINING TEMPLATE (what they usually do)\n{'='*55}\n"
        )
        user_parts.append(json.dumps(training_templates, default=str, ensure_ascii=False)[:500])

    # Pre-workout context
    user_parts.append(
        f"\n{'='*55}\nPRE-WORKOUT CONTEXT (how the user felt going in)\n{'='*55}\n"
    )
    sleep = pre_workout_context.get("sleep", {})
    energy = pre_workout_context.get("energy")
    soreness = pre_workout_context.get("soreness")
    stress = pre_workout_context.get("stress")

    if sleep:
        user_parts.append(
            f"Sleep last night: {sleep.get('duration', 'N/A')}h, "
            f"quality {sleep.get('quality', 'N/A')}"
        )
    else:
        user_parts.append("Sleep: not logged")

    if energy:
        user_parts.append(f"Energy level: {energy}")
    if soreness:
        user_parts.append(f"Soreness: {soreness}")
    if stress:
        user_parts.append(f"Stress: {stress}")

    if not any([sleep, energy, soreness, stress]):
        user_parts.append("(no pre-workout context available)")

    # User comments during workout
    user_parts.append(
        f"\n{'='*55}\nUSER COMMENTS DURING WORKOUT\n{'='*55}\n"
    )
    if user_comments_during_workout:
        for comment in user_comments_during_workout:
            user_parts.append(f'- "{comment}"')
    else:
        user_parts.append("(user did not comment on how they felt)")

    # Instructions
    user_parts.append(
        f"\n{'='*55}\nINSTRUCTIONS\n{'='*55}\n"
    )
    user_parts.append("""
Generate a performance summary considering:

1. WHAT HAPPENED: Summarize the session — exercises, total volume,
   duration, RPE. Be specific.

2. HOW IT COMPARED: Compare to the recent similar sessions above.
   Was volume higher, lower, or similar? Was RPE different for the
   same loads? Were any exercises added, dropped, or modified?
   If no comparison data exists, say so.

3. CONTEXTUAL FACTORS: What influenced this session? Poor sleep?
   Low energy? Soreness? Stress? Did the user mention feeling
   strong or struggling? Was this an intentional easy day?

4. THE KEY DISTINCTION: Was any performance drop caused by:
   (a) Recovery/fatigue (not intentional — body limited performance)
   (b) Intentional choice (deload, easy day, trying something new)
   (c) External factor (time constraint, equipment unavailable)
   This distinction is CRITICAL — it directly affects recovery assessment.

5. SESSION QUALITY: Rate as strong / normal / below_normal /
   intentional_light / insufficient_data.

6. KEY OBSERVATION: One sentence — the most important takeaway for
   recovery planning and future sessions.""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, PerformanceSummaryResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_STRIP_FIELDS = {
    "_id", "user_id", "conversation_id", "module", "source",
    "created_at", "updated_at", "version", "deleted", "processed",
    "logged_via", "timestamp",
}


def _clean_event(event: dict[str, Any]) -> dict[str, Any]:
    """Strip internal fields from an event for LLM consumption."""
    return {
        k: (v.isoformat() if isinstance(v, datetime) else v)
        for k, v in event.items()
        if k not in _STRIP_FIELDS
    }
