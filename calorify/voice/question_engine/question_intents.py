"""
Question intent models and merge/dedup/priority logic.

A QuestionIntent represents a structured signal -- "we need to ask
about X because of Y." Intents are produced by Phases 1-3 and merged
in Phase 4 before being sent to the LLM for natural language generation.
"""

from __future__ import annotations

import sys
import uuid
from enum import Enum, IntEnum
from typing import Any, Optional

# StrEnum was added in Python 3.11; provide a fallback for 3.9/3.10
if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    class StrEnum(str, Enum):
        pass

from pydantic import BaseModel, Field


class PriorityTier(IntEnum):
    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4


class IntentSource(StrEnum):
    EVENT_GAP = "event_gap"
    PATTERN_DATA_POINT = "pattern_data_point"
    MEMORY_FOLLOWUP = "memory_followup"
    SITUATIONAL = "situational"


class IntentFraming(StrEnum):
    CONFIRMATION = "confirmation"
    OPEN_ENDED = "open_ended"
    STATUS_CHECK = "status_check"
    FOLLOW_UP = "follow_up"


class QuestionIntent(BaseModel):
    intent_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    source: IntentSource
    module: str
    data_needed: str
    reason: str
    priority_tier: PriorityTier
    framing: IntentFraming = IntentFraming.OPEN_ENDED
    related_pattern_id: Optional[str] = None
    memory_hint: Optional[str] = None
    context: dict[str, Any] = Field(default_factory=dict)


def deduplicate_intents(intents: list[QuestionIntent]) -> list[QuestionIntent]:
    """Remove exact duplicates by (module, data_needed, source)."""
    seen: set[tuple[str, str, str]] = set()
    result: list[QuestionIntent] = []
    for intent in intents:
        key = (intent.module, intent.data_needed, intent.source)
        if key not in seen:
            seen.add(key)
            result.append(intent)
    return result


def merge_intents(intents: list[QuestionIntent]) -> list[QuestionIntent]:
    """Merge intents with same module + data_needed: keep higher priority, combine reasons."""
    groups: dict[tuple[str, str], list[QuestionIntent]] = {}
    for intent in intents:
        key = (intent.module, intent.data_needed)
        groups.setdefault(key, []).append(intent)

    result: list[QuestionIntent] = []
    for group in groups.values():
        if len(group) == 1:
            result.append(group[0])
            continue
        # Keep the one with highest priority (lowest tier value)
        group.sort(key=lambda i: i.priority_tier)
        merged = group[0].model_copy()
        # Combine reasons from all intents
        all_reasons: list[str] = []
        all_pattern_ids: set[str] = set()
        for intent in group:
            if intent.reason not in all_reasons:
                all_reasons.append(intent.reason)
            if intent.related_pattern_id:
                all_pattern_ids.add(intent.related_pattern_id)
        merged.reason = "; ".join(all_reasons)
        if all_pattern_ids:
            merged.related_pattern_id = ", ".join(sorted(all_pattern_ids))
        # Keep more specific framing
        framings = [i.framing for i in group]
        if IntentFraming.CONFIRMATION in framings:
            merged.framing = IntentFraming.CONFIRMATION
        elif IntentFraming.FOLLOW_UP in framings:
            merged.framing = IntentFraming.FOLLOW_UP
        result.append(merged)
    return result


def apply_priority_modifiers(
    intents: list[QuestionIntent], shared_ctx: Any
) -> list[QuestionIntent]:
    """Apply contextual priority rules based on shared context."""
    # Build set of modules with questions already answered today
    answered_modules: set[str] = set()
    for q in shared_ctx.call_context.questions_asked_today:
        if q.user_answered and q.related_module:
            answered_modules.add(q.related_module)

    # Build set of dismissed pattern IDs
    dismissed_pattern_ids: set[str] = set()
    for d in shared_ctx.call_context.dismissed_topics:
        if d.pattern_id:
            dismissed_pattern_ids.add(d.pattern_id)

    for intent in intents:
        # Active illness/injury -> suppress training (Tier 4), upgrade illness/injury (Tier 1)
        if shared_ctx.health_status.active_illness or shared_ctx.health_status.active_injury:
            if intent.module == "training" and intent.source == IntentSource.EVENT_GAP:
                intent.priority_tier = PriorityTier.LOW
            if intent.module in ("illness", "injury"):
                intent.priority_tier = PriorityTier.CRITICAL

        # Post-workout (<60min) -> upgrade post-workout nutrition (Tier 2)
        if (
            shared_ctx.recent_workout
            and shared_ctx.recent_workout.minutes_ago is not None
            and shared_ctx.recent_workout.minutes_ago < 60
        ):
            if intent.module == "nutrition" and "post_workout" in intent.data_needed:
                intent.priority_tier = PriorityTier.HIGH

        # No call in 2+ days -> upgrade sleep/nutrition/training to Tier 1
        if (
            shared_ctx.call_context.time_since_last
            and shared_ctx.call_context.time_since_last.days >= 2
        ):
            if intent.module in ("sleep", "nutrition", "training"):
                intent.priority_tier = PriorityTier.CRITICAL

        # 2nd/3rd call today -> downgrade already-discussed topics to Tier 4
        if shared_ctx.call_context.call_sequence > 1:
            if intent.module in shared_ctx.call_context.topics_discussed_today:
                intent.priority_tier = PriorityTier.LOW
            # Also downgrade if this specific module was already answered
            if intent.module in answered_modules:
                intent.priority_tier = PriorityTier.LOW

        # User dismissed this topic/pattern last conversation -> Tier 4
        if intent.related_pattern_id and intent.related_pattern_id in dismissed_pattern_ids:
            intent.priority_tier = PriorityTier.LOW

        # Workout mode -> upgrade pre-workout nutrition + sleep to Tier 1
        if shared_ctx.call_context.mode == "workout":
            if intent.module == "nutrition" and "pre_workout" in intent.data_needed:
                intent.priority_tier = PriorityTier.CRITICAL
            if intent.module == "sleep":
                intent.priority_tier = PriorityTier.CRITICAL

    return intents


_SOURCE_ORDER = {
    IntentSource.EVENT_GAP: 0,
    IntentSource.PATTERN_DATA_POINT: 1,
    IntentSource.MEMORY_FOLLOWUP: 2,
    IntentSource.SITUATIONAL: 3,
}


def sort_intents_by_priority(intents: list[QuestionIntent]) -> list[QuestionIntent]:
    """Sort by tier ascending, then by source order."""
    return sorted(
        intents,
        key=lambda i: (i.priority_tier, _SOURCE_ORDER.get(i.source, 99)),
    )
