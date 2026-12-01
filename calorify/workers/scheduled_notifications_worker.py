"""
Scheduled Notifications Worker — single Lambda entry point for all
time-based notification jobs.

Triggered by EventBridge every 30 minutes. Runs each notification
module in sequence. Each module handles its own user filtering,
timezone checks, and deduplication.

Adding a new notification type:
1. Create a module in ``calorify/notifications/``
2. Add a call to it in ``handler()`` below
"""

from __future__ import annotations

import logging
import time
from typing import Any

from calorify.core.database import get_db

logger = logging.getLogger(__name__)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """EventBridge-triggered Lambda entry point.

    Runs every 30 minutes. Each notification module checks user
    timezones internally and only notifies those in the right window.
    """
    started_at = time.time()
    db = get_db()
    results: dict[str, Any] = {}

    # --- Sleep Reminder (9:30-10:00 AM local time) ---
    try:
        from calorify.notifications.sleep_reminder import run_sleep_reminders

        results["sleep_reminder"] = run_sleep_reminders(db)
    except Exception:
        logger.exception("[SCHEDULED] Sleep reminder failed")
        results["sleep_reminder"] = {"error": "failed"}

    # --- Add future notification modules here ---
    # try:
    #     from calorify.notifications.meal_reminder import run_meal_reminders
    #     results["meal_reminder"] = run_meal_reminders(db)
    # except Exception:
    #     logger.exception("[SCHEDULED] Meal reminder failed")

    elapsed = (time.time() - started_at) * 1000
    logger.info(
        "[SCHEDULED] Notifications complete in %.0fms: %s",
        elapsed,
        results,
    )

    return {
        "success": True,
        "duration_ms": round(elapsed),
        "results": results,
    }
