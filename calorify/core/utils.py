"""
Shared utility functions for CalorifyAI.

All reusable helper functions live here. Application code should import
from this module rather than re-implementing common logic::

    from calorify.core.utils import utcnow, to_object_id, safe_str
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId

from calorify.core.exceptions import NotFoundError, ValidationError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Date / time helpers
# ---------------------------------------------------------------------------


def utcnow() -> datetime:
    """Return the current UTC datetime (timezone-aware)."""
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    """Format a datetime as an ISO-8601 string with Z suffix."""
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def parse_datetime(value: str | datetime) -> datetime:
    """Parse a string or datetime into a timezone-aware datetime.

    Accepts ISO-8601 strings and datetime objects. Naive datetimes are
    assumed to be UTC.
    """
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, AttributeError) as exc:
        raise ValidationError(
            errors=[f"Invalid datetime format: {value}"],
        ) from exc


# ---------------------------------------------------------------------------
# User-local timezone helpers
# ---------------------------------------------------------------------------
#
# Every "what day is it for this user" computation MUST go through these
# helpers — NEVER compute "today" from UTC and expect it to be correct for
# non-UTC users. The whole backend stores timestamps in UTC (correct), but
# user-facing day buckets must be in the user's IANA timezone.
#
# User.timezone is hardened to be a valid IANA name on every POST /users
# (see app/user/routes.py::_validate_timezone_or_warn). If it is missing
# or invalid, we fall back to UTC and log a warning.
#
# Storage contract: all `event_date`, `created_at`, `updated_at` fields in
# MongoDB are UTC instants. These helpers convert UTC instants → user-local
# day strings / user-local day bounds (still expressed as UTC instants for
# Mongo range queries).


def _resolve_user_tz(user_id: str, db: Any):
    """Fetch the user's IANA timezone and return a ``ZoneInfo`` object.

    Falls back to UTC on any failure — missing user, missing field,
    invalid IANA name, or DB error.
    """
    from zoneinfo import ZoneInfo

    tz_name: Optional[str] = None
    try:
        doc = db["User"].find_one({"user_id": user_id}, {"timezone": 1})
        tz_name = (doc or {}).get("timezone")
    except Exception as exc:
        logger.warning(
            "[TZ] failed to fetch User.timezone for %s: %s — falling back to UTC",
            user_id, exc,
        )

    try:
        return ZoneInfo(tz_name) if tz_name else ZoneInfo("UTC")
    except Exception:
        logger.warning(
            "[TZ] User %s has invalid timezone %r — falling back to UTC",
            user_id, tz_name,
        )
        return ZoneInfo("UTC")


def user_local_date_str(
    user_id: str, db: Any, when: Optional[datetime] = None,
) -> str:
    """Return ``when`` (default: now) formatted as ``YYYY-MM-DD`` in the
    user's IANA timezone.

    Use this for any date-string bucket (e.g. ``DailyProteinTracking.date``)
    where the key needs to match the user's calendar day.
    """
    when = when or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    tz = _resolve_user_tz(user_id, db)
    return when.astimezone(tz).strftime("%Y-%m-%d")


def user_local_day_bounds(
    user_id: str,
    db: Any,
    when: Optional[datetime] = None,
) -> tuple[datetime, datetime]:
    """Return ``(day_start_utc, day_end_utc)`` — the UTC instants marking
    the user's local calendar day that contains ``when``.

    - ``day_start_utc`` is local midnight of that day, converted to UTC
    - ``day_end_utc`` is local midnight of the NEXT day, converted to UTC
      (exclusive upper bound — use ``$gte start`` + ``$lt end`` in Mongo)

    This is the correct pair for any "today" or "on date X" range query
    against fields like ``event_date`` / ``assessment_date`` that are
    stored as UTC instants in Mongo.

    Example — IST user at 02:00 local on April 11::

        start = 2026-04-10T18:30:00+00:00  (April 11 00:00 IST)
        end   = 2026-04-11T18:30:00+00:00  (April 12 00:00 IST)
    """
    when = when or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    tz = _resolve_user_tz(user_id, db)
    local_now = when.astimezone(tz)
    local_day_start = local_now.replace(
        hour=0, minute=0, second=0, microsecond=0,
    )
    local_day_end = local_day_start + timedelta(days=1)
    return (
        local_day_start.astimezone(timezone.utc),
        local_day_end.astimezone(timezone.utc),
    )


def user_local_day_bounds_from_date_str(
    user_id: str, db: Any, date_str: str,
) -> tuple[datetime, datetime]:
    """Return ``(day_start_utc, day_end_utc)`` for a specific local date.

    ``date_str`` must be ``YYYY-MM-DD`` interpreted in the user's local
    timezone (NOT UTC). Used by GET endpoints that accept a ``date`` query
    param — clients send the user-local calendar day, the server converts
    to the matching UTC range for Mongo.
    """
    from zoneinfo import ZoneInfo  # noqa: F401 — imported for side effects

    tz = _resolve_user_tz(user_id, db)
    try:
        year, month, day = (int(p) for p in date_str.split("-"))
    except (ValueError, AttributeError) as exc:
        raise ValidationError(
            errors=[f"Invalid date format {date_str!r}, expected YYYY-MM-DD"],
        ) from exc
    local_day_start = datetime(year, month, day, 0, 0, 0, tzinfo=tz)
    local_day_end = local_day_start + timedelta(days=1)
    return (
        local_day_start.astimezone(timezone.utc),
        local_day_end.astimezone(timezone.utc),
    )


# ---------------------------------------------------------------------------
# MongoDB ID helpers
# ---------------------------------------------------------------------------


def to_object_id(id_value: str) -> ObjectId:
    """Convert a string to a BSON ObjectId.

    Raises ``NotFoundError`` if the string is not a valid 24-hex ObjectId.
    """
    try:
        return ObjectId(id_value)
    except (InvalidId, TypeError) as exc:
        raise NotFoundError(
            entity="document",
            entity_id=str(id_value),
            message=f"Invalid ObjectId format: {id_value}",
        ) from exc


def objectid_to_str(oid: ObjectId | str | None) -> Optional[str]:
    """Safely convert an ObjectId to a string. Returns None if input is None."""
    if oid is None:
        return None
    return str(oid)


# ---------------------------------------------------------------------------
# Dict / data helpers
# ---------------------------------------------------------------------------


def clean_none_values(data: dict[str, Any]) -> dict[str, Any]:
    """Remove keys with None values from a dictionary (shallow)."""
    return {k: v for k, v in data.items() if v is not None}


def safe_get(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Safely traverse nested dicts by key path.

    Example::

        safe_get({"a": {"b": 42}}, "a", "b")  # → 42
        safe_get({"a": {}}, "a", "b", default=0)  # → 0
    """
    current = data
    for key in keys:
        if not isinstance(current, dict):
            return default
        current = current.get(key, default)
    return current


