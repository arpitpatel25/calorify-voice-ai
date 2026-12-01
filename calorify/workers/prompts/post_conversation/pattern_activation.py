"""
Prompt builder for Flow 2: Pattern Activation.

Given newly stored events and candidate pattern definitions,
evaluates which patterns have their trigger conditions met.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from calorify.app.conversation.schema import EventStorageResult
from calorify.app.patterns.schema import Pattern


# ---------------------------------------------------------------------------
# LLM Response Model
# ---------------------------------------------------------------------------


class PatternTriggerMatch(BaseModel):
    """Evaluation result for a single candidate pattern."""

    pattern_id: str = Field(description="The pattern_id being evaluated")
    triggered: bool = Field(description="Whether the trigger condition was met")
    triggering_event_ids: list[str] = Field(
        default_factory=list,
        description="Event IDs that satisfied the trigger",
    )
    reasoning: str = Field(description="Why the trigger was or was not met")


class PatternActivationLLMResponse(BaseModel):
    """Response from the pattern activation LLM call."""

    activations: list[PatternTriggerMatch] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are part of a health and fitness coaching system that discovers and "
    "tracks behavioral patterns in users' lives. A pattern is a recurring "
    "relationship between events — for example, late dinners leading to poor "
    "sleep, or high training volume without recovery leading to decreased "
    "performance.\n\n"
    "Patterns go through a lifecycle: they are first discovered from historical "
    "data, then activated when we detect a trigger event happening in real-time, "
    "then tracked over days to see if the expected outcome occurs. Your job is "
    "the activation step."
)


def format_events_for_prompt(
    event_result: EventStorageResult,
    db: object,
) -> str:
    """Format newly stored events into a readable summary for the LLM.

    Fetches the actual event documents and formats them with key details
    so the LLM can evaluate trigger conditions (e.g., meal time, caffeine time).
    """
    import json
    from bson import ObjectId as _ObjId

    if not event_result.event_ids:
        return "(no events)"

    lines = []

    # Map module names to collection names
    _MODULE_COLLECTIONS = {
        "nutrition": "CalorieEvent",
        "sleep": "SleepEvent",
        "training": "TrainingEvent",
        "caffeine": "CaffeineEvent",
        "alcohol": "AlcoholEvent",
        "supplements": "SupplementEvent",
        "energy": "EnergyEvent",
        "mental_state": "MentalStateEvent",
        "recovery": "RecoveryCheckin",
        "injury": "InjuryEvent",
        "illness": "IllnessEvent",
        "body_composition": "BodyCompositionEvent",
        "competition": "CompetitionEvent",
        "contextual": "ContextualEvent",
        "hunger_satiety": "HungerSatietyEvent",
        "menstrual_cycle": "MenstrualCycleEvent",
    }

    for module_name in event_result.modules_with_events:
        collection_name = _MODULE_COLLECTIONS.get(module_name, f"{module_name}Event")
        try:
            # Fetch events for this module
            oids = [_ObjId(eid) for eid in event_result.event_ids]
            docs = list(db[collection_name].find({
                "_id": {"$in": oids},
            }))

            for doc in docs:
                # Build a concise summary of key fields
                event_id = str(doc.get("_id", ""))
                event_date = doc.get("event_date", "unknown")
                summary_parts = [f"[{module_name}] id={event_id}, date={event_date}"]

                # Module-specific key fields
                if module_name == "nutrition":
                    meal_type = doc.get("meal_type", "")
                    meal_time = doc.get("meal_time", "")
                    meal_desc = doc.get("meal_description", "")
                    foods = doc.get("foods", [])
                    food_names = [f.get("food_name", "") for f in foods if isinstance(f, dict)]
                    summary_parts.append(f"meal_type={meal_type}, time={meal_time}, foods={food_names}")
                    if doc.get("total_calories"):
                        summary_parts.append(f"calories={doc['total_calories']}")
                elif module_name == "sleep":
                    summary_parts.append(f"duration={doc.get('duration_hours')}h, quality={doc.get('sleep_quality')}")
                elif module_name == "caffeine":
                    summary_parts.append(f"source={doc.get('source')}, time={doc.get('time_consumed')}")
                elif module_name == "energy":
                    summary_parts.append(f"level={doc.get('energy_level')}/10")
                elif module_name == "training":
                    summary_parts.append(f"type={doc.get('training_type')}, duration={doc.get('duration_minutes')}min")
                elif module_name == "alcohol":
                    summary_parts.append(f"drinks={doc.get('total_standard_drinks')}")

                lines.append("- " + ", ".join(summary_parts))
        except Exception:
            lines.append(f"- [{module_name}] (could not fetch details)")

    return "\n".join(lines)


def format_candidate_patterns(candidates: list[Pattern]) -> str:
    """Format candidate patterns for the LLM prompt."""
    if not candidates:
        return "(no candidate patterns)"

    sections = []
    for p in candidates:
        parts = [
            f'Pattern: "{p.pattern_id}"',
            f"Type: {p.pattern_type.value}",
            f"Name: {p.pattern_name}",
            f"Description: {p.pattern_description}",
            f"Modules: {', '.join(p.modules_involved)}",
        ]

        # Type-specific trigger details
        if p.simple_direct_data:
            parts.append(f"Trigger: {p.simple_direct_data.trigger_condition}")
            parts.append(f"Expected outcome: {p.simple_direct_data.expected_outcome}")
            parts.append(f"Typical delay: {p.simple_direct_data.typical_delay}")
        elif p.multi_day_sequence_data:
            steps = p.multi_day_sequence_data.sequence_steps
            if steps:
                trigger_step = next((s for s in steps if s.is_trigger), steps[0])
                parts.append(f"Trigger (first step): {trigger_step.expected_event}")
                parts.append(f"Total days: {p.multi_day_sequence_data.total_days}")
        elif p.cyclical_data:
            parts.append(f"Cycle type: {p.cyclical_data.cycle_type}")
            parts.append(f"Phase: {p.cyclical_data.phase_or_period}")
            parts.append(f"Expected: {p.cyclical_data.expected_pattern}")
        elif p.long_term_trend_data:
            parts.append(f"Metric: {p.long_term_trend_data.metric}")
            parts.append(f"Direction: {p.long_term_trend_data.direction}")

        sections.append("\n".join(parts))

    return "\n\n".join(sections)


def build_pattern_activation_prompt(
    event_summary: str,
    candidates: list[Pattern],
    today: datetime,
    user_timezone: str,
) -> tuple[list[dict], type]:
    """Build the messages and response model for pattern activation.

    Args:
        event_summary: Formatted string of newly stored events.
        candidates: Pre-filtered candidate pattern definitions.
        today: Today's date in UTC.
        user_timezone: User's timezone string.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    candidates_text = format_candidate_patterns(candidates)

    user_prompt = f"""NEWLY LOGGED EVENTS:
{event_summary}

TODAY'S DATE: {today.strftime('%Y-%m-%d')}
USER TIMEZONE: {user_timezone}

CANDIDATE PATTERNS TO EVALUATE:
{candidates_text}

INSTRUCTIONS:
For each candidate pattern above, evaluate whether the newly logged events
satisfy the trigger condition. Return your evaluation for EACH pattern.

What 'trigger met' means:
- For simple_direct: The trigger event occurred (e.g., 'dinner after 9pm' —
  check if a nutrition event has a late meal time)
- For multi_day_sequence: The first step in the sequence occurred (e.g.,
  'alcohol consumption' — check if an alcohol event was logged)
- For cyclical: The relevant phase or time period has begun
- For long_term_trend: A data point continues or reverses the trend

Be precise — match the trigger condition against the actual event data.
'Dinner at 8:30pm' does NOT trigger 'dinner after 9pm'.
Context matters: a light snack is not a dinner. A recovery walk is not
a high-intensity session.

If you are unsure whether the trigger condition is met, set triggered=false.
It is better to miss an activation than to create a false one."""

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    return messages, PatternActivationLLMResponse
