"""
BaseRepository — generic CRUD operations against a single MongoDB collection.

Subclasses set ``collection_name`` and ``entity_class``, then inherit every
standard operation.  All public methods translate pymongo errors into
``DatabaseError`` so callers never need to handle raw driver exceptions.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Generic, Optional, Type, TypeVar

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database
from pymongo.errors import PyMongoError

from calorify.core.base_event import BaseEvent
from calorify.core.exceptions import DatabaseError, NotFoundError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseEvent)


class BaseRepository(Generic[T]):
    """Generic repository providing CRUD for one MongoDB collection.

    Class variables that subclasses **must** override:
        collection_name: str   — the MongoDB collection to operate on.
        entity_class: Type[T]  — the Pydantic model for documents.
    """

    collection_name: str = ""
    entity_class: Type[T]

    def __init__(self, db: Database) -> None:
        if not self.collection_name:
            raise ValueError(f"{type(self).__name__} must define 'collection_name'")
        self.db = db
        self.collection = db[self.collection_name]

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def create(self, entity: T) -> str:
        """Insert a single document. Returns the new document's string id."""
        try:
            doc = entity.to_mongo()
            result = self.collection.insert_one(doc)
            entity_id = str(result.inserted_id)
            logger.info(
                "Created %s document %s in %s",
                type(entity).__name__,
                entity_id,
                self.collection_name,
            )
            return entity_id
        except PyMongoError as exc:
            logger.error(
                "Failed to create document in %s: %s",
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="insert_one",
                message=f"Failed to insert into {self.collection_name}",
                details={"error": str(exc)},
            ) from exc

    def create_many(self, entities: list[T]) -> list[str]:
        """Insert multiple documents. Returns list of string ids."""
        if not entities:
            return []
        try:
            docs = [e.to_mongo() for e in entities]
            result = self.collection.insert_many(docs)
            ids = [str(oid) for oid in result.inserted_ids]
            logger.info(
                "Created %d documents in %s",
                len(ids),
                self.collection_name,
            )
            return ids
        except PyMongoError as exc:
            logger.error(
                "Failed to create_many in %s: %s",
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="insert_many",
                message=f"Failed to bulk insert into {self.collection_name}",
                details={"count": len(entities), "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_id(self, entity_id: str) -> Optional[T]:
        """Fetch a single non-deleted document by its ``_id``."""
        try:
            oid = ObjectId(entity_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=entity_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            doc = self.collection.find_one({"_id": oid, "deleted": False})
        except PyMongoError as exc:
            logger.error(
                "Failed to get_by_id in %s: %s",
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="find_one",
                message=f"Failed to fetch from {self.collection_name}",
                details={"entity_id": entity_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return self.entity_class.from_mongo(doc)

    def get_by_user(
        self,
        user_id: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: int = 50,
        skip: int = 0,
    ) -> list[T]:
        """Fetch non-deleted documents for a user, optionally filtered by date range."""
        query: dict[str, Any] = {"user_id": user_id, "deleted": False}

        if start_date or end_date:
            date_filter: dict[str, Any] = {}
            if start_date:
                date_filter["$gte"] = start_date
            if end_date:
                date_filter["$lte"] = end_date
            query["event_date"] = date_filter

        try:
            cursor = self.collection.find(query).sort("event_date", -1).skip(skip).limit(limit)
            results = [self.entity_class.from_mongo(doc) for doc in cursor]
            logger.debug(
                "get_by_user returned %d docs from %s for user %s",
                len(results),
                self.collection_name,
                user_id,
            )
            return results
        except PyMongoError as exc:
            logger.error(
                "Failed to get_by_user in %s: %s",
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="find",
                message=f"Failed to query {self.collection_name}",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, entity_id: str, updates: dict[str, Any]) -> bool:
        """Apply partial updates to a document. Returns True if a doc was modified."""
        try:
            oid = ObjectId(entity_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=entity_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        updates["updated_at"] = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"_id": oid, "deleted": False},
                {"$set": updates},
            )
            if result.matched_count == 0:
                logger.warning(
                    "update found no matching document %s in %s",
                    entity_id,
                    self.collection_name,
                )
                return False
            logger.info(
                "Updated document %s in %s",
                entity_id,
                self.collection_name,
            )
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to update %s in %s: %s",
                entity_id,
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message=f"Failed to update {self.collection_name}",
                details={"entity_id": entity_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Delete (soft)
    # ------------------------------------------------------------------

    def soft_delete(self, entity_id: str) -> bool:
        """Mark a document as deleted. Returns True if a doc was modified."""
        return self.update(entity_id, {"deleted": True})

    # ------------------------------------------------------------------
    # Counting
    # ------------------------------------------------------------------

    def count(self, query: dict[str, Any] | None = None) -> int:
        """Count documents matching *query* (defaults to all non-deleted)."""
        effective_query = dict(query) if query else {}
        effective_query.setdefault("deleted", False)
        try:
            total = self.collection.count_documents(effective_query)
            return total
        except PyMongoError as exc:
            logger.error(
                "Failed to count in %s: %s",
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="count_documents",
                message=f"Failed to count in {self.collection_name}",
                details={"error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Processing helpers
    # ------------------------------------------------------------------

    def mark_processed(self, event_ids: list[str]) -> int:
        """Set ``processed=True`` for a batch of events. Returns modified count."""
        if not event_ids:
            return 0

        try:
            oids = [ObjectId(eid) for eid in event_ids]
        except (InvalidId, TypeError) as exc:
            raise DatabaseError(
                operation="mark_processed",
                message="One or more event_ids have invalid ObjectId format",
                details={"event_ids": event_ids, "error": str(exc)},
            ) from exc

        now = datetime.now(timezone.utc)
        try:
            result = self.collection.update_many(
                {"_id": {"$in": oids}},
                {"$set": {"processed": True, "updated_at": now}},
            )
            logger.info(
                "Marked %d/%d events as processed in %s",
                result.modified_count,
                len(event_ids),
                self.collection_name,
            )
            return result.modified_count
        except PyMongoError as exc:
            logger.error(
                "Failed to mark_processed in %s: %s",
                self.collection_name,
                exc,
            )
            raise DatabaseError(
                operation="update_many",
                message=f"Failed to mark events processed in {self.collection_name}",
                details={"event_ids": event_ids, "error": str(exc)},
            ) from exc
