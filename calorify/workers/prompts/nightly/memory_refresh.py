"""
Prompt builder for Nightly Job 1: Memory Refresh.

For each module with baselines or templates, sends 14 days of events
plus the current memory state to the LLM and gets back updated
baselines and templates.

The LLM handles all semantic interpretation — identifying usual meals,
recurring workouts, typical timing, etc. Code only groups events by
day and strips irrelevant fields.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Type

from pydantic import BaseModel, Field, create_model

from calorify.core.enums import ModuleName
from calorify.core.registry import registry

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Response Model Factory
# ---------------------------------------------------------------------------

_refresh_model_cache: dict[str, type] = {}


def _make_refresh_response_model(
    module_name: str,
    baselines_class: Optional[Type[BaseModel]],
    templates_class: Optional[Type[BaseModel]],
) -> type:
    """Dynamically create a typed response model for a module's memory refresh.

    Builds a model like:

        class NutritionRefreshResponse(BaseModel):
            baselines: NutritionBaselines
            templates: NutritionTemplates
            refresh_notes: Optional[str]

    Or for modules with only baselines or only templates, the missing
    field is omitted.
    """
    cache_key = f"{module_name}_refresh"
    if cache_key in _refresh_model_cache:
        return _refresh_model_cache[cache_key]

    fields: dict[str, Any] = {}

    if baselines_class is not None:
        fields["baselines"] = (
            baselines_class,
            Field(description="Updated baseline values for this module"),
        )

    if templates_class is not None:
        fields["templates"] = (
            templates_class,
            Field(description="Updated template values for this module"),
        )

    fields["refresh_notes"] = (
        Optional[str],
        Field(None, description="Notes on changes made or data quality issues"),
    )

    pascal = "".join(part.capitalize() for part in module_name.split("_"))
    model_name = f"{pascal}RefreshResponse"

    model = create_model(model_name, **fields)
    _refresh_model_cache[cache_key] = model
    return model


# ---------------------------------------------------------------------------
# Module Introspection
# ---------------------------------------------------------------------------


def get_module_baselines_class(module_name: str) -> Optional[Type[BaseModel]]:
    """Get the typed baselines class for a module, or None if it uses the
    generic dict or has no baselines."""
    module = registry.get(module_name)
    if module.memory_schema is None:
        return None

    # Check if the memory schema overrides baselines with a typed class
    field_info = module.memory_schema.model_fields.get("baselines")
    if field_info is None:
        return None

    annotation = field_info.annotation
    # Skip if it's just dict[str, Any] (the base class default)
    if annotation is dict or (hasattr(annotation, "__origin__") and annotation.__origin__ is dict):
        return None

    # Must be a BaseModel subclass
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation

    return None


def get_module_templates_class(module_name: str) -> Optional[Type[BaseModel]]:
    """Get the typed templates class for a module, or None if it uses the
    generic dict or has no templates."""
    module = registry.get(module_name)
    if module.memory_schema is None:
        return None

    field_info = module.memory_schema.model_fields.get("templates")
    if field_info is None:
        return None

    annotation = field_info.annotation
    if annotation is dict or (hasattr(annotation, "__origin__") and annotation.__origin__ is dict):
        return None

    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation

    return None


def get_refreshable_modules() -> list[dict[str, Any]]:
    """Return list of modules that have typed baselines or templates.

    Each entry contains:
        module_name, baselines_class, templates_class, response_model
    """
    result = []

    for module in registry.get_all():
        module_name = module.name.value
        baselines_class = get_module_baselines_class(module_name)
        templates_class = get_module_templates_class(module_name)

        if baselines_class is None and templates_class is None:
            continue

        response_model = _make_refresh_response_model(
            module_name, baselines_class, templates_class,
        )

        result.append({
            "module_name": module_name,
            "baselines_class": baselines_class,
            "templates_class": templates_class,
            "response_model": response_model,
        })

    return result


# ---------------------------------------------------------------------------
# Event Collection Mapping
# ---------------------------------------------------------------------------

# Module name → MongoDB event collection name
_EVENT_COLLECTIONS: dict[str, str] = {
    "nutrition": "CalorieEvent",
    "training": "TrainingEvent",
    "sleep": "SleepEvent",
    "energy": "EnergyEvent",
    "caffeine": "CaffeineEvent",
    "supplements": "SupplementEvent",
    "alcohol": "AlcoholEvent",
    "recovery": "RecoveryCheckin",
    "mental_state": "MentalStateEvent",
    "body_composition": "BodyCompositionEvent",
    "hunger_satiety": "HungerSatietyEvent",
    "menstrual_cycle": "MenstrualCycleEvent",
    "illness": "IllnessEvent",
    "contextual": "ContextualEvent",
    "competition": "CompetitionEvent",
    "injury": "InjuryEvent",
}

# Module name → MongoDB memory collection name
_MEMORY_COLLECTIONS: dict[str, str] = {
    "nutrition": "NutritionMemory",
    "training": "TrainingMemory",
    "sleep": "SleepMemory",
    "energy": "EnergyMemory",
    "caffeine": "CaffeineMemory",
    "supplements": "SupplementsMemory",
    "alcohol": "AlcoholMemory",
    "recovery": "RecoveryMemory",
    "mental_state": "MentalStateMemory",
    "body_composition": "BodyCompositionMemory",
    "hunger_satiety": "HungerSatietyMemory",
    "menstrual_cycle": "MenstrualCycleMemory",
    "illness": "IllnessMemory",
    "contextual": "ContextualMemory",
    "competition": "CompetitionMemory",
}


def get_event_collection(module_name: str) -> str:
    """Return the MongoDB event collection name for a module."""
    return _EVENT_COLLECTIONS.get(module_name, f"{module_name.title()}Event")


def get_memory_collection(module_name: str) -> str:
    """Return the MongoDB memory collection name for a module."""
    return _MEMORY_COLLECTIONS.get(module_name, f"{module_name.title()}Memory")


# ---------------------------------------------------------------------------
# Event Data Preparation
# ---------------------------------------------------------------------------

# Fields to strip from events before sending to LLM (internal metadata)
_STRIP_FIELDS = {
    "_id", "user_id", "conversation_id", "module", "source",
    "created_at", "updated_at", "version",
}


def fetch_and_group_events(
    db: Any,
    user_id: str,
    module_name: str,
    user_timezone: str,
    lookback_days: int = 14,
    now: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    """Fetch events for a module and group them by calendar day in user timezone.

    Returns:
        (grouped_events, total_count) where grouped_events is a list of
        dicts with 'date' and 'events' keys, sorted most recent first.
    """
    from zoneinfo import ZoneInfo

    collection_name = get_event_collection(module_name)

    try:
        tz = ZoneInfo(user_timezone)
    except (KeyError, ValueError):
        tz = ZoneInfo("UTC")

    now_utc = now or datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=lookback_days)

    # Query events
    cursor = db[collection_name].find(
        {
            "user_id": user_id,
            "event_date": {"$gte": cutoff_utc},
        },
        sort=[("event_date", -1)],
    )

    events = list(cursor)

    if not events:
        return [], 0

    # Group by calendar day in user's timezone
    day_buckets: dict[str, list[dict[str, Any]]] = {}

    for event in events:
        # Clean event for LLM
        cleaned = _clean_event(event)

        # Determine calendar day in user timezone
        event_date = event.get("event_date")
        if isinstance(event_date, datetime):
            if event_date.tzinfo is None:
                event_date = event_date.replace(tzinfo=timezone.utc)
            local_date = event_date.astimezone(tz).strftime("%Y-%m-%d")
        else:
            local_date = "unknown"

        day_buckets.setdefault(local_date, []).append(cleaned)

    # Sort by date descending
    grouped = [
        {"date": date, "events": day_events}
        for date, day_events in sorted(day_buckets.items(), reverse=True)
    ]

    return grouped, len(events)


def _clean_event(event: dict[str, Any]) -> dict[str, Any]:
    """Strip internal fields and convert ObjectIds/datetimes to strings."""
    cleaned = {}
    for key, value in event.items():
        if key in _STRIP_FIELDS:
            continue
        if isinstance(value, datetime):
            cleaned[key] = value.isoformat()
        elif hasattr(value, "__str__") and key == "_id":
            continue
        else:
            cleaned[key] = value
    return cleaned


# ---------------------------------------------------------------------------
# Prompt Builder
# ---------------------------------------------------------------------------


SYSTEM_PROMPT = (
    "You are the nightly memory refresh engine for CalorifyAI, a health and "
    "fitness tracking system. Your job is to analyze the last 14 days of a "
    "user's logged events for a specific health module and update their "
    "baselines and/or templates.\n\n"
    "BASELINES capture the user's 'normal' — typical values, timing, "
    "frequency, and patterns derived from their actual logged data.\n\n"
    "TEMPLATES capture recurring habits and routines — what the user "
    "typically eats, their usual workout split, their supplement stack, etc. "
    "Templates include a frequency_14d count (how many of the last 14 days "
    "this pattern appeared) and a status:\n"
    "  - established: frequency_14d >= 10 (strong routine)\n"
    "  - emerging: frequency_14d 3-9 (building a pattern)\n"
    "  - fading: frequency_14d 0-2 (routine declining)\n\n"
    "Be accurate — only set values that are clearly supported by the data. "
    "If there's insufficient data for a field, leave it null rather than "
    "guessing. Update last_calculated/last_seen timestamps to now."
)


def build_memory_refresh_prompt(
    module_name: str,
    grouped_events: list[dict[str, Any]],
    total_events: int,
    current_baselines: dict[str, Any],
    current_templates: dict[str, Any],
    current_memory_notes: str,
    user_timezone: str,
    now: datetime,
    baselines_class: Optional[Type[BaseModel]],
    templates_class: Optional[Type[BaseModel]],
    response_model: type,
) -> tuple[list[dict], type]:
    """Build the messages and response model for a module's memory refresh.

    Returns:
        (messages, response_model) tuple ready for llm.complete_structured()
    """
    user_parts = []

    # Module context
    user_parts.append(f"MODULE: {module_name}")
    user_parts.append(f"USER TIMEZONE: {user_timezone}")
    user_parts.append(f"CURRENT DATE/TIME: {now.isoformat()}")
    user_parts.append(f"TOTAL EVENTS IN LAST 14 DAYS: {total_events}")

    # Events grouped by day
    if grouped_events:
        events_text = _format_grouped_events(grouped_events)
        user_parts.append(f"\nEVENTS (last 14 days, grouped by day):\n{events_text}")
    else:
        user_parts.append("\nEVENTS: (no events in the last 14 days)")

    # Current state
    if baselines_class is not None:
        baselines_schema = json.dumps(
            baselines_class.model_json_schema(), indent=2,
        )
        user_parts.append(
            f"\nCURRENT BASELINES:\n{json.dumps(current_baselines, indent=2, default=str)}"
        )
        user_parts.append(f"\nBASELINES SCHEMA:\n{baselines_schema}")

    if templates_class is not None:
        templates_schema = json.dumps(
            templates_class.model_json_schema(), indent=2,
        )
        user_parts.append(
            f"\nCURRENT TEMPLATES:\n{json.dumps(current_templates, indent=2, default=str)}"
        )
        user_parts.append(f"\nTEMPLATES SCHEMA:\n{templates_schema}")

    if current_memory_notes:
        user_parts.append(f"\nCURRENT MEMORY NOTES:\n{current_memory_notes}")

    # Instructions
    instructions = ["\nINSTRUCTIONS:"]
    instructions.append(
        "Analyze the events above and return updated values for this module's memory."
    )

    if baselines_class is not None:
        instructions.append(
            "\nBASELINES UPDATE:"
            "\n- Update each baseline field based on patterns in the event data."
            "\n- For timing fields (e.g. usual bedtime, usual meal time), determine "
            "the most common time from the data."
            "\n- For categorical fields (e.g. weight_trend, typical_mood), determine "
            "the best characterization from the data."
            "\n- For numerical fields (e.g. typical_energy_level), compute a "
            "recency-weighted average: last 7 days = full weight, days 8-14 = 70% weight."
            "\n- Set last_calculated to the current date/time."
            "\n- If insufficient data for a field, leave it null."
        )

    if templates_class is not None:
        instructions.append(
            "\nTEMPLATES UPDATE:"
            "\n- Identify recurring patterns in the events — what does the user "
            "repeatedly do?"
            "\n- For each template entry, set frequency_14d = number of distinct "
            "days (out of last 14) where this pattern appeared."
            "\n- Set status based on frequency_14d: established (>=10), "
            "emerging (3-9), fading (0-2)."
            "\n- Update template content (items, exercises, etc.) to reflect "
            "current habits — use semantic matching (e.g. 'oats with banana' "
            "and 'banana oatmeal' are the same thing)."
            "\n- Update last_seen/last_done to the most recent occurrence."
            "\n- Preserve templates that are still valid even if frequency dropped."
            "\n- Remove or clear templates that no longer have any supporting data."
        )

    instructions.append(
        "\nGENERAL RULES:"
        "\n- Only update fields with clear evidence from the event data."
        "\n- Do not hallucinate or infer values the data doesn't support."
        "\n- If there are very few events (1-2 days), still compute what you "
        "can but leave uncertain fields null."
        "\n- All times should be in the user's timezone."
    )

    user_parts.append("\n".join(instructions))

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(user_parts)},
    ]

    return messages, response_model


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _format_grouped_events(grouped: list[dict[str, Any]]) -> str:
    """Format grouped events into a readable string for the prompt."""
    lines = []
    for day_group in grouped:
        date = day_group["date"]
        events = day_group["events"]
        lines.append(f"\n--- {date} ({len(events)} event(s)) ---")
        for event in events:
            # Compact JSON representation, one event per line
            compact = json.dumps(event, default=str, ensure_ascii=False)
            lines.append(f"  {compact}")
    return "\n".join(lines)
