"""
UI Summary Generator — creates a formatted summary from extracted events
for the post-conversation overlay widget.

Code-based (no LLM). Reads the events stored by Flow 1 and formats them
into human-readable one-liners per module.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from calorify.app.conversation.schema import (
    Conversation,
    ConversationSummary,
    ConversationSummaryItem,
    EventStorageResult,
)

logger = logging.getLogger(__name__)


def generate_ui_summary(
    conversation: Conversation,
    event_result: Optional[EventStorageResult],
    db: Any,
) -> ConversationSummary:
    """Generate the UI overlay summary from extracted events.

    Reads the actual event documents from MongoDB using event_ids
    from the EventStorageResult, then formats each into a one-liner.
    """
    from bson import ObjectId

    items: list[ConversationSummaryItem] = []
    modules: list[str] = []
    events_count = 0

    if event_result and event_result.event_ids:
        for event_id in event_result.event_ids:
            try:
                oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
                doc = _find_event_doc(db, oid, event_result.modules_with_events)
                if doc:
                    item = _format_event(doc, event_id)
                    if item:
                        items.append(item)
                        if item.module not in modules:
                            modules.append(item.module)
                        events_count += 1
            except Exception:
                logger.warning("Failed to format event %s for UI summary", event_id)

    # Workout headline
    workout_headline = None
    if conversation.mode.value == "workout":
        workout_headline = _build_workout_headline(conversation, db)

    return ConversationSummary(
        mode=conversation.mode.value,
        items=items,
        workout_headline=workout_headline,
        events_logged=events_count,
        modules_involved=modules,
        generated_at=datetime.now(timezone.utc),
    )


def _find_event_doc(db: Any, oid: Any, modules: list[str]) -> Optional[dict]:
    """Find an event document across module collections."""
    collection_map = {
        "nutrition": "CalorieEvent",
        "sleep": "SleepEvent",
        "training": "TrainingEvent",
        "supplements": "SupplementEvent",
        "caffeine": "CaffeineEvent",
        "alcohol": "AlcoholEvent",
        "recovery": "RecoveryCheckin",
        "energy": "EnergyEvent",
        "mental_state": "MentalStateEvent",
        "body_composition": "BodyCompositionEvent",
        "hunger_satiety": "HungerSatietyEvent",
        "menstrual_cycle": "MenstrualCycleEvent",
        "illness": "IllnessEvent",
        "injury": "InjuryEvent",
        "contextual": "ContextualEvent",
        "competition": "CompetitionEvent",
    }
    # Try collections for modules that had events first
    for module in modules:
        coll = collection_map.get(module)
        if coll:
            doc = db[coll].find_one({"_id": oid})
            if doc:
                doc["_module"] = module
                return doc
    # Fallback: try all collections
    for module, coll in collection_map.items():
        doc = db[coll].find_one({"_id": oid})
        if doc:
            doc["_module"] = module
            return doc
    return None


def _format_event(doc: dict, event_id: str) -> Optional[ConversationSummaryItem]:
    """Format a single event document into a summary line item."""
    module = doc.get("_module", doc.get("module", "unknown"))

    if module == "sleep":
        hours = doc.get("duration_hours") or doc.get("total_hours")
        bedtime = doc.get("bedtime")
        wake = doc.get("wake_time")
        if hours:
            time_str = ""
            if bedtime and wake:
                bed_fmt = _fmt_time(bedtime)
                wake_fmt = _fmt_time(wake)
                time_str = f" ({bed_fmt} - {wake_fmt})"
            return ConversationSummaryItem(
                module="sleep",
                text=f"{hours:.0f} hours sleep{time_str}",
                event_id=event_id,
            )
        return ConversationSummaryItem(module="sleep", text="Sleep logged", event_id=event_id)

    elif module == "nutrition":
        meal_name = doc.get("meal_name") or doc.get("meal_type") or "Meal"
        calories = doc.get("total_calories")
        protein = doc.get("total_protein_g")
        parts = [meal_name]
        if calories:
            parts.append(f"{calories:.0f} cal")
        if protein:
            parts.append(f"{protein:.0f}g protein")
        return ConversationSummaryItem(
            module="nutrition",
            text=" — ".join(parts),
            event_id=event_id,
        )

    elif module == "training":
        t_type = doc.get("training_type") or doc.get("training_name") or "Workout"
        duration = doc.get("duration_minutes")
        desc = doc.get("description") or ""
        text = desc if desc else t_type
        if duration:
            text = f"{text} ({duration:.0f} min)"
        return ConversationSummaryItem(module="training", text=text, event_id=event_id)

    elif module == "supplements":
        taken = []
        missed = []
        for s in doc.get("supplements_taken", []):
            name = s.get("supplement_name", "?")
            if s.get("taken", True):
                taken.append(name)
            else:
                missed.append(name)
        parts = []
        if taken:
            parts.append(", ".join(taken) + " taken")
        if missed:
            parts.append(", ".join(missed) + " missed")
        return ConversationSummaryItem(
            module="supplements",
            text="; ".join(parts) if parts else "Supplements logged",
            event_id=event_id,
        )

    elif module == "caffeine":
        source = doc.get("source") or doc.get("caffeine_source") or "Caffeine"
        return ConversationSummaryItem(module="caffeine", text=f"{source} logged", event_id=event_id)

    elif module == "energy":
        level = doc.get("energy_level")
        text = f"Energy level: {level}/10" if level else "Energy logged"
        return ConversationSummaryItem(module="energy", text=text, event_id=event_id)

    elif module == "recovery":
        text = "Recovery check-in logged"
        soreness = doc.get("soreness_areas")
        if soreness:
            areas = [s.get("body_part", "?") for s in soreness if isinstance(s, dict)]
            if areas:
                text = f"Soreness: {', '.join(areas)}"
        return ConversationSummaryItem(module="recovery", text=text, event_id=event_id)

    elif module == "body_composition":
        weight = doc.get("weight_kg")
        text = f"Weight: {weight} kg" if weight else "Body composition logged"
        return ConversationSummaryItem(module="body_composition", text=text, event_id=event_id)

    else:
        return ConversationSummaryItem(
            module=module,
            text=f"{module.replace('_', ' ').title()} logged",
            event_id=event_id,
        )


def _build_workout_headline(conversation: Conversation, db: Any) -> Optional[str]:
    """Build a one-line workout headline.

    Primary source is the ``TrainingEvent`` stored for this conversation
    (canonical persisted shape). Falls back to ``Conversation.workout_state``
    only when no TrainingEvent exists, since workout_state is the in-call
    text-engine scratchpad and isn't consistently populated as structured
    data.
    """
    duration = conversation.duration_minutes or 0
    routine_name = ""

    # Try TrainingEvent first — canonical data source populated by Flow 1
    try:
        te = db["TrainingEvent"].find_one(
            {"conversation_id": conversation.id, "user_id": conversation.user_id},
            {
                "training_name": 1,
                "routine_name": 1,
                "strength_data.exercises.exercise_name": 1,
                "strength_data.exercises.sets": 1,
                "strength_data.total_sets": 1,
                "cardio_data.segments": 1,
            },
        )
    except Exception:
        te = None

    if te:
        strength = te.get("strength_data") or {}
        cardio = te.get("cardio_data") or {}
        strength_exercises = strength.get("exercises") or []
        cardio_segments = cardio.get("segments") or []
        total_exercises = len(strength_exercises) + len(cardio_segments)
        total_sets = strength.get("total_sets")
        if total_sets is None:
            total_sets = sum(len(ex.get("sets") or []) for ex in strength_exercises)
        label = te.get("routine_name") or te.get("training_name") or "Workout"
        return f"{label} — {total_exercises} exercises, {total_sets} sets, {duration:.0f} min"

    # Fallback: legacy path via Conversation.workout_state
    ws = conversation.workout_state
    if not ws:
        return None

    exercises = ws.all_exercises
    total_exercises = len([e for e in exercises if e.status.value == "completed"])
    total_sets = sum(len(e.entries) for e in exercises)

    if ws.routine_id:
        try:
            from bson import ObjectId
            routine_doc = db["Routine"].find_one(
                {"_id": ObjectId(ws.routine_id)},
                {"name": 1},
            )
            if routine_doc:
                routine_name = routine_doc.get("name", "")
        except Exception:
            pass

    if routine_name:
        return f"{routine_name} — {total_exercises} exercises, {total_sets} sets, {duration:.0f} min"
    return f"Workout — {total_exercises} exercises, {total_sets} sets, {duration:.0f} min"


def _fmt_time(dt: Any) -> str:
    """Format a datetime or string to readable time."""
    if isinstance(dt, datetime):
        return dt.strftime("%I:%M %p").lstrip("0")
    if isinstance(dt, str):
        return dt
    return str(dt)
