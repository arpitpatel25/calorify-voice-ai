"""
Competition module question generation.

Checks for recent or upcoming competitions. Inactive if user
has never logged a competition and has no competition baseline.
"""

from __future__ import annotations

from typing import Any, Optional

from calorify.voice.question_engine.question_intents import (
    IntentFraming,
    IntentSource,
    PriorityTier,
    QuestionIntent,
)


def check_competition_gaps(
    memory: Optional[Any],
    recent_events: list[dict[str, Any]],
    shared_ctx: Any,
) -> list[QuestionIntent]:
    """Check for competition event gaps. Receives last 3 days of events."""
    intents: list[QuestionIntent] = []

    has_baseline = (
        memory
        and hasattr(memory, "baselines")
        and hasattr(memory.baselines, "competition_frequency")
        and memory.baselines.competition_frequency
    )

    if not has_baseline and not recent_events:
        return []

    # Check recent competition events (last 3 days) for missing result data
    for evt in recent_events:
        result = evt.get("result") or evt.get("placement") or evt.get("finish_time")
        if result is None:
            event_name = evt.get("competition_name") or evt.get("event_name") or "competition"
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="competition",
                data_needed="competition_result",
                reason=f"Recent competition ({event_name}) has missing result data",
                priority_tier=PriorityTier.MEDIUM,
                framing=IntentFraming.FOLLOW_UP,
                context={"competition_name": event_name},
            ))
            break  # Only ask about one at a time

    # Check memory notes for upcoming competitions
    if memory:
        notes = getattr(memory, "memory_notes", "") or ""
        notes_lower = notes.lower()
        upcoming_keywords = ["upcoming", "next race", "next competition", "next match",
                             "next event", "race coming", "competition coming",
                             "preparing for", "training for"]
        if any(kw in notes_lower for kw in upcoming_keywords):
            intents.append(QuestionIntent(
                source=IntentSource.EVENT_GAP,
                module="competition",
                data_needed="upcoming_competition_prep",
                reason="Memory notes mention an upcoming competition",
                priority_tier=PriorityTier.MEDIUM,
                framing=IntentFraming.FOLLOW_UP,
                memory_hint=notes[:100],
            ))

    return intents
