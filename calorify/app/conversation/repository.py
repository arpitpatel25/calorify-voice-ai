"""
ConversationRepository — CRUD operations for the ``Conversation`` collection.

One document per conversation. Conversations are never soft-deleted — they
are permanent records of every interaction.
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
from calorify.app.conversation.schema import Conversation

logger = logging.getLogger(__name__)

COLLECTION_NAME = "Conversation"


class ConversationRepository:
    """Repository for the ``Conversation`` collection."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------

    def create(self, conversation: Conversation) -> str:
        """Insert a new Conversation document. Returns the new document's string id."""
        try:
            doc = conversation.to_mongo()
            result = self.collection.insert_one(doc)
            doc_id = str(result.inserted_id)
            logger.info(
                "Created Conversation %s for user %s",
                doc_id,
                conversation.user_id,
            )
            return doc_id
        except PyMongoError as exc:
            logger.error("Failed to create Conversation: %s", exc)
            raise DatabaseError(
                operation="insert_one",
                message="Failed to insert into Conversation collection",
                details={"error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def get_by_id(self, conversation_id: str) -> Optional[Conversation]:
        """Fetch a single conversation by its ``_id``."""
        try:
            oid = ObjectId(conversation_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Conversation",
                entity_id=conversation_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            doc = self.collection.find_one({"_id": oid})
        except PyMongoError as exc:
            logger.error("Failed to get Conversation %s: %s", conversation_id, exc)
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch from Conversation collection",
                details={"conversation_id": conversation_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return Conversation.from_mongo(doc)

    def get_by_user(
        self,
        user_id: str,
        limit: int = 20,
        skip: int = 0,
    ) -> list[Conversation]:
        """Fetch conversations for a user, most recent first."""
        try:
            cursor = (
                self.collection.find({"user_id": user_id})
                .sort("started_at", -1)
                .skip(skip)
                .limit(limit)
            )
            return [Conversation.from_mongo(doc) for doc in cursor]
        except PyMongoError as exc:
            logger.error(
                "Failed to get conversations for user %s: %s", user_id, exc
            )
            raise DatabaseError(
                operation="find",
                message="Failed to query Conversation collection",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

    def get_active_by_user(self, user_id: str) -> Optional[Conversation]:
        """Fetch the currently active conversation for a user, if any."""
        try:
            doc = self.collection.find_one({
                "user_id": user_id,
                "status": "active",
            })
        except PyMongoError as exc:
            logger.error(
                "Failed to get active conversation for user %s: %s", user_id, exc
            )
            raise DatabaseError(
                operation="find_one",
                message="Failed to query active conversation",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc

        if doc is None:
            return None
        return Conversation.from_mongo(doc)

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def update(self, conversation_id: str, updates: dict[str, Any]) -> bool:
        """Apply partial updates to a conversation. Returns True if modified."""
        try:
            oid = ObjectId(conversation_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Conversation",
                entity_id=conversation_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        updates["updated_at"] = datetime.now(timezone.utc)

        try:
            result = self.collection.update_one(
                {"_id": oid},
                {"$set": updates},
            )
            if result.matched_count == 0:
                logger.warning(
                    "update found no Conversation %s", conversation_id
                )
                return False
            logger.info("Updated Conversation %s", conversation_id)
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to update Conversation %s: %s", conversation_id, exc
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to update Conversation",
                details={"conversation_id": conversation_id, "error": str(exc)},
            ) from exc

    def append_speech_chunk(self, conversation_id: str, chunk: dict[str, Any]) -> bool:
        """Append a speech chunk to the transcript and increment counters."""
        try:
            oid = ObjectId(conversation_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Conversation",
                entity_id=conversation_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            result = self.collection.update_one(
                {"_id": oid},
                {
                    "$push": {"transcript.speech_chunks": chunk},
                    "$inc": {"transcript.total_chunks": 1},
                    "$set": {"updated_at": datetime.now(timezone.utc)},
                },
            )
            return result.matched_count > 0
        except PyMongoError as exc:
            logger.error(
                "Failed to append speech chunk to Conversation %s: %s",
                conversation_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to append speech chunk",
                details={"conversation_id": conversation_id, "error": str(exc)},
            ) from exc

    def end_conversation(
        self,
        conversation_id: str,
        status: str = "completed",
        metrics: Optional[dict[str, Any]] = None,
    ) -> bool:
        """Finalize a conversation — set status, ended_at, duration, and metrics.

        Args:
            conversation_id: The conversation document ID.
            status: Final status (``completed`` or ``abandoned``).
            metrics: Optional conversation metrics dict to merge.

        Returns:
            True if the document was found and updated.
        """
        try:
            oid = ObjectId(conversation_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Conversation",
                entity_id=conversation_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        now = datetime.now(timezone.utc)
        updates: dict[str, Any] = {
            "status": status,
            "ended_at": now,
            "updated_at": now,
        }
        if metrics:
            for key, value in metrics.items():
                updates[f"metrics.{key}"] = value

        try:
            # Compute duration from started_at in a single atomic operation.
            # We use an aggregation pipeline update so we can reference $started_at.
            result = self.collection.update_one(
                {"_id": oid},
                [
                    {
                        "$set": {
                            **updates,
                            "duration_minutes": {
                                "$round": [
                                    {
                                        "$divide": [
                                            {"$subtract": [now, "$started_at"]},
                                            60_000,  # ms → minutes
                                        ]
                                    },
                                    1,
                                ]
                            },
                        }
                    }
                ],
            )
            if result.matched_count == 0:
                logger.warning("end_conversation found no Conversation %s", conversation_id)
                return False
            logger.info("Ended Conversation %s with status=%s", conversation_id, status)
            return True
        except PyMongoError as exc:
            logger.error("Failed to end Conversation %s: %s", conversation_id, exc)
            raise DatabaseError(
                operation="update_one",
                message="Failed to end conversation",
                details={"conversation_id": conversation_id, "error": str(exc)},
            ) from exc

    def flush_workout_state(
        self,
        conversation_id: str,
        workout_state: dict[str, Any],
    ) -> bool:
        """Persist the in-memory WorkoutState to the conversation document.

        Called periodically during a workout session and on session end.
        Uses ``$set`` on the ``workout_state`` field only to avoid
        overwriting other concurrent updates (e.g. transcript appends).
        """
        try:
            oid = ObjectId(conversation_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity="Conversation",
                entity_id=conversation_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc

        try:
            result = self.collection.update_one(
                {"_id": oid},
                {
                    "$set": {
                        "workout_state": workout_state,
                        "updated_at": datetime.now(timezone.utc),
                    },
                },
            )
            if result.matched_count == 0:
                logger.warning(
                    "flush_workout_state found no Conversation %s", conversation_id
                )
                return False
            return True
        except PyMongoError as exc:
            logger.error(
                "Failed to flush workout state for Conversation %s: %s",
                conversation_id,
                exc,
            )
            raise DatabaseError(
                operation="update_one",
                message="Failed to flush workout state",
                details={"conversation_id": conversation_id, "error": str(exc)},
            ) from exc

    def abandon_active_sessions(self, user_id: str) -> int:
        """Mark all active conversations for a user as abandoned.

        Used on new connection to prevent concurrent sessions.
        Returns the number of sessions abandoned.
        """
        now = datetime.now(timezone.utc)
        try:
            result = self.collection.update_many(
                {"user_id": user_id, "status": "active"},
                {
                    "$set": {
                        "status": "abandoned",
                        "ended_at": now,
                        "updated_at": now,
                    }
                },
            )
            if result.modified_count > 0:
                logger.info(
                    "Abandoned %d active session(s) for user %s",
                    result.modified_count,
                    user_id,
                )
            return result.modified_count
        except PyMongoError as exc:
            logger.error(
                "Failed to abandon active sessions for user %s: %s", user_id, exc
            )
            raise DatabaseError(
                operation="update_many",
                message="Failed to abandon active sessions",
                details={"user_id": user_id, "error": str(exc)},
            ) from exc
