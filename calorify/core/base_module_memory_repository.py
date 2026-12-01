"""
BaseModuleMemoryRepository — generic CRUD operations for module memory documents.

Module memories are singletons: one document per user per module.  Unlike
events (which use ``BaseRepository`` with soft-delete and date ranges),
memory documents are upserted and never soft-deleted.

Not to be confused with ``VoiceAIMemoryRepository`` which handles the core
memory hub (one per user).  This class handles the 15 module-specific
memory documents (NutritionMemory, SleepMemory, etc.).

Subclasses set ``collection_name`` and ``entity_class``, then inherit every
standard operation.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Generic, Optional, Type, TypeVar

from bson import ObjectId
from bson.errors import InvalidId
from pymongo.database import Database
from pymongo.errors import PyMongoError

from calorify.core.base_memory import BaseModuleMemory
from calorify.core.exceptions import DatabaseError, NotFoundError

logger = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModuleMemory)


class BaseModuleMemoryRepository(Generic[M]):
    """Generic repository for one-per-user module memory documents.

    Class variables that subclasses **must** override:
        collection_name: str   — the MongoDB collection to operate on.
        entity_class: Type[M]  — the Pydantic model for documents.
    """

    collection_name: str = ""
    entity_class: Type[M]

    def __init__(self, db: Database) -> None:
        if not self.collection_name:
            raise ValueError(f"{type(self).__name__} must define 'collection_name'")
        self.db = db
        self.collection = db[self.collection_name]

    # ------------------------------------------------------------------
    # Create / Upsert
    # ------------------------------------------------------------------

    def create(self, entity: M) -> str:
        """Insert a new memory document. Returns the new document's string id."""
        try:
            doc = entity.to_mongo()
            result = self.collection.insert_one(doc)
            doc_id = str(result.inserted_id)
            logger.info(
                "Created %s for user %s",
                self.collection_name,
                entity.user_id,
            )
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to create %s: %s", self.collection_name, exc)
            raise DatabaseError(
                operation="insert_one",
                message=f"Failed to insert into {self.collection_name}",
                details={"error": str(exc)},
            ) from exc

    def upsert(self, entity: M) -> str:
        """Insert or fully replace the memory doc for a user."""
        try:
            doc = entity.to_mongo()
            result = self.collection.replace_one(
                {"user_id": entity.user_id, "module": entity.module.value},
                doc,
                upsert=True,
            )
            doc_id = str(result.upserted_id) if result.upserted_id else entity.user_id
            logger.info(
                "Upserted %s for user %s",
                self.collection_name,
                entity.user_id,
            )
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to upsert %s: %s", self.collection_name, exc)
            raise DatabaseError(
                operation="replace_one",
                message=f"Failed to upsert {self.collection_name}",
                details={"user_id": entity.user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_user(self, user_id: str) -> Optional[M]:
        """Fetch the memory document for a user. Returns None if not found."""
        try:
            doc = self.collection.find_one({"user_id": user_id})
        except PyMongoError as exc:
            logger.error(
                "Failed to get %s for user %s: %s",
                self.collection_name,
                user_id,
                exc,
            )
            raise DatabaseError(
                operation="find_one",
                message=f"Failed to fetch from {self.collection_name}",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return self.entity_class.from_mongo(doc)

    def get_by_id(self, doc_id: str) -> Optional[M]:
        """Fetch a memory document by its ``_id``."""
        try:
            oid = ObjectId(doc_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=doc_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            doc = self.collection.find_one({"_id": oid})
        except PyMongoError as exc:
            logger.error(
                "Failed to get %s by id %s: %s",
                self.collection_name,
                doc_id,
                exc,
            )
            raise DatabaseError(
                operation="find_one",
                message=f"Failed to fetch from {self.collection_name}",
                details={"doc_id": doc_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return self.entity_class.from_mongo(doc)

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, user_id: str, updates: dict[str, Any]) -> bool:
        """Apply partial updates to a user's memory. Returns True if modified."""
        updates["metadata.last_updated"] = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"user_id": user_id},
                {"$set": updates},
            )
            if result.matched_count == 0:
                logger.warning(
                    "update found no %s for user %s",
                    self.collection_name,
                    user_id,
                )
                return False
            logger.info("Updated %s for user %s", self.collection_name, user_id)
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to update %s for user %s: %s",
                self.collection_name,
                user_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message=f"Failed to update {self.collection_name}",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
