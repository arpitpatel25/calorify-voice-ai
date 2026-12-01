"""
Prompt builder for Nightly Job 2: Pattern Outcome Evaluation.

For each expired tracking instance, sends the pattern definition and
instance tracking data to the LLM to evaluate whether the predicted
outcome occurred.

The LLM returns a structured evaluation with outcome status, validation
result, and a detailed evidence summary that gets archived on the
parent Pattern document.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Response Model (structured output)
# ---------------------------------------------------------------------------


class PatternOutcomeEvaluation(BaseModel):
    """LLM response for evaluating a pattern instance's outcome."""

    outcome_status: str = Field(
        description=(
            "Did the predicted outcome occur? "
            "'occurred' = yes, the expected outcome happened as predicted. "
            "'not_occurred' = no, the outcome did not happen. "
            "'unknown' = insufficient data to determine."
        ),
    )
    validation_result: str = Field(
        description=(
            "Final verdict for this instance. "
            "'confirmed' = pattern held true (outcome occurred as predicted). "
            "'broken' = pattern didn't hold (outcome didn't occur or was contradicted). "
            "'inconclusive' = not enough evidence to make a judgment."
        ),
    )
    evidence_summary: str = Field(
        description=(
            "Detailed summary (3-5 sentences) capturing the key details of this "
            "instance for the pattern's historical record. Include: what triggered "
            "it (specific values/times), what the outcome was (specific measurements), "
            "whether guidance was surfaced and if the user followed it, any "
            "mitigating or aggravating factors, and how notable this instance is "
            "compared to what the pattern predicts. This summary will be stored "
            "permanently on the pattern to help the system learn over time."
        ),
    )
    evaluation_reasoning: Optional[str] = Field(
        None,
        description="Brief explanation of why you reached this conclusion.",
    )


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are the pattern outcome evaluator for CalorifyAI, a health and "
    "fitness tracking system. Your job is to evaluate whether a behavioral "
    "pattern's predicted outcome actually occurred, based on the tracking "
    "data collected during the instance's active period.\n\n"
    "You must be accurate and evidence-based. Only mark an outcome as "
    "'occurred' if the daily logs clearly show the predicted effect. If "
    "data is missing or ambiguous, use 'unknown' / 'inconclusive' rather "
    "than guessing.\n\n"
    "Your evidence_summary is critical — it becomes permanent history on "
    "the pattern. Capture specific details (times, measurements, factors) "
    "that make this instance informative for future pattern guidance."
)


