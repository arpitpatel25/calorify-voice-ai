"""Repository for DailyProteinTracking collection."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)


class ProteinRepository:
    """CRUD for DailyProteinTracking documents."""

    collection_name = "DailyProteinTracking"

    def __init__(self, db: Any):
        self.db = db
        self.collection = db[self.collection_name]

    def get_today(self, user_id: str, date: str) -> Optional[dict]:
        return self.collection.find_one({"user_id": user_id, "date": date})

    def get_history(
        self, user_id: str, cutoff_date: str,
    ) -> list[dict]:
        """Fetch recent daily protein records, sorted oldest first.

        ``cutoff_date`` is a ``YYYY-MM-DD`` string in the user's local
        timezone (computed by the service layer). The repository only
        does the Mongo query — it never computes "today" itself, because
        it has no access to ``User.timezone``.
        """
        return list(
            self.collection.find(
                {"user_id": user_id, "date": {"$gte": cutoff_date}},
                sort=[("date", 1)],
            )
        )

    def set_target(self, user_id: str, target_g: float, today: str) -> None:
        """Set protein target for the current day record + user profile.

        ``today`` is a ``YYYY-MM-DD`` string in the user's local timezone
        (computed by the service layer). All daily-bucket writes in this
        repo must be keyed by the user-local date to match what the home
        screen reads via ``get_protein_progress``.
        """
        now = datetime.now(timezone.utc)

        # Update today's record (or create it)
        self.collection.update_one(
            {"user_id": user_id, "date": today},
            {
                "$set": {
                    "target_protein_g": target_g,
                    "updated_at": now,
                },
                "$setOnInsert": {
                    "user_id": user_id,
                    "date": today,
                    "total_protein_g": 0,
                    "target_met": False,
                    "meal_entries": [],
                    "created_at": now,
                },
            },
            upsert=True,
        )

        # Re-check target_met
        doc = self.collection.find_one({"user_id": user_id, "date": today})
        if doc and doc["total_protein_g"] >= target_g:
            self.collection.update_one(
                {"_id": doc["_id"]},
                {"$set": {"target_met": True}},
            )
        elif doc:
            self.collection.update_one(
                {"_id": doc["_id"]},
                {"$set": {"target_met": False}},
            )

        # Store on user profile for future days
        self.db["UserProteinTarget"].update_one(
            {"user_id": user_id},
            {"$set": {"target_protein_g": target_g, "updated_at": now}},
            upsert=True,
        )

    def get_target(self, user_id: str) -> Optional[float]:
        """Get the user's stored protein target."""
        doc = self.db["UserProteinTarget"].find_one({"user_id": user_id})
        return doc["target_protein_g"] if doc else None

    def add_meal_protein(
        self, user_id: str, date: str, event_id: str, protein_g: float,
    ) -> None:
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"user_id": user_id, "date": date},
            {
                "$push": {
                    "meal_entries": {
                        "event_id": event_id,
                        "protein_g": protein_g,
                        "added_at": now,
                    },
                },
                "$inc": {"total_protein_g": protein_g},
                "$set": {"updated_at": now},
                "$setOnInsert": {
                    "user_id": user_id,
                    "date": date,
                    "target_protein_g": self.get_target(user_id),
                    "target_met": False,
                    "created_at": now,
                },
            },
            upsert=True,
        )
        # Check if target met
        doc = self.collection.find_one({"user_id": user_id, "date": date})
        if (
            doc
            and doc.get("target_protein_g")
            and doc["total_protein_g"] >= doc["target_protein_g"]
        ):
            self.collection.update_one(
                {"_id": doc["_id"]},
                {"$set": {"target_met": True}},
            )

    def remove_meal_protein(
        self, user_id: str, date: str, event_id: str,
    ) -> None:
        doc = self.collection.find_one({"user_id": user_id, "date": date})
        if not doc:
            return
        entry = next(
            (e for e in doc.get("meal_entries", []) if e["event_id"] == event_id),
            None,
        )
        if entry:
            self.collection.update_one(
                {"_id": doc["_id"]},
                {
                    "$pull": {"meal_entries": {"event_id": event_id}},
                    "$inc": {"total_protein_g": -entry["protein_g"]},
                    "$set": {
                        "updated_at": datetime.now(timezone.utc),
                        "target_met": False,
                    },
                },
            )
