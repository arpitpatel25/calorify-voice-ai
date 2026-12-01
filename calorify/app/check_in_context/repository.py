"""MongoDB repository for ``UserCheckInContext`` documents."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.check_in_context.schema import (
    COLLECTION_NAME,
    CheckInContextState,
    CheckInContextStatus,
)

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CheckInContextRepository:
    """CRUD + state transitions for ``UserCheckInContext``.

    Each transition method is idempotent at the Mongo level (upsert or
    unconditional $set) so partial failures never corrupt the document.
    """

    def __init__(self, db: Database) -> None:
        self._db = db
        self._col = db[COLLECTION_NAME]

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def get(self, user_id: str) -> Optional[CheckInContextState]:
        doc = self._col.find_one({"user_id": user_id})
        if doc is None:
            return None
        return CheckInContextState.from_mongo(doc)

    # ------------------------------------------------------------------
    # State transitions
    # ------------------------------------------------------------------

    def set_pending(self, user_id: str, reason: str) -> None:
        """Mark the context as enqueued for recompute.

        Clears per-attempt state (error, started_at, ready_at, failed_at)
        but preserves the last ready context so readers can still use it.
        """
        now = _utcnow()
        self._col.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "status": CheckInContextStatus.PENDING.value,
                    "reason": reason,
                    "enqueued_at": now,
                    "updated_at": now,
                },
                "$unset": {
                    "started_at": "",
                    "failed_at": "",
                    "error": "",
                },
                "$inc": {"attempt_count": 1},
                "$setOnInsert": {"user_id": user_id},
            },
            upsert=True,
        )

    def set_in_progress(self, user_id: str) -> None:
        """Worker has picked up the SQS message and is computing."""
        now = _utcnow()
        self._col.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "status": CheckInContextStatus.IN_PROGRESS.value,
                    "started_at": now,
                    "updated_at": now,
                },
                "$setOnInsert": {"user_id": user_id},
            },
            upsert=True,
        )

    def set_ready(self, user_id: str, context: dict[str, Any]) -> None:
        """Compute succeeded — store the context and mark ready."""
        now = _utcnow()
        self._col.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "status": CheckInContextStatus.READY.value,
                    "context": context,
                    "ready_at": now,
                    "updated_at": now,
                    "error": None,
                },
                "$setOnInsert": {"user_id": user_id},
            },
            upsert=True,
        )

    def set_failed(self, user_id: str, error: str) -> None:
        """Compute failed — record the error, keep any previous context."""
        now = _utcnow()
        self._col.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "status": CheckInContextStatus.FAILED.value,
                    "failed_at": now,
                    "updated_at": now,
                    # Truncate error messages so they fit comfortably in Mongo.
                    "error": (error or "")[:500],
                },
                "$setOnInsert": {"user_id": user_id},
            },
            upsert=True,
        )

    def invalidate(self, user_id: str) -> None:
        """Mark the cached context as stale so the next session recomputes.

        Sets ``ready_at`` to ``None`` which causes ``is_fresh()`` to
        return ``False``.  The status stays READY so the session-start
        service treats it as Case 3 (cached-but-stale): it fires an
        async recompute and falls back to inline compute.

        This is a lightweight operation (single ``$set``) — safe to call
        on every event create/update/delete without performance concern.
        """
        now = _utcnow()
        self._col.update_one(
            {"user_id": user_id},
            {"$set": {"ready_at": None, "updated_at": now}},
        )

    # ------------------------------------------------------------------
    # Index setup — call once at app startup.
    # ------------------------------------------------------------------

    def ensure_indexes(self) -> None:
        """Create the unique index on user_id.

        Safe to call repeatedly. Intended to run at server boot.
        """
        self._col.create_index("user_id", unique=True, name="user_id_unique")
