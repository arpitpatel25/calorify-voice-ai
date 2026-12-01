"""
Sleep repository — CRUD operations against the ``SleepEvent`` collection.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from calorify.core.base_repository import BaseRepository
from calorify.app.sleep.schema import SleepEvent

logger = logging.getLogger(__name__)


class SleepRepository(BaseRepository[SleepEvent]):
    """Repository for sleep events."""

    collection_name: str = "SleepEvent"
    entity_class = SleepEvent

    def find_main_sleep_for_date(
        self,
        user_id: str,
        event_date: datetime,
    ) -> Optional[SleepEvent]:
        """Find an existing main (non-nap) sleep event for the same calendar day.

        Sleep crosses midnight, so we match on the calendar day of
        ``event_date`` using a full-day window (00:00 to 23:59:59 UTC on
        that date). This is deliberately broad — two events whose
        ``event_date`` falls on the same UTC day are considered the same
        night's sleep.

        Returns the existing event if found, ``None`` otherwise.
        """
        day_start = event_date.replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        day_end = day_start + timedelta(days=1)

        doc = self.collection.find_one(
            {
                "user_id": user_id,
                "event_date": {"$gte": day_start, "$lt": day_end},
                "deleted": {"$ne": True},
                # Main sleep: nap is either False or absent/null
                "nap": {"$ne": True},
            },
            sort=[("created_at", -1)],
        )

        if doc is None:
            return None

        return SleepEvent.from_mongo(doc)
