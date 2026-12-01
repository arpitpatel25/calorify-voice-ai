"""
compare_periods — compares a metric between two time periods.

Used when the user asks about trends or changes:
    "Am I sleeping better this week?"
    "Am I eating more than last week?"
    "Has my training volume gone up?"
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


def _aggregate_period(
    db: Database,
    collection: str,
    user_id: str,
    field: str,
    start: datetime,
    end: datetime,
) -> dict[str, Any]:
    """Run an aggregation for a single period."""
    pipeline = [
        {
            "$match": {
                "user_id": user_id,
                "event_date": {"$gte": start, "$lt": end},
                field: {"$exists": True, "$ne": None},
            }
        },
        {
            "$group": {
                "_id": None,
                "average": {"$avg": f"${field}"},
                "count": {"$sum": 1},
            }
        },
    ]

    results = list(
        db[collection].aggregate(pipeline, maxTimeMS=_QUERY_TIMEOUT_MS)
    )

    if not results:
        return {"average": None, "count": 0}

    row = results[0]
    return {
        "average": round(row["average"], 2) if row["average"] is not None else None,
        "count": row["count"],
    }


def handle_compare_periods(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Compare a metric between two time periods."""
    collection = params.get("collection", "")
    field = params.get("field", "")
    period_1 = params.get("period_1", {})
    period_2 = params.get("period_2", {})

    if not collection or not field:
        return {"error": "Both 'collection' and 'field' are required.", "is_error": True}

    if collection not in _ALLOWED_COLLECTIONS:
        return {"error": f"Invalid collection: '{collection}'.", "is_error": True}

    if not period_1 or not period_2:
        return {"error": "Both 'period_1' and 'period_2' are required.", "is_error": True}

    now = datetime.now(timezone.utc)

    try:
        p1_start = now - timedelta(days=min(period_1.get("days_back_end", 7), _MAX_DAYS_BACK))
        p1_end = now - timedelta(days=period_1.get("days_back_start", 0))
        p2_start = now - timedelta(days=min(period_2.get("days_back_end", 14), _MAX_DAYS_BACK))
        p2_end = now - timedelta(days=period_2.get("days_back_start", 7))

        result_1 = _aggregate_period(db, collection, user_id, field, p1_start, p1_end)
        result_2 = _aggregate_period(db, collection, user_id, field, p2_start, p2_end)
    except Exception:
        logger.exception("Failed to compare periods for %s.%s", collection, field)
        return {"error": "Failed to compare periods.", "is_error": True}

    # Calculate change percentage
    change_pct: Optional[float] = None
    if result_1["average"] is not None and result_2["average"] is not None:
        if result_2["average"] != 0:
            change_pct = round(
                ((result_1["average"] - result_2["average"]) / result_2["average"]) * 100,
                1,
            )

    return {
        "collection": collection,
        "field": field,
        "period_1": {
            "label": period_1.get("label", "period 1"),
            **result_1,
        },
        "period_2": {
            "label": period_2.get("label", "period 2"),
            **result_2,
        },
        "change_pct": change_pct,
    }


register_tool("compare_periods", handle_compare_periods)
