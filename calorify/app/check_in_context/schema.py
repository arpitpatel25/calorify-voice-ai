"""Schemas for the ``UserCheckInContext`` collection.

One document per user tracks the state of the background recompute of
their pre-conversation context, along with the latest successful result.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self


COLLECTION_NAME = "UserCheckInContext"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CheckInContextStatus(str, Enum):
    """State machine for a user's context recompute.

    Transitions:
        (none)      -> PENDING          (orchestrator.request_recompute)
        PENDING     -> IN_PROGRESS      (worker picks up the SQS message)
        IN_PROGRESS -> READY            (compute succeeded, context populated)
        IN_PROGRESS -> FAILED           (compute threw)
        READY       -> PENDING          (stale / re-triggered)
        FAILED      -> PENDING          (retry)
    """

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    READY = "ready"
    FAILED = "failed"


class CheckInContextState(BaseModel):
    """Mongo document describing a user's precomputed check-in context.

    Only one document per user_id (enforced by a unique index).
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    # Identity
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # State machine
    status: CheckInContextStatus = CheckInContextStatus.PENDING
    reason: str = ""                  # what triggered the most recent compute
    attempt_count: int = 0

    # Payload — populated only when status == READY
    # Stored as a plain dict (PreConversationContext.model_dump) to avoid
    # pydantic import cycles and to keep the document mode-agnostic.
    context: Optional[dict[str, Any]] = None

    # Error details — populated only when status == FAILED
    error: Optional[str] = None

    # Timestamps — each populated on the corresponding transition
    enqueued_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    ready_at: Optional[datetime] = None
    failed_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=_utcnow)

    # ------------------------------------------------------------------
    # MongoDB serialisation (mirrors Routine / Conversation convention)
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict."""
        data = self.model_dump(by_alias=False, exclude={"id"})
        if self.id is not None:
            data["_id"] = ObjectId(self.id)
        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct from a raw MongoDB document.

        Normalises two BSON quirks:
          - ``_id`` comes back as ``ObjectId`` — stringify for the str field.
          - datetime fields come back naive (no tzinfo) because pymongo is
            not configured with ``tz_aware=True``. We write UTC-aware
            datetimes going in, so attach UTC on the way out. Avoids
            "can't subtract offset-naive and offset-aware datetimes" when
            callers do arithmetic against ``datetime.now(timezone.utc)``.
        """
        if doc is None:
            raise ValueError("Cannot construct CheckInContextState from None document")
        data = dict(doc)
        if "_id" in data and isinstance(data["_id"], ObjectId):
            data["_id"] = str(data["_id"])
        for field in ("enqueued_at", "started_at", "ready_at", "failed_at", "updated_at"):
            value = data.get(field)
            if isinstance(value, datetime) and value.tzinfo is None:
                data[field] = value.replace(tzinfo=timezone.utc)
        return cls.model_validate(data)
