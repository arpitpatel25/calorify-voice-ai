"""
VoiceAIMemoryRepository — CRUD operations for the ``VoiceAIMemory`` collection.

One document per user. Uses upsert for create/update since the document is
a singleton per user_id.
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
from calorify.app.voice_ai_memory.schema import VoiceAIMemory

logger = logging.getLogger(__name__)

COLLECTION_NAME = "VoiceAIMemory"


class VoiceAIMemoryRepository:
    """Repository for the ``VoiceAIMemory`` collection."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    # ------------------------------------------------------------------
    # Create / Upsert
    # ------------------------------------------------------------------

    def create(self, memory: VoiceAIMemory) -> str:
        """Insert a new VoiceAIMemory document. Returns the new document's string id."""
        try:
            doc = memory.to_mongo()
            result = self.collection.insert_one(doc)
            doc_id = str(result.inserted_id)
            logger.info("Created VoiceAIMemory for user %s", memory.user_id)
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to create VoiceAIMemory: %s", exc)
            raise DatabaseError(
                operation="insert_one",
                message="Failed to insert into VoiceAIMemory collection",
                details={"error": str(exc)},
            ) from exc

    def upsert(self, memory: VoiceAIMemory) -> str:
        """Insert or fully replace the VoiceAIMemory doc for a user."""
        try:
            doc = memory.to_mongo()
            result = self.collection.replace_one(
                {"user_id": memory.user_id},
                doc,
                upsert=True,
            )
            doc_id = str(result.upserted_id) if result.upserted_id else memory.user_id
            logger.info("Upserted VoiceAIMemory for user %s", memory.user_id)
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to upsert VoiceAIMemory: %s", exc)
            raise DatabaseError(
                operation="replace_one",
                message="Failed to upsert VoiceAIMemory",
                details={"user_id": memory.user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_user(self, user_id: str) -> Optional[VoiceAIMemory]:
        """Fetch the VoiceAIMemory document for a user. Returns None if not found."""
        try:
            doc = self.collection.find_one({"user_id": user_id})
        except PyMongoError as exc:
            logger.error("Failed to get VoiceAIMemory for user %s: %s", user_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch from VoiceAIMemory collection",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return VoiceAIMemory.from_mongo(doc)

    def get_by_id(self, doc_id: str) -> Optional[VoiceAIMemory]:
        """Fetch a VoiceAIMemory document by its ``_id``."""
        try:
            oid = ObjectId(doc_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="VoiceAIMemory",
                entity_id=doc_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            doc = self.collection.find_one({"_id": oid})
        except PyMongoError as exc:
            logger.error("Failed to get VoiceAIMemory by id %s: %s", doc_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch from VoiceAIMemory collection",
                details={"doc_id": doc_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return VoiceAIMemory.from_mongo(doc)

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, user_id: str, updates: dict[str, Any]) -> bool:
        """Apply partial updates to a user's VoiceAIMemory. Returns True if modified."""
        updates["metadata.last_updated"] = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"user_id": user_id},
                {"$set": updates},
            )
            if result.matched_count == 0:
                logger.warning("update found no VoiceAIMemory for user %s", user_id)
                return False
            logger.info("Updated VoiceAIMemory for user %s", user_id)
            return True
        except PyMongoError as exc:
            logger.error("Failed to update VoiceAIMemory for user %s: %s", user_id, exc)
            raise DatabaseError(
                operation="update_one",
                message="Failed to update VoiceAIMemory",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------

    def delete_by_user(self, user_id: str) -> bool:
        """Delete the VoiceAIMemory document for a user. Returns True if deleted."""
        try:
            result = self.collection.delete_one({"user_id": user_id})
            if result.deleted_count == 0:
                return False
            logger.info("Deleted VoiceAIMemory for user %s", user_id)
            return True
        except PyMongoError as exc:
            logger.error("Failed to delete VoiceAIMemory for user %s: %s", user_id, exc)
            raise DatabaseError(
                operation="delete_one",
                message="Failed to delete VoiceAIMemory",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
