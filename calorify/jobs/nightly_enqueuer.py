"""
Nightly Recalculation Enqueuer — cron-triggered Lambda that finds users
with events logged today and pushes one SQS message per user to the
nightly queue.

Schedule: Daily (e.g. cron(0 22 * * ? *) — 10 PM UTC, catches most
timezones' "end of day").

Eligibility: User must have at least one event logged TODAY (in UTC).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from calorify.core.database import get_db
from calorify.core.queue import SQSClient

logger = logging.getLogger(__name__)

# All event collections to check for today's activity
_EVENT_COLLECTIONS = [
    "CalorieEvent",
    "TrainingEvent",
    "SleepEvent",
    "EnergyEvent",
    "CaffeineEvent",
    "SupplementEvent",
    "AlcoholEvent",
    "RecoveryCheckin",
    "MentalStateEvent",
    "BodyCompositionEvent",
    "HungerSatietyEvent",
    "MenstrualCycleEvent",
    "IllnessEvent",
    "ContextualEvent",
    "CompetitionEvent",
    "InjuryEvent",
]


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Cron entry point — find users with today's events and enqueue nightly jobs."""
    db = get_db()
    queue = SQSClient()

    now = datetime.now(timezone.utc)
    # Rolling 30h lookback, NOT "UTC midnight". The enqueuer just needs
    # to find users who had *any* recent activity — the per-user date
    # bucketing happens inside the nightly job itself, using
    # ``user_local_day_bounds``. A plain ``today_start = UTC midnight``
    # would miss IST users who logged their "today" event between 18:30
    # UTC (midnight IST) and actual UTC midnight. 30h is wide enough to
    # cover every IANA offset (max ~14h) plus a safety margin and
    # whatever cron run time skew we pick up.
    activity_cutoff = now - timedelta(hours=30)

    # Find users who logged at least one event in the last 30h
    eligible_users: set[str] = set()

    for collection_name in _EVENT_COLLECTIONS:
        try:
            user_ids = db[collection_name].distinct(
                "user_id",
                {"event_date": {"$gte": activity_cutoff}},
            )
            eligible_users.update(str(uid) for uid in user_ids)
        except Exception:
            logger.exception(
                "Failed to query distinct users from %s", collection_name,
            )

    if not eligible_users:
        logger.info("[NIGHTLY-ENQUEUER] No users with events today — nothing to enqueue")
        return {"users_enqueued": 0, "total_eligible": 0}

    # Generate a shared job_id for this run
    job_id = f"nightly_{now.strftime('%Y%m%d_%H%M%S')}"

    enqueued = 0
    for user_id in eligible_users:
        try:
            queue.send_nightly_job(
                user_id=user_id,
                payload={"user_id": user_id, "job_id": job_id},
            )
            enqueued += 1
        except Exception:
            logger.exception(
                "[NIGHTLY-ENQUEUER] Failed to enqueue for user %s", user_id,
            )

    logger.info(
        "[NIGHTLY-ENQUEUER] Complete: %d/%d users enqueued (job %s)",
        enqueued,
        len(eligible_users),
        job_id,
    )

    return {
        "users_enqueued": enqueued,
        "total_eligible": len(eligible_users),
        "job_id": job_id,
    }
