"""
query_recent_events — queries recent event documents from one or more collections.

Used when the user asks about recent activity:
    "What did I eat yesterday?"
    "When was my last workout?"
    "How much caffeine did I have this week?"

Also available in workout ambient mode for mid-workout queries:
    "What did I bench last time?"
    "When was my last leg day?"
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database

from calorify.app.conversation.schema import WorkoutState
from calorify.voice.tools.executor import register_tool

logger = logging.getLogger(__name__)

# Whitelisted event collections — only these can be queried.
_ALLOWED_COLLECTIONS = frozenset({
    "CalorieEvent",
    "SupplementEvent",
    "CaffeineEvent",
    "AlcoholEvent",
    "TrainingEvent",
    "CompetitionEvent",
    "SleepEvent",
    "RecoveryCheckin",
    "RecoveryAction",
    "EnergyEvent",
    "MentalStateEvent",
    "MenstrualCycleEvent",
    "IllnessEvent",
    "InjuryEvent",
    "ContextualEvent",
    "BodyCompositionEvent",
    "HungerSatietyEvent",
})

_MAX_DAYS_BACK = 14
_MAX_LIMIT = 50


def handle_query_recent_events(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Query recent events from one or more collections."""
    collections = params.get("collections", [])
    days_back = min(params.get("days_back", 3), _MAX_DAYS_BACK)
    limit = min(params.get("limit", 20), _MAX_LIMIT)

    if not collections:
        return {"error": "No collections specified.", "is_error": True}

    # Validate collection names
    invalid = [c for c in collections if c not in _ALLOWED_COLLECTIONS]
    if invalid:
        return {
            "error": f"Invalid collection(s): {invalid}. "
                     f"Allowed: {sorted(_ALLOWED_COLLECTIONS)}",
            "is_error": True,
        }

    # Anchor on user-local today so "last N days" means the user's days.
    from calorify.core.utils import user_local_day_bounds

    today_start, _ = user_local_day_bounds(user_id, db)
    cutoff = today_start - timedelta(days=days_back)
    query: dict[str, Any] = {
        "user_id": user_id,
        "event_date": {"$gte": cutoff},
    }

    all_events: list[dict[str, Any]] = []

    try:
        for collection_name in collections:
            cursor = (
                db[collection_name]
                .find(query, {"_id": 0})
                .sort("event_date", -1)
                .limit(limit)
            )
            for doc in cursor:
                doc["_collection"] = collection_name
                # Convert datetime fields to ISO strings for LLM readability
                for key, val in doc.items():
                    if isinstance(val, datetime):
                        doc[key] = val.isoformat()
                all_events.append(doc)
    except Exception:
        logger.exception("Failed to query recent events")
        return {"error": "Failed to query events.", "is_error": True}

    # Sort all events by date descending and cap at limit
    all_events.sort(key=lambda e: e.get("event_date", ""), reverse=True)
    all_events = all_events[:limit]

    return {
        "count": len(all_events),
        "days_back": days_back,
        "collections_queried": collections,
        "events": all_events,
    }


register_tool("query_recent_events", handle_query_recent_events)
