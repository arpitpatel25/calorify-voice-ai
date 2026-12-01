"""
Sleep Reminder Notification — sends a morning push notification to users
who haven't logged last night's sleep.

Called by ``scheduled_notifications_worker.py`` every 30 minutes.
Only notifies users whose local time is in the 9:30–10:00 AM window.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

# Notification window: 9:30 AM to 10:00 AM in user's local timezone
WINDOW_START_HOUR = 9
WINDOW_START_MINUTE = 30
WINDOW_END_HOUR = 10
WINDOW_END_MINUTE = 0


def run_sleep_reminders(db: Any) -> dict[str, int]:
    """Check all users and send sleep reminders where appropriate.

    Returns counts: {checked, notified, skipped, errors}.
    """
    from zoneinfo import ZoneInfo

    now_utc = datetime.now(timezone.utc)

    # Find all users with FCM tokens and a timezone
    users = list(db["User"].find(
        {
            "fcm_tokens": {"$exists": True, "$ne": []},
            "timezone": {"$exists": True, "$ne": None},
            "is_deleted": {"$ne": True},
        },
        {
            "user_id": 1, "timezone": 1, "fcm_tokens": 1,
            "last_sleep_reminder_date": 1,
        },
    ))

    counts = {"checked": 0, "notified": 0, "skipped": 0, "errors": 0}

    for user_doc in users:
        counts["checked"] += 1
        try:
            user_id = user_doc["user_id"]
            user_tz_str = user_doc.get("timezone")
            tokens = user_doc.get("fcm_tokens", [])

            if not user_tz_str or not tokens:
                counts["skipped"] += 1
                continue

            # Check if it's in the notification window for this user
            try:
                tz = ZoneInfo(user_tz_str)
            except Exception:
                counts["skipped"] += 1
                continue

            local_now = now_utc.astimezone(tz)
            local_minutes = local_now.hour * 60 + local_now.minute
            window_start = WINDOW_START_HOUR * 60 + WINDOW_START_MINUTE  # 570
            window_end = WINDOW_END_HOUR * 60 + WINDOW_END_MINUTE  # 600

            if not (window_start <= local_minutes < window_end):
                counts["skipped"] += 1
                continue

            # Check if already sent today (in user's timezone)
            today_str = local_now.strftime("%Y-%m-%d")
            last_sent = user_doc.get("last_sleep_reminder_date")
            if last_sent == today_str:
                counts["skipped"] += 1
                continue

            # Check if sleep is already logged for last night
            yesterday = (local_now - timedelta(days=1)).date()
            yesterday_start = datetime(
                yesterday.year, yesterday.month, yesterday.day,
                tzinfo=tz,
            ).astimezone(timezone.utc)
            today_start = datetime(
                local_now.year, local_now.month, local_now.day,
                tzinfo=tz,
            ).astimezone(timezone.utc)

            sleep_exists = db["SleepEvent"].find_one({
                "user_id": user_id,
                "deleted": False,
                "event_date": {"$gte": yesterday_start, "$lt": today_start},
            })

            if sleep_exists:
                counts["skipped"] += 1
                continue

            # Send the notification
            from calorify.core.notifications import send_sleep_reminder_notification

            result = send_sleep_reminder_notification(tokens=tokens)

            # Mark as sent today
            db["User"].update_one(
                {"user_id": user_id},
                {"$set": {"last_sleep_reminder_date": today_str}},
            )

            # Clean up invalid tokens
            if result.invalid_tokens:
                valid = [t for t in tokens if t not in result.invalid_tokens]
                db["User"].update_one(
                    {"user_id": user_id},
                    {"$set": {"fcm_tokens": valid}},
                )

            if result.success_count > 0:
                counts["notified"] += 1
                logger.info("[SLEEP-REMINDER] Sent to user %s", user_id)
            else:
                counts["errors"] += 1

        except Exception:
            counts["errors"] += 1
            logger.warning(
                "[SLEEP-REMINDER] Error processing user %s",
                user_doc.get("user_id", "?"),
                exc_info=True,
            )

    logger.info(
        "[SLEEP-REMINDER] Complete: checked=%d, notified=%d, skipped=%d, errors=%d",
        counts["checked"], counts["notified"], counts["skipped"], counts["errors"],
    )

    return counts
