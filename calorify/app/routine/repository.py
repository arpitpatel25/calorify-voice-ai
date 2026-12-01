"""
RoutineRepository — CRUD operations for the ``Routine`` collection.

Follows the Conversation repository pattern: custom repository (not
BaseRepository) with domain-specific methods.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database
from pymongo.errors import PyMongoError

from calorify.core.exceptions import DatabaseError, NotFoundError
from calorify.app.routine.schema import Routine

logger = logging.getLogger(__name__)

COLLECTION_NAME = "Routine"


class RoutineRepository:
    """Repository for the ``Routine`` collection."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def create(self, routine: Routine) -> str:
        """Insert a new Routine document. Returns the new document's string id."""
        try:
            doc = routine.to_mongo()
            result = self.collection.insert_one(doc)
            doc_id = str(result.inserted_id)
            logger.info(
                "Created Routine %s '%s' for user %s",
                doc_id,
                routine.name,
                routine.user_id,
            )
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to create Routine: %s", exc)
            raise DatabaseError(
                operation="insert_one",
                message="Failed to insert into Routine collection",
                details={"error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_id(self, routine_id: str) -> Optional[Routine]:
        """Fetch a single routine by its ``_id``."""
        try:
            oid = ObjectId(routine_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Routine",
                entity_id=routine_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            doc = self.collection.find_one({"_id": oid})
        except PyMongoError as exc:
            logger.error("Failed to get Routine %s: %s", routine_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch from Routine collection",
                details={"routine_id": routine_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return Routine.from_mongo(doc)

    def get_by_user(
        self,
        user_id: str,
        *,
        include_archived: bool = False,
        tag: Optional[str] = None,
        limit: int = 50,
        skip: int = 0,
    ) -> list[Routine]:
        """Fetch routines for a user, most recently used first.

        Args:
            user_id: The routine owner.
            include_archived: If False (default), exclude archived routines.
            tag: Optional tag filter (e.g. "monday", "push").
            limit: Max results.
            skip: Pagination offset.
        """
        query: dict[str, Any] = {"user_id": user_id}
        if not include_archived:
            query["is_archived"] = False
        if tag:
            query["tags"] = tag

        try:
            cursor = (
                self.collection.find(query)
                .sort("last_used_at", -1)
                .skip(skip)
                .limit(limit)
            )
            return [Routine.from_mongo(doc) for doc in cursor]
        except PyMongoError as exc:
            logger.error(
                "Failed to get routines for user %s: %s", user_id, exc
            )
            raise DatabaseError(
                operation="find",
                message="Failed to query Routine collection",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, routine_id: str, updates: dict[str, Any]) -> bool:
        """Apply partial updates to a routine. Returns True if modified."""
        try:
            oid = ObjectId(routine_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Routine",
                entity_id=routine_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        updates["updated_at"] = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"_id": oid},
                {"$set": updates},
            )
            if result.matched_count == 0:
                logger.warning("update found no Routine %s", routine_id)
                return False
            logger.info("Updated Routine %s", routine_id)
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to update Routine %s: %s", routine_id, exc
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to update Routine",
                details={"routine_id": routine_id, "error": str(exc)},
            ) from exc

    def replace(self, routine_id: str, routine: Routine) -> bool:
        """Full replacement of a routine document (for edit/reorder operations).

        Preserves ``_id``, ``user_id``, ``created_at``, and usage stats.
        Updates ``updated_at`` automatically.
        """
        try:
            oid = ObjectId(routine_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Routine",
                entity_id=routine_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        doc = routine.to_mongo()
        doc.pop("_id", None)
        doc["updated_at"] = datetime.now(timezone.utc)

        try:
            result = self.collection.replace_one(
                {"_id": oid},
                {**doc, "_id": oid},
            )
            if result.matched_count == 0:
                logger.warning("replace found no Routine %s", routine_id)
                return False
            logger.info("Replaced Routine %s", routine_id)
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to replace Routine %s: %s", routine_id, exc
            )
            raise DatabaseError(
                operation="replace_one",
                message="Failed to replace Routine",
                details={"routine_id": routine_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Archive (soft delete)
    # ------------------------------------------------------------------

    def archive(self, routine_id: str) -> bool:
        """Soft-delete a routine by setting ``is_archived = True``."""
        return self.update(routine_id, {"is_archived": True})

    def unarchive(self, routine_id: str) -> bool:
        """Restore an archived routine."""
        return self.update(routine_id, {"is_archived": False})

    # ------------------------------------------------------------------
    # Usage tracking
    # ------------------------------------------------------------------

    def record_usage(self, routine_id: str) -> bool:
        """Increment ``times_completed`` and update ``last_used_at``.

        Called when an assist-mode session using this routine completes.
        """
        try:
            oid = ObjectId(routine_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Routine",
                entity_id=routine_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        now = datetime.now(timezone.utc)
        try:
            result = self.collection.update_one(
                {"_id": oid},
                {
                    "$inc": {"times_completed": 1},
                    "$set": {
                        "last_used_at": now,
                        "updated_at": now,
                    },
                },
            )
            if result.matched_count == 0:
                logger.warning("record_usage found no Routine %s", routine_id)
                return False
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to record usage for Routine %s: %s", routine_id, exc
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to record routine usage",
                details={"routine_id": routine_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # PR updates
    # ------------------------------------------------------------------

    def update_step_pr(
        self,
        routine_id: str,
        step_id: str,
        pr_data: dict[str, Any],
    ) -> bool:
        """Update the PR on a specific step within a routine.

        Uses positional array filters to target the exact step by ``step_id``.
        """
        try:
            oid = ObjectId(routine_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Routine",
                entity_id=routine_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        now = datetime.now(timezone.utc)
        try:
            result = self.collection.update_one(
                {"_id": oid, "blocks.steps.step_id": step_id},
                {
                    "$set": {
                        "blocks.$[].steps.$[step].pr": pr_data,
                        "updated_at": now,
                    },
                },
                array_filters=[{"step.step_id": step_id}],
            )
            if result.matched_count == 0:
                logger.warning(
                    "update_step_pr found no Routine %s / step %s",
                    routine_id,
                    step_id,
                )
                return False
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to update PR for Routine %s step %s: %s",
                routine_id,
                step_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to update step PR",
                details={
                    "routine_id": routine_id,
                    "step_id": step_id,
                    "error": str(exc),
                },
            ) from exc