def build_pattern_outcome_prompt(
    pattern: dict[str, Any],
    instance: dict[str, Any],
    now: datetime,
) -> tuple[list[dict], type]:
    """Build the prompt for evaluating a single pattern instance's outcome.

    Args:
        pattern: The parent Pattern document (dict from MongoDB).
        instance: The ActivePatternInstance (dict from the active_patterns array).
        now: Current UTC datetime.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    user_parts = []

    # --- Pattern Definition ---
    user_parts.append("PATTERN DEFINITION:")
    user_parts.append(f"  Name: {pattern.get('pattern_name', 'Unknown')}")
    user_parts.append(f"  Type: {pattern.get('pattern_type', 'Unknown')}")
    user_parts.append(f"  Description: {pattern.get('pattern_description', '')}")
    user_parts.append(f"  Confidence: {pattern.get('confidence', 'observing')}")

    # Type-specific data
    type_data = _get_type_specific_data(pattern)
    if type_data:
        user_parts.append(f"\n  Type-specific details:\n{type_data}")

    # Current statistics
    stats = pattern.get("statistics", {})
    user_parts.append(
        f"\n  Current statistics: "
        f"detected={stats.get('times_detected', 0)}, "
        f"confirmed={stats.get('times_confirmed', 0)}, "
        f"broken={stats.get('times_broken', 0)}, "
        f"confirmation_rate={stats.get('confirmation_rate', 0):.0%}"
    )

    # --- Tracking Instance ---
    user_parts.append(f"\n\nTRACKING INSTANCE:")
    user_parts.append(f"  Instance ID: {instance.get('instance_id', 'Unknown')}")
    user_parts.append(f"  Triggered at: {instance.get('triggered_at', '')}")
    user_parts.append(f"  Status: {instance.get('status', 'tracking')}")

    # Relevance window
    rw = instance.get("relevance_window", {})
    if rw:
        user_parts.append(
            f"  Relevance window: {rw.get('start_date', '')} to {rw.get('end_date', '')} "
            f"({rw.get('total_days', '?')} days)"
        )

    # Daily logs
    daily_logs = instance.get("daily_logs", [])
    if daily_logs:
        user_parts.append(f"\n  Daily logs ({len(daily_logs)} entries):")
        for log in daily_logs:
            day_num = log.get("day_number", "?")
            cal_date = log.get("calendar_date", "?")
            status = log.get("day_status", "unknown")
            notes = log.get("notes", "")
            event_count = len(log.get("relevant_event_ids", []))
            user_parts.append(
                f"    Day {day_num} ({cal_date}): [{status}] "
                f"{notes if notes else '(no notes)'} "
                f"({event_count} event(s))"
            )
    else:
        user_parts.append("\n  Daily logs: (none recorded)")

    # Sequence progress (if applicable)
    seq = instance.get("sequence_progress")
    if seq:
        user_parts.append(
            f"\n  Sequence progress: "
            f"{seq.get('steps_completed', 0)}/{seq.get('steps_total', 0)} steps, "
            f"intact={seq.get('sequence_intact', True)}"
        )
        if seq.get("deviation_reason"):
            user_parts.append(f"  Deviation: {seq['deviation_reason']}")

    # Surfacing history
    surfacing = instance.get("surfacing_history", [])
    if surfacing:
        user_parts.append(f"\n  Surfacing history ({len(surfacing)} entries):")
        for surf in surfacing:
            reaction = surf.get("user_reaction", "no reaction")
            text = surf.get("text_surfaced", "")[:80]
            followed = surf.get("guidance_followed")
            user_parts.append(
                f"    {surf.get('surfaced_at', '?')}: \"{text}\" "
                f"→ reaction={reaction}, followed={followed}"
            )
    else:
        user_parts.append("\n  Surfacing: pattern was not surfaced to user during this instance")

    # Current outcome fields
    user_parts.append(f"\n  Current outcome_status: {instance.get('outcome_status', 'pending')}")
    user_parts.append(f"  Current validation_result: {instance.get('validation_result', 'pending')}")

    # --- Instructions ---
    user_parts.append("""

INSTRUCTIONS:
Evaluate this pattern instance based on the daily logs and pattern definition.

1. OUTCOME STATUS — Did the predicted outcome occur?
   - "occurred": The daily logs clearly show the expected outcome happened
     (e.g., poor sleep after late dinner, low energy after poor sleep)
   - "not_occurred": The expected outcome did NOT happen (e.g., user slept
     well despite eating late)
   - "unknown": Not enough data in the daily logs to determine

2. VALIDATION RESULT — Final verdict:
   - "confirmed": Pattern held true — outcome occurred as predicted
   - "broken": Pattern didn't hold — outcome didn't occur or was contradicted
   - "inconclusive": Cannot determine from available data

