"""
UserActivePatternsRepository — CRUD for the ``UserActivePatterns`` collection.

One document per user. The document holds an array of active pattern instances.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database
from pymongo.errors import PyMongoError

from calorify.core.exceptions import DatabaseError
from calorify.app.patterns.active_patterns_schema import (
    ActivePatternInstance,
    UserActivePatterns,
)

logger = logging.getLogger(__name__)

COLLECTION_NAME = "UserActivePatterns"


class UserActivePatternsRepository:
    """Repository for the ``UserActivePatterns`` collection."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_user(self, user_id: str) -> Optional[UserActivePatterns]:
        """Fetch the user's active patterns document. Returns None if not found."""
        try:
            doc = self.collection.find_one({"user_id": user_id})
            if doc is None:
                return None
            return UserActivePatterns.from_mongo(doc)
        except PyMongoError as exc:
            logger.error("Failed to fetch UserActivePatterns for %s: %s", user_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch UserActivePatterns",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def get_or_create(self, user_id: str) -> UserActivePatterns:
        """Fetch or create the user's active patterns document."""
        existing = self.get_by_user(user_id)
        if existing is not None:
            return existing

        # Create a new empty document
        new_doc = UserActivePatterns(user_id=user_id)
        try:
            result = self.collection.insert_one(new_doc.to_mongo())
            new_doc.id = str(result.inserted_id)
            logger.info("Created UserActivePatterns for user %s", user_id)
            return new_doc
        except PyMongoError as exc:
            # Might have been created by another process — try fetching again
            existing = self.get_by_user(user_id)
            if existing is not None:
                return existing
            raise DatabaseError(
                operation="insert_one",
                message="Failed to create UserActivePatterns",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Add Instance
    # ------------------------------------------------------------------

    def add_instance(self, user_id: str, instance: ActivePatternInstance) -> bool:
        """Add a new active pattern instance to the user's document.

        Uses upsert so the document is created if it doesn't exist.
        Returns True if the operation succeeded.
        """
        now = datetime.now(timezone.utc)
        instance_dict = instance.model_dump()

        # Serialise any enum values
        _serialise_dict_enums(instance_dict)

        try:
            result = self.collection.update_one(
                {"user_id": user_id},
                {
                    "$push": {"active_patterns": instance_dict},
                    "$inc": {"metadata.total_active_patterns": 1},
                    "$set": {
                        "metadata.last_updated": now,
                        "updated_at": now,
                    },
                    "$setOnInsert": {
                        "user_id": user_id,
                        "created_at": now,
                    },
                },
                upsert=True,
            )
            logger.info(
                "Added pattern instance %s for user %s",
                instance.instance_id,
                user_id,
            )
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to add instance %s for user %s: %s",
                instance.instance_id,
                user_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to add active pattern instance",
                details={
                    "user_id": user_id,
                    "instance_id": instance.instance_id,
                    "error": str(exc),
                },
            ) from exc

    # ------------------------------------------------------------------
    # Update Instance
    # ------------------------------------------------------------------

    def update_instance(
        self,
        user_id: str,
        instance_id: str,
        updates: dict[str, Any],
    ) -> bool:
        """Update a specific instance within the active_patterns array.

        Uses positional operator ($) to target the matching instance.
        Returns True if a document was modified.
        """
        now = datetime.now(timezone.utc)

        # Build the $set operations with array positional operator
        set_ops: dict[str, Any] = {
            "active_patterns.$.last_updated": now,
            "metadata.last_updated": now,
            "updated_at": now,
        }
        for key, value in updates.items():
            set_ops[f"active_patterns.$.{key}"] = value

        try:
            result = self.collection.update_one(
                {
                    "user_id": user_id,
                    "active_patterns.instance_id": instance_id,
                },
                {"$set": set_ops},
            )
            if result.matched_count == 0:
                logger.warning(
                    "No matching instance %s for user %s",
                    instance_id,
                    user_id,
                )
                return False
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to update instance %s for user %s: %s",
                instance_id,
                user_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to update active pattern instance",
                details={
                    "user_id": user_id,
                    "instance_id": instance_id,
                    "error": str(exc),
                },
            ) from exc

    # ------------------------------------------------------------------
    # Push to daily_logs
    # ------------------------------------------------------------------

    def push_daily_log(
        self,
        user_id: str,
        instance_id: str,
        log_entry: dict[str, Any],
    ) -> bool:
        """Append a daily log entry to a specific instance."""
        now = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {
                    "user_id": user_id,
                    "active_patterns.instance_id": instance_id,
                },
                {
                    "$push": {"active_patterns.$.daily_logs": log_entry},
                    "$set": {
                        "active_patterns.$.last_updated": now,
                        "metadata.last_updated": now,
                        "updated_at": now,
                    },
                },
            )
            return result.matched_count > 0
        except PyMongoError as exc:
            logger.error(
                "Failed to push daily log for instance %s: %s",
                instance_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to push daily log",
                details={
                    "user_id": user_id,
                    "instance_id": instance_id,
                    "error": str(exc),
                },
            ) from exc

    # ------------------------------------------------------------------
    # Remove completed/expired instances
    # ------------------------------------------------------------------

    def remove_instance(self, user_id: str, instance_id: str) -> bool:
        """Remove a specific instance from the active_patterns array."""
        now = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"user_id": user_id},
                {
                    "$pull": {
                        "active_patterns": {"instance_id": instance_id},
                    },
                    "$inc": {"metadata.total_active_patterns": -1},
                    "$set": {
                        "metadata.last_updated": now,
                        "updated_at": now,
                    },
                },
            )
            return result.modified_count > 0
        except PyMongoError as exc:
            logger.error(
                "Failed to remove instance %s for user %s: %s",
                instance_id,
                user_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to remove active pattern instance",
                details={
                    "user_id": user_id,
                    "instance_id": instance_id,
                    "error": str(exc),
                },
            ) from exc


def _serialise_dict_enums(data: Any) -> None:
    """Recursively convert Enum values in a dict to strings."""
    if isinstance(data, dict):
        for key, value in data.items():
            if hasattr(value, "value") and not isinstance(value, (str, int, float, bool)):
                data[key] = value.value
            elif isinstance(value, (dict, list)):
                _serialise_dict_enums(value)
    elif isinstance(data, list):
        for i, item in enumerate(data):
            if isinstance(item, dict):
                _serialise_dict_enums(item)
            elif hasattr(item, "value") and not isinstance(item, (str, int, float, bool)):
                data[i] = item.value
