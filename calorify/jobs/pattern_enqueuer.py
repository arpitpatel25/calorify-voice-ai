"""
Pattern Discovery Enqueuer — cron-triggered Lambda that finds eligible users
and pushes one SQS message per user to ``calorify-patterns-{stage}.fifo``.

Schedule: Weekly (per IMPLEMENTATION_PLAN.md / SYSTEM_DESIGN.md).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from calorify.core.database import get_db
from calorify.core.queue import SQSClient
from calorify.core.utils import utcnow
from calorify.workers.pattern_worker import EVENT_COLLECTIONS

logger = logging.getLogger(__name__)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Cron entry point — find eligible users and enqueue pattern discovery jobs."""
    db = get_db()
    queue = SQSClient()
    eight_days_ago = utcnow() - timedelta(days=8)

    # Find users who have events in the last 8 days across any collection
    eligible_users: set[str] = set()
    for ec in EVENT_COLLECTIONS:
        try:
            collection = db[ec["collection"]]
            user_ids = collection.distinct(
                "user_id",
                {"event_date": {"$gte": eight_days_ago}, "deleted": False},
            )
            eligible_users.update(str(uid) for uid in user_ids)
        except Exception:
            logger.exception(
                "Failed to query distinct users from %s", ec["collection"]
            )

    if not eligible_users:
        logger.info("No eligible users found — nothing to enqueue")
        return {"users_enqueued": 0}

    # Generate a shared job_id for this run
    job_id = f"pattern_discovery_{utcnow().strftime('%Y%m%d_%H%M%S')}"

    enqueued = 0
    for user_id in eligible_users:
        try:
            queue.send_pattern_job(
                user_id=user_id,
                payload={"user_id": user_id, "job_id": job_id},
            )
            enqueued += 1
        except Exception:
            logger.exception(
                "Failed to enqueue pattern job for user %s", user_id
            )

    logger.info(
        "Pattern enqueuer complete: %d/%d users enqueued (job %s)",
        enqueued,
        len(eligible_users),
        job_id,
    )

    return {
        "users_enqueued": enqueued,
        "total_eligible": len(eligible_users),
        "job_id": job_id,
    }
