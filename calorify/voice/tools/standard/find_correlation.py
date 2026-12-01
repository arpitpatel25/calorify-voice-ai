"""
find_correlation — checks for correlation between two metrics across modules.

Used when the user asks about cause-effect relationships:
    "Does caffeine affect my sleep?"
    "Do I train better after good sleep?"
    "Does alcohol affect my recovery?"
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import WorkoutState
from calorify.voice.tools.standard.query_recent_events import _ALLOWED_COLLECTIONS
from calorify.voice.tools.executor import register_tool

logger = logging.getLogger(__name__)

_MAX_DAYS_BACK = 30
_QUERY_TIMEOUT_MS = 5000
_MIN_DATA_POINTS = 5  # Need at least this many matched days


def _fetch_daily_values(
    db: Database,
    collection: str,
    user_id: str,
    field: str,
    cutoff: datetime,
    tz_name: str,
) -> dict[str, float]:
    """Fetch daily averages for a field, keyed by user-local YYYY-MM-DD.

    ``tz_name`` is the user's IANA timezone; it's passed to MongoDB's
    ``$dateToString`` so the per-day grouping matches the user's
    calendar days rather than UTC days. Without this, two events logged
    at 23:30 and 00:30 local would land in two different UTC buckets
    (wrong) or the same UTC bucket (also wrong, depending on offset).
    """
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
                "_id": {
                    "$dateToString": {
                        "format": "%Y-%m-%d",
                        "date": "$event_date",
                        "timezone": tz_name,
                    }
                },
                "avg_value": {"$avg": f"${field}"},
            }
        },
    ]

    results = list(
        db[collection].aggregate(pipeline, maxTimeMS=_QUERY_TIMEOUT_MS)
    )

    return {row["_id"]: row["avg_value"] for row in results if row["avg_value"] is not None}


def _pearson_correlation(x: list[float], y: list[float]) -> Optional[float]:
    """Compute Pearson correlation coefficient between two equal-length lists."""
    n = len(x)
    if n < _MIN_DATA_POINTS:
        return None

    mean_x = sum(x) / n
    mean_y = sum(y) / n

    cov = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(x, y))
    std_x = math.sqrt(sum((xi - mean_x) ** 2 for xi in x))
    std_y = math.sqrt(sum((yi - mean_y) ** 2 for yi in y))

    if std_x == 0 or std_y == 0:
        return None

    return cov / (std_x * std_y)


def handle_find_correlation(
    *,
    db: Database,
    user_id: str,
    params: dict[str, Any],
    workout_state: Optional[WorkoutState] = None,
) -> dict[str, Any]:
    """Check for correlation between two metrics."""
    metric_a = params.get("metric_a", {})
    metric_b = params.get("metric_b", {})
    days_back = min(params.get("days_back", 30), _MAX_DAYS_BACK)

    col_a = metric_a.get("collection", "")
    field_a = metric_a.get("field", "")
    col_b = metric_b.get("collection", "")
    field_b = metric_b.get("field", "")

    if not all([col_a, field_a, col_b, field_b]):
        return {
            "error": "Both metric_a and metric_b must have 'collection' and 'field'.",
            "is_error": True,
        }

    for col in (col_a, col_b):
        if col not in _ALLOWED_COLLECTIONS:
            return {"error": f"Invalid collection: '{col}'.", "is_error": True}

    # Anchor on user-local today so "last N days" lines up with the
    # user's calendar. _fetch_daily_values below also buckets per day,
    # so the bucketing must match the user's days end-to-end.
    from calorify.core.utils import user_local_day_bounds

    today_start, _ = user_local_day_bounds(user_id, db)
    cutoff = today_start - timedelta(days=days_back)

    # Pull the user's timezone name for MongoDB's ``$dateToString``. We
    # fetch it directly from ``User.timezone`` rather than resolving via
    # ``_resolve_user_tz`` since Mongo wants the IANA string, not a
    # ZoneInfo object.
    user_doc = db["User"].find_one({"user_id": user_id}, {"timezone": 1})
    tz_name = (user_doc or {}).get("timezone") or "UTC"

    try:
        values_a = _fetch_daily_values(db, col_a, user_id, field_a, cutoff, tz_name)
        values_b = _fetch_daily_values(db, col_b, user_id, field_b, cutoff, tz_name)
    except Exception:
        logger.exception("Failed to fetch data for correlation")
        return {"error": "Failed to fetch correlation data.", "is_error": True}

    # Match on common dates
    common_dates = sorted(set(values_a) & set(values_b))
    if len(common_dates) < _MIN_DATA_POINTS:
        return {
            "metric_a": f"{col_a}.{field_a}",
            "metric_b": f"{col_b}.{field_b}",
            "data_points": len(common_dates),
            "correlation": None,
            "strength": "insufficient_data",
            "direction": "none",
            "message": f"Not enough overlapping data points "
                       f"({len(common_dates)} found, need {_MIN_DATA_POINTS}).",
        }

    x = [values_a[d] for d in common_dates]
    y = [values_b[d] for d in common_dates]

    r = _pearson_correlation(x, y)
    if r is None:
        return {
            "metric_a": f"{col_a}.{field_a}",
            "metric_b": f"{col_b}.{field_b}",
            "data_points": len(common_dates),
            "correlation": None,
            "strength": "unable_to_calculate",
            "direction": "none",
        }

    # Classify strength
    abs_r = abs(r)
    if abs_r < 0.3:
        strength = "weak"
    elif abs_r < 0.6:
        strength = "moderate"
    else:
        strength = "strong"

    direction = "positive" if r > 0 else "negative" if r < 0 else "none"

    return {
        "metric_a": f"{col_a}.{field_a}",
        "metric_b": f"{col_b}.{field_b}",
        "data_points": len(common_dates),
        "correlation": round(r, 3),
        "strength": strength,
        "direction": direction,
    }


register_tool("find_correlation", handle_find_correlation)