3. EVIDENCE SUMMARY — Write a detailed summary (3-5 sentences) that captures:
   - What specifically triggered the pattern (times, amounts, specifics)
   - What the actual outcome was (specific measurements if available)
   - Whether the user was warned and how they responded
   - Any notable factors (mitigating circumstances, unusual severity, etc.)
   - How informative this instance is for understanding the pattern

   This summary becomes permanent history. Make it specific and useful,
   not generic. Include actual numbers and details from the daily logs.""")

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, PatternOutcomeEvaluation


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_type_specific_data(pattern: dict[str, Any]) -> str:
    """Extract and format type-specific data from a pattern document."""
    pattern_type = pattern.get("pattern_type", "")

    if pattern_type == "simple_direct":
        data = pattern.get("simple_direct_data", {})
        if data:
            return (
                f"    Trigger: {data.get('trigger_module', '?')} — {data.get('trigger_condition', '?')}\n"
                f"    Expected outcome: {data.get('outcome_module', '?')} — {data.get('expected_outcome', '?')}\n"
                f"    Typical delay: {data.get('typical_delay', '?')}\n"
                f"    Strength: {data.get('strength', '?')}"
            )

    elif pattern_type == "multi_day_sequence":
        data = pattern.get("multi_day_sequence_data", {})
        if data:
            steps = data.get("sequence_steps", [])
            steps_text = "\n".join(
                f"      Day {s.get('day', '?')}: [{s.get('module', '?')}] "
                f"{s.get('expected_event', '?')} {'(TRIGGER)' if s.get('is_trigger') else ''}"
                for s in steps
            )
            return (
                f"    Sequence ({data.get('total_days', '?')} days):\n{steps_text}\n"
                f"    Cascade probability: {data.get('cascade_probability', 0):.0%}"
            )

    elif pattern_type == "cyclical":
        data = pattern.get("cyclical_data", {})
        if data:
            return (
                f"    Cycle type: {data.get('cycle_type', '?')}\n"
                f"    Phase: {data.get('phase_or_period', '?')}\n"
                f"    Expected: {data.get('expected_pattern', '?')}\n"
                f"    Recurrence rate: {data.get('recurrence_rate', 0):.0%}"
            )

    elif pattern_type == "long_term_trend":
        data = pattern.get("long_term_trend_data", {})
        if data:
            return (
                f"    Metric: {data.get('metric', '?')} ({data.get('module', '?')})\n"
                f"    Direction: {data.get('direction', '?')} ({data.get('rate_of_change', '?')})\n"
                f"    Values: {data.get('start_value', '?')} → {data.get('current_value', '?')}"
            )

    return ""


def build_broken_evidence_summary(instance: dict[str, Any]) -> str:
    """Generate an evidence summary for a BROKEN instance without LLM.

    For instances already marked as BROKEN by Flow 3, we don't need an LLM —
    the judgment is already made. We just build a descriptive summary from
    the existing data.
    """
    instance_id = instance.get("instance_id", "unknown")
    triggered_at = instance.get("triggered_at", "unknown")
    seq = instance.get("sequence_progress", {})
    daily_logs = instance.get("daily_logs", [])

    parts = [f"Instance {instance_id}, triggered {triggered_at}."]

    if seq:
        steps_completed = seq.get("steps_completed", 0)
        steps_total = seq.get("steps_total", 0)
        deviation = seq.get("deviation_reason", "unknown reason")
        parts.append(
            f"Sequence broken at step {steps_completed}/{steps_total}. "
            f"Reason: {deviation}."
        )
    else:
        completion_reason = instance.get("completion_reason", "sequence_broken")
        parts.append(f"Instance broken ({completion_reason}).")

    # Add daily log summaries
    if daily_logs:
        log_notes = [
            f"Day {log.get('day_number', '?')}: {log.get('notes', 'no notes')}"
            for log in daily_logs
            if log.get("notes")
        ]
        if log_notes:
            parts.append("Tracking: " + "; ".join(log_notes) + ".")

    # Surfacing info
    surfacing = instance.get("surfacing_history", [])
    if surfacing:
        reactions = [s.get("user_reaction", "none") for s in surfacing]
        parts.append(f"Pattern was surfaced {len(surfacing)} time(s), reactions: {', '.join(reactions)}.")

    parts.append("Pattern not confirmed for this instance.")

    return " ".join(parts)
