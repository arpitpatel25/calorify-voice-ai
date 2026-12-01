"""
calculate_average — computes averages for a numeric field across recent events.

Used when the user asks about their averages:
    "What's my average sleep?"
    "How much protein do I usually get?"
    "What's my average workout duration?"
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import WorkoutState
from calorify.voice.tools.standard.query_recent_events import _ALLOWED_COLLECTIONS
from calorify.voice.tools.executor import register_tool

logger = logging.getLogger(__name__)

_MAX_DAYS_BACK = 30
_QUERY_TIMEOUT_MS = 5000


def handle_calculate_average(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Compute average, min, max, and count for a numeric field."""
    collection = params.get("collection", "")
    field = params.get("field", "")
    days_back = min(params.get("days_back", 14), _MAX_DAYS_BACK)

    if not collection or not field:
        return {"error": "Both 'collection' and 'field' are required.", "is_error": True}

    if collection not in _ALLOWED_COLLECTIONS:
        return {"error": f"Invalid collection: '{collection}'.", "is_error": True}

    # Anchor the rolling window on the user's local today so "last N days"
    # matches the user's calendar days, not UTC days.
    from calorify.core.utils import user_local_day_bounds

    today_start, _ = user_local_day_bounds(user_id, db)
    cutoff = today_start - timedelta(days=days_back)

    pipeline = [
        {
            "$match": {
                "user_id": user_id,
                "event_date": {"$gte": cutoff},
                field: {"$exists": True, "$ne": None},
            }
        },
        {
            "$group": {
                "_id": None,
                "average": {"$avg": f"${field}"},
                "min": {"$min": f"${field}"},
                "max": {"$max": f"${field}"},
                "count": {"$sum": 1},
            }
        },
    ]

    try:
        results = list(
            db[collection].aggregate(
                pipeline,
                maxTimeMS=_QUERY_TIMEOUT_MS,
            )
        )
    except Exception:
        logger.exception("Failed to calculate average for %s.%s", collection, field)
        return {"error": "Failed to calculate average.", "is_error": True}

    if not results:
        return {
            "collection": collection,
            "field": field,
            "period_days": days_back,
            "count": 0,
            "message": f"No data found for '{field}' in the last {days_back} days.",
        }

    row = results[0]
    return {
        "collection": collection,
        "field": field,
        "period_days": days_back,
        "average": round(row["average"], 2) if row["average"] is not None else None,
        "min": row["min"],
        "max": row["max"],
        "count": row["count"],
    }


register_tool("calculate_average", handle_calculate_average)
