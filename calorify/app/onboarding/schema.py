"""
OnboardingState schema — per-user document tracking onboarding progress.

Tracks which topics have been answered, what values were captured,
what questions were asked, and completion status for both general
and recovery onboarding.

Collection: OnboardingState
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class TopicStatus(str, Enum):
    """Status of a single onboarding topic."""

    PENDING = "pending"        # Not yet asked
    COMPLETED = "completed"    # Answered with confidence
    SKIPPED = "skipped"        # User declined to answer
    INFERRED = "inferred"      # Captured from a non-onboarding conversation


class ConfidenceLevel(str, Enum):
    """How confident we are in the captured answer."""

    HIGH = "high"        # Clear, unambiguous answer
    MEDIUM = "medium"    # Somewhat vague but usable
    LOW = "low"          # Ambiguous, may need re-asking


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class TopicEntry(BaseModel):
    """Tracking entry for a single onboarding topic."""

    topic_id: str
    category: str  # general / training / recovery / context
    status: TopicStatus = TopicStatus.PENDING

    # What was captured
    captured_value: Optional[dict[str, Any]] = None
    raw_user_response: Optional[str] = None
    question_asked: Optional[str] = None
    confidence: Optional[ConfidenceLevel] = None

    # When and where
    captured_at: Optional[datetime] = None
    conversation_id: Optional[str] = None

    # For skipped topics
    skip_reason: Optional[str] = None  # "user_declined" / "auto_skipped_beginner"


# ---------------------------------------------------------------------------
# Main Document
# ---------------------------------------------------------------------------


class OnboardingState(BaseModel):
    """Per-user document tracking onboarding progress.

    One document per user. Created when the user first signs up.
    Updated after each conversation that covers onboarding topics.

    Collection: OnboardingState
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # Per-topic tracking
    topics: list[TopicEntry] = Field(default_factory=list)

    # Completion flags (derived from topics)
    general_complete: bool = False
    recovery_complete: bool = False
    all_complete: bool = False

    # Onboarding mode tracking
    onboarding_mode_completed: bool = False  # The dedicated first conversation happened
    onboarding_mode_conversation_id: Optional[str] = None

    # How many conversations have contributed to onboarding
    conversations_used: int = 0

    # Timestamps
    started_at: datetime = Field(default_factory=_utcnow)
    completed_at: Optional[datetime] = None  # When all_complete flipped to true
    last_updated: datetime = Field(default_factory=_utcnow)

    # ---------------------------------------------------------------------------
    # Helpers
    # ---------------------------------------------------------------------------

    def get_topic(self, topic_id: str) -> Optional[TopicEntry]:
        """Get a topic entry by ID."""
        for t in self.topics:
            if t.topic_id == topic_id:
                return t
        return None

    def get_pending_topics(self) -> list[TopicEntry]:
        """Get all topics that haven't been answered yet."""
        return [
            t for t in self.topics
            if t.status == TopicStatus.PENDING
        ]

    def get_completed_topics(self) -> list[TopicEntry]:
        """Get all topics that have been answered."""
        return [
            t for t in self.topics
            if t.status in (TopicStatus.COMPLETED, TopicStatus.INFERRED)
        ]

    def is_topic_complete(self, topic_id: str) -> bool:
        """Check if a specific topic has been answered."""
        topic = self.get_topic(topic_id)
        if topic is None:
            return False
        return topic.status in (TopicStatus.COMPLETED, TopicStatus.INFERRED)

    def check_completion(self) -> dict[str, bool]:
        """Recompute completion flags from topic statuses.

        Returns dict with general_complete, recovery_complete, all_complete.
        """
        from calorify.app.onboarding.topics import (
            GENERAL_REQUIRED_TOPICS,
            RECOVERY_REQUIRED_TOPICS,
        )

        completed_ids = {
            t.topic_id for t in self.topics
            if t.status in (TopicStatus.COMPLETED, TopicStatus.INFERRED)
        }
        skipped_optional = {
            t.topic_id for t in self.topics
            if t.status == TopicStatus.SKIPPED
        }

        general = GENERAL_REQUIRED_TOPICS.issubset(completed_ids)
        recovery = RECOVERY_REQUIRED_TOPICS.issubset(completed_ids)

        # All complete = all required topics done. Optional can be skipped.
        all_required = GENERAL_REQUIRED_TOPICS | RECOVERY_REQUIRED_TOPICS
        all_done = all_required.issubset(completed_ids)

        return {
            "general_complete": general,
            "recovery_complete": recovery,
            "all_complete": all_done,
        }

    # ---------------------------------------------------------------------------
    # MongoDB serialisation
    # ---------------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=False, exclude={"id"})
        if self.id is not None:
            data["_id"] = ObjectId(self.id)
        # Serialize enums
        for topic in data.get("topics", []):
            if hasattr(topic.get("status"), "value"):
                topic["status"] = topic["status"].value
            if topic.get("confidence") and hasattr(topic["confidence"], "value"):
                topic["confidence"] = topic["confidence"].value
        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        if doc is None:
            raise ValueError("Cannot construct OnboardingState from None")
        data = dict(doc)
        if "_id" in data:
            data["_id"] = str(data["_id"])
        return cls.model_validate(data)

    @classmethod
    def create_for_user(cls, user_id: str) -> "OnboardingState":
        """Create a new OnboardingState with all topics in pending status."""
        from calorify.app.onboarding.topics import ONBOARDING_TOPICS

        topics = [
            TopicEntry(
                topic_id=t["topic_id"],
                category=t["category"],
                status=TopicStatus.PENDING,
            )
            for t in ONBOARDING_TOPICS
        ]

        return cls(
            user_id=user_id,
            topics=topics,
        )
