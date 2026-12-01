"""
PatternRepository — CRUD operations against the ``Pattern`` MongoDB collection.

Unlike BaseRepository (which is for event collections with soft-delete and
``event_date`` filtering), this repository is tailored for patterns which use
``invalidation.invalidated`` instead of ``deleted`` and don't have
``event_date``.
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
from calorify.app.patterns.schema import Pattern

logger = logging.getLogger(__name__)

COLLECTION_NAME = "Pattern"


class PatternRepository:
    """Repository for the ``Pattern`` collection."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def create(self, pattern: Pattern) -> str:
        """Insert a single pattern document. Returns the new document's string id."""
        try:
            doc = pattern.to_mongo()
            result = self.collection.insert_one(doc)
            pattern_id = str(result.inserted_id)
            logger.info(
                "Created Pattern document %s (pattern_id=%s)",
                pattern_id,
                pattern.pattern_id,
            )
            return pattern_id
        except PyMongoError as exc:
            logger.error("Failed to create Pattern: %s", exc)
            raise DatabaseError(
                operation="insert_one",
                message="Failed to insert into Pattern collection",
                details={"error": str(exc)},
            ) from exc

    def create_many(self, patterns: list[Pattern]) -> list[str]:
        """Insert multiple pattern documents. Returns list of string ids."""
        if not patterns:
            return []
        try:
            docs = [p.to_mongo() for p in patterns]
            result = self.collection.insert_many(docs)
            ids = [str(oid) for oid in result.inserted_ids]
            logger.info("Created %d Pattern documents", len(ids))
            return ids
        except PyMongoError as exc:
            logger.error("Failed to create_many Patterns: %s", exc)
            raise DatabaseError(
                operation="insert_many",
                message="Failed to bulk insert into Pattern collection",
                details={"count": len(patterns), "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_id(self, pattern_oid: str) -> Optional[Pattern]:
        """Fetch a single non-invalidated pattern by its ``_id``."""
        try:
            oid = ObjectId(pattern_oid)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Pattern",
                entity_id=pattern_oid,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            doc = self.collection.find_one({
                "_id": oid,
                "invalidation.invalidated": {"$ne": True},
            })
        except PyMongoError as exc:
            logger.error("Failed to get_by_id in Pattern: %s", exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch from Pattern collection",
                details={"pattern_oid": pattern_oid, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return Pattern.from_mongo(doc)

    def get_by_user(self, user_id: str) -> list[Pattern]:
        """Fetch all non-invalidated patterns for a user."""
        try:
            cursor = self.collection.find({
                "user_id": user_id,
                "invalidation.invalidated": {"$ne": True},
            }).sort("created_at", -1)
            return [Pattern.from_mongo(doc) for doc in cursor]
        except PyMongoError as exc:
            logger.error("Failed to get_by_user in Pattern: %s", exc)
            raise DatabaseError(
                operation="find",
                message="Failed to query Pattern collection",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def get_active_by_user(self, user_id: str) -> list[Pattern]:
        """Fetch active, non-invalidated patterns for a user."""
        try:
            cursor = self.collection.find({
                "user_id": user_id,
                "state": "active",
                "invalidation.invalidated": {"$ne": True},
            }).sort("relevance_score", -1)
            return [Pattern.from_mongo(doc) for doc in cursor]
        except PyMongoError as exc:
            logger.error("Failed to get_active_by_user in Pattern: %s", exc)
            raise DatabaseError(
                operation="find",
                message="Failed to query active patterns",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def get_by_type(self, user_id: str, pattern_type: str) -> list[Pattern]:
        """Fetch non-invalidated patterns of a specific type for a user."""
        try:
            cursor = self.collection.find({
                "user_id": user_id,
                "pattern_type": pattern_type,
                "invalidation.invalidated": {"$ne": True},
            }).sort("created_at", -1)
            return [Pattern.from_mongo(doc) for doc in cursor]
        except PyMongoError as exc:
            logger.error("Failed to get_by_type in Pattern: %s", exc)
            raise DatabaseError(
                operation="find",
                message=f"Failed to query patterns of type {pattern_type}",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, pattern_oid: str, updates: dict[str, Any]) -> bool:
        """Apply partial updates to a pattern. Returns True if a doc was modified."""
        try:
            oid = ObjectId(pattern_oid)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Pattern",
                entity_id=pattern_oid,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        updates["updated_at"] = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"_id": oid, "invalidation.invalidated": {"$ne": True}},
                {"$set": updates},
            )
            if result.matched_count == 0:
                logger.warning("update found no matching Pattern %s", pattern_oid)
                return False
            logger.info("Updated Pattern %s", pattern_oid)
            return True
        except PyMongoError as exc:
            logger.error("Failed to update Pattern %s: %s", pattern_oid, exc)
            raise DatabaseError(
                operation="update_one",
                message="Failed to update Pattern",
                details={"pattern_oid": pattern_oid, "error": str(exc)},
            ) from exc

    def invalidate(self, pattern_oid: str, reason: str) -> bool:
        """Mark a pattern as invalidated."""
        return self.update(pattern_oid, {
            "invalidation.invalidated": True,
            "invalidation.invalidation_reason": reason,
            "invalidation.invalidated_at": datetime.now(timezone.utc),
            "state": "expired",
        })

    # ------------------------------------------------------------------
    # Count
    # ------------------------------------------------------------------

    def count(self, query: dict[str, Any] | None = None) -> int:
        """Count non-invalidated patterns matching *query*."""
        effective_query = dict(query) if query else {}
        effective_query.setdefault("invalidation.invalidated", {"$ne": True})
        try:
            return self.collection.count_documents(effective_query)
        except PyMongoError as exc:
            logger.error("Failed to count in Pattern: %s", exc)
            raise DatabaseError(
                operation="count_documents",
                message="Failed to count in Pattern collection",
                details={"error": str(exc)},
            ) from exc