def serialize_doc(data: Any) -> Any:
    """Recursively convert a MongoDB document for JSON serialization.

    Handles:
    - datetime → ISO-8601 string
    - ObjectId → string
    - Enum → .value string
    - Nested dicts and lists
    """
    if isinstance(data, datetime):
        return data.isoformat()
    if isinstance(data, ObjectId):
        return str(data)
    if hasattr(data, "value") and isinstance(data, type) is False:
        # Enum-like objects
        try:
            return data.value
        except Exception:
            return str(data)
    if isinstance(data, dict):
        return {k: serialize_doc(v) for k, v in data.items()}
    if isinstance(data, list):
        return [serialize_doc(item) for item in data]
    return data


def enum_to_value(obj: Any) -> Any:
    """Convert an enum member to its ``.value``, or return as-is."""
    return obj.value if hasattr(obj, "value") else obj


def chunk_list(items: list, size: int) -> list[list]:
    """Split a list into chunks of a given size.

    Example::

        chunk_list([1,2,3,4,5], 2)  # → [[1,2], [3,4], [5]]
    """
    return [items[i : i + size] for i in range(0, len(items), size)]


# ---------------------------------------------------------------------------
# String helpers
# ---------------------------------------------------------------------------


def safe_str(value: Any) -> str:
    """Convert any value to a string safely, handling None."""
    if value is None:
        return ""
    return str(value)


def truncate(text: str, max_length: int = 100, suffix: str = "...") -> str:
    """Truncate a string to a max length with a suffix."""
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix
