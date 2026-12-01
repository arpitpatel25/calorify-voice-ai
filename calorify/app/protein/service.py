"""Protein tracking service — daily totals, targets, progress, and history.

All daily-bucketing functions in this file resolve "today" using the user's
IANA timezone, NOT UTC. Bucketing by UTC was the original cause of the
"yesterday's protein leaks into today" bug at the start of the user's local
day (e.g. an IST user logging a coffee at 00:33 IST = 19:03 UTC would have
the meal stored under the previous UTC date because UTC was still on the
prior day). User.timezone is hardened to be a valid IANA name on every POST
/users (see app/user/routes.py::_validate_timezone_or_warn).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from calorify.app.protein.repository import ProteinRepository
from calorify.core.utils import user_local_date_str

logger = logging.getLogger(__name__)


# "Today" for protein tracking is the user's local calendar day, resolved
# via ``calorify.core.utils.user_local_date_str``. See core/utils.py for the
# contract and fallback behavior.


# ---------------------------------------------------------------------------
# Core update functions (called from nutrition processor + voice pipeline)
# ---------------------------------------------------------------------------


def update_daily_protein(
    user_id: str, event_id: str, protein_g: float, db: Any,
    event_date: Optional[datetime] = None,
) -> None:
    """Update daily protein total after a nutrition event is analyzed.

    The bucket date is computed from ``event_date`` (or now) in the user's
    local timezone — NOT UTC — so a meal logged just past midnight local
    time lands on the correct calendar day.
    """
    repo = ProteinRepository(db)
    date_str = user_local_date_str(user_id, db, event_date)
    repo.add_meal_protein(user_id, date_str, event_id, protein_g)
    logger.info(
        "[PROTEIN] Updated daily protein for user %s on %s (local): +%.1fg",
        user_id, date_str, protein_g,
    )


def remove_protein_for_event(
    user_id: str, event_id: str, event_date: datetime, db: Any,
) -> None:
    """Remove a meal's protein contribution when the event is deleted/edited.

    Called from NutritionService.delete() and NutritionService.update().
    Uses the user's local-date bucket (matching the date that
    update_daily_protein wrote to) so deletions always hit the right doc.
    """
    repo = ProteinRepository(db)
    date_str = user_local_date_str(user_id, db, event_date)
    repo.remove_meal_protein(user_id, date_str, event_id)
    logger.info(
        "[PROTEIN] Removed protein for event %s (user %s, local date %s)",
        event_id, user_id, date_str,
    )


# ---------------------------------------------------------------------------
# Target management
# ---------------------------------------------------------------------------


def set_protein_target(user_id: str, target_g: float, db: Any) -> None:
    """Set the user's daily protein target.

    The day-bucket key is the user's local calendar date — NOT UTC — so
    setting a target at 02:00 IST writes to the same row the home screen
    is reading for "today".
    """
    if target_g < 0:
        raise ValueError("Protein target must be >= 0")
    repo = ProteinRepository(db)
    today = user_local_date_str(user_id, db)
    repo.set_target(user_id, target_g, today)
    logger.info(
        "[PROTEIN] Set target for user %s on %s (local): %.0fg",
        user_id, today, target_g,
    )


def get_protein_target(user_id: str, db: Any) -> Optional[float]:
    """Get the user's daily protein target."""
    repo = ProteinRepository(db)
    return repo.get_target(user_id)


# ---------------------------------------------------------------------------
# Progress & history
# ---------------------------------------------------------------------------


def get_protein_progress(user_id: str, db: Any) -> dict[str, Any]:
    """Get today's protein progress — consumed, target, percentage, met.

    "Today" is resolved using the user's local timezone, NOT UTC.
    Returns a dict ready for API response.
    """
    repo = ProteinRepository(db)
    today = user_local_date_str(user_id, db)
    doc = repo.get_today(user_id, today)

    target = repo.get_target(user_id)
    consumed = 0.0
    target_met = False
    meal_count = 0

    if doc:
        consumed = doc.get("total_protein_g", 0.0)
        target_met = doc.get("target_met", False)
        meal_count = len(doc.get("meal_entries", []))
        # Use doc's target if set (might differ from stored target if changed mid-day)
        if doc.get("target_protein_g") is not None:
            target = doc["target_protein_g"]

    progress_pct = 0.0
    if target and target > 0:
        progress_pct = round((consumed / target) * 100, 1)

    return {
        "date": today,
        "consumed_g": round(consumed, 1),
        "target_g": target,
        "target_met": target_met,
        "progress_percentage": min(progress_pct, 100.0),
        "meal_count": meal_count,
    }


def get_protein_history(
    user_id: str, days: int, db: Any,
) -> list[dict[str, Any]]:
    """Get daily protein history for the last N days.

    The cutoff is computed in the user's local timezone so the rolling
    window matches the user's calendar days (e.g. "last 14 days" for an
    IST user ends on their local today, not UTC today).
    """
    from datetime import timedelta

    repo = ProteinRepository(db)
    # Anchor the window on the user's *local* today, then walk back N days.
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=days)
    cutoff_date = user_local_date_str(user_id, db, cutoff_dt)
    docs = repo.get_history(user_id, cutoff_date)

    return [
        {
            "date": doc["date"],
            "consumed_g": round(doc.get("total_protein_g", 0.0), 1),
            "target_g": doc.get("target_protein_g"),
            "target_met": doc.get("target_met", False),
            "meal_count": len(doc.get("meal_entries", [])),
        }
        for doc in docs
    ]
