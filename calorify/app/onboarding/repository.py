"""
OnboardingState repository — CRUD for the OnboardingState collection.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.onboarding.schema import (
    ConfidenceLevel,
    OnboardingState,
    TopicStatus,
)

logger = logging.getLogger(__name__)

COLLECTION_NAME = "OnboardingState"


class OnboardingStateRepository:
    """Repository for the OnboardingState collection.

    One document per user. Tracks onboarding progress across topics.
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[COLLECTION_NAME]

    def get_by_user(self, user_id: str) -> Optional[OnboardingState]:
        """Fetch the onboarding state for a user. Returns None if not found."""
        doc = self.collection.find_one({"user_id": user_id})
        if doc is None:
            return None
        return OnboardingState.from_mongo(doc)

    def create(self, state: OnboardingState) -> str:
        """Create a new onboarding state document. Returns the inserted ID."""
        data = state.to_mongo()
        result = self.collection.insert_one(data)
        doc_id = str(result.inserted_id)
        logger.info(
            "Created OnboardingState %s for user %s", doc_id, state.user_id,
        )
        return doc_id

    def get_or_create(self, user_id: str) -> OnboardingState:
        """Get existing or create new onboarding state for a user.

        If the document exists but is missing topics that were added
        after it was created (e.g. the voice onboarding redesign added
        new topics), backfill them as PENDING so the user gets asked
        the new questions.
        """
        existing = self.get_by_user(user_id)
        if existing is not None:
            self._backfill_missing_topics(existing)
            return existing

        new_state = OnboardingState.create_for_user(user_id)
        self.create(new_state)
        return new_state

    def _backfill_missing_topics(self, state: OnboardingState) -> None:
        """Add any topics from ONBOARDING_TOPICS that aren't in the state."""
        from calorify.app.onboarding.topics import ONBOARDING_TOPICS

        existing_ids = {t.topic_id for t in state.topics}
        missing = [
            t for t in ONBOARDING_TOPICS
            if t["topic_id"] not in existing_ids
        ]

        if not missing:
            return

        from calorify.app.onboarding.schema import TopicEntry

        new_entries = []
        for topic_def in missing:
            entry = TopicEntry(
                topic_id=topic_def["topic_id"],
                category=topic_def["category"],
                status=TopicStatus.PENDING,
            )
            state.topics.append(entry)
            new_entries.append(entry.model_dump())

        # Persist to MongoDB
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"user_id": state.user_id},
            {
                "$push": {"topics": {"$each": new_entries}},
                "$set": {"last_updated": now},
            },
        )
        logger.info(
            "Backfilled %d missing topics for user %s: %s",
            len(missing),
            state.user_id,
            [t["topic_id"] for t in missing],
        )

    def update_topic(
        self,
        user_id: str,
        topic_id: str,
        status: str,
        captured_value: Optional[dict[str, Any]] = None,
        raw_user_response: Optional[str] = None,
        question_asked: Optional[str] = None,
        confidence: Optional[str] = None,
        conversation_id: Optional[str] = None,
        skip_reason: Optional[str] = None,
    ) -> None:
        """Update a single topic's status and captured data."""
        now = datetime.now(timezone.utc)

        update_ops: dict[str, Any] = {
            "$set": {
                "topics.$[elem].status": status,
                "topics.$[elem].captured_at": now,
                "last_updated": now,
            },
        }

        if captured_value is not None:
            update_ops["$set"]["topics.$[elem].captured_value"] = captured_value
        if raw_user_response is not None:
            update_ops["$set"]["topics.$[elem].raw_user_response"] = raw_user_response
        if question_asked is not None:
            update_ops["$set"]["topics.$[elem].question_asked"] = question_asked
        if confidence is not None:
            update_ops["$set"]["topics.$[elem].confidence"] = confidence
        if conversation_id is not None:
            update_ops["$set"]["topics.$[elem].conversation_id"] = conversation_id
        if skip_reason is not None:
            update_ops["$set"]["topics.$[elem].skip_reason"] = skip_reason

        self.collection.update_one(
            {"user_id": user_id},
            update_ops,
            array_filters=[{"elem.topic_id": topic_id}],
        )

    def update_completion_flags(
        self,
        user_id: str,
        general_complete: bool,
        recovery_complete: bool,
        all_complete: bool,
    ) -> None:
        """Update the completion flags after topic status changes."""
        now = datetime.now(timezone.utc)
        update: dict[str, Any] = {
            "$set": {
                "general_complete": general_complete,
                "recovery_complete": recovery_complete,
                "all_complete": all_complete,
                "last_updated": now,
            },
        }

        if all_complete:
            update["$set"]["completed_at"] = now

        self.collection.update_one({"user_id": user_id}, update)

    def mark_onboarding_mode_completed(
        self,
        user_id: str,
        conversation_id: str,
    ) -> None:
        """Mark that the dedicated onboarding conversation has happened."""
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "onboarding_mode_completed": True,
                    "onboarding_mode_conversation_id": conversation_id,
                    "last_updated": now,
                },
                "$inc": {"conversations_used": 1},
            },
        )

    def increment_conversations_used(self, user_id: str) -> None:
        """Increment the count of conversations that contributed to onboarding."""
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"user_id": user_id},
            {
                "$inc": {"conversations_used": 1},
                "$set": {"last_updated": now},
            },
        )

    def exists(self, user_id: str) -> bool:
        """Check if an onboarding state document exists for this user."""
        return self.collection.count_documents(
            {"user_id": user_id}, limit=1,
        ) > 0

    def is_complete(self, user_id: str) -> bool:
        """Quick check if all required onboarding is done."""
        doc = self.collection.find_one(
            {"user_id": user_id},
            {"all_complete": 1},
        )
        if doc is None:
            return False
        return doc.get("all_complete", False)

    def is_recovery_complete(self, user_id: str) -> bool:
        """Quick check if recovery onboarding is done."""
        doc = self.collection.find_one(
            {"user_id": user_id},
            {"recovery_complete": 1},
        )
        if doc is None:
            return False
        return doc.get("recovery_complete", False)

    def is_onboarding_mode_done(self, user_id: str) -> bool:
        """Quick check if the dedicated onboarding conversation has happened."""
        doc = self.collection.find_one(
            {"user_id": user_id},
            {"onboarding_mode_completed": 1},
        )
        if doc is None:
            return False
        return doc.get("onboarding_mode_completed", False)

    def get_pending_topic_ids(self, user_id: str) -> list[str]:
        """Get IDs of all pending topics for a user."""
        state = self.get_by_user(user_id)
        if state is None:
            return []
        return [t.topic_id for t in state.get_pending_topics()]
