"""Repositories for eval trace and judgment collections.

These do NOT inherit BaseRepository because traces aren't BaseEvent docs (no
module/event_date/logged_via). Instead we have a small local base that mirrors
the BaseRepository ergonomics for the operations we actually need.

TTL: trace collections carry a TTL index on ``created_at`` (30 days). Judgments
are retained longer (180 days) — they're the artifact you actually review.

Indexes are created idempotently the first time the repository is touched per
process. Mongo's createIndex is idempotent so this is safe to call on every
init; the cost is one round-trip on cold start.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional, Type, TypeVar

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database
from pymongo.errors import PyMongoError

from calorify.app.eval.schema import (
    ClassifierTrace,
    ReviewStatus,
    StateUpdaterTrace,
    TeacherJudgment,
    TraceBase,
    TraceStage,
)
from calorify.core.exceptions import DatabaseError, NotFoundError

logger = logging.getLogger(__name__)


TRACE_TTL_SECONDS = 30 * 24 * 60 * 60  # 30 days
JUDGMENT_TTL_SECONDS = 180 * 24 * 60 * 60  # 180 days


T = TypeVar("T", bound=TraceBase)


# ===========================================================================
# Trace repository (shared shape for classifier + state_updater)
# ===========================================================================


class _TraceRepository:
    """Shared trace CRUD. Subclasses set collection_name + entity_class."""

    collection_name: str = ""
    entity_class: Type[TraceBase]

    def __init__(self, db: Database) -> None:
        if not self.collection_name:
            raise ValueError(f"{type(self).__name__} must define collection_name")
        self.db = db
        self.collection = db[self.collection_name]
        self._ensure_indexes()

    # -- index management ---------------------------------------------------

    def _ensure_indexes(self) -> None:
        """Create TTL + query indexes if absent. Idempotent."""
        try:
            # TTL index on created_at — Mongo expires docs N seconds after
            # the timestamp stored in this field.
            self.collection.create_index(
                [("created_at", ASCENDING)],
                expireAfterSeconds=TRACE_TTL_SECONDS,
                name="created_at_ttl",
            )
            # Lookup indexes for the review path: find recent traces per
            # conversation, per user.
            self.collection.create_index(
                [("conversation_id", ASCENDING), ("turn_index", ASCENDING)],
                name="conversation_turn",
            )
            self.collection.create_index(
                [("user_id", ASCENDING), ("created_at", DESCENDING)],
                name="user_created",
            )
            # The teacher worker filters on this when sweeping for unprocessed
            # traces (belt-and-suspenders alongside SQS).
            self.collection.create_index(
                [("teacher_evaluated", ASCENDING), ("created_at", DESCENDING)],
                name="evaluated_created",
            )
        except PyMongoError as exc:
            # Index creation failures should never block writes — log and
            # carry on. Likely cause: TTL already created with a different
            # expireAfterSeconds (manual collection cleanup needed).
            logger.warning(
                "Failed to ensure indexes on %s: %s", self.collection_name, exc
            )

    # -- create -------------------------------------------------------------

    def create(self, entity: T) -> str:
        try:
            doc = entity.to_mongo()
            result = self.collection.insert_one(doc)
            return str(result.inserted_id)
        except PyMongoError as exc:
            logger.error("Failed to insert into %s: %s", self.collection_name, exc)
            raise DatabaseError(
                operation="insert_one",
                message=f"Failed to insert into {self.collection_name}",
                details={"error": str(exc)},
            ) from exc

    # -- read ---------------------------------------------------------------

    def get_by_id(self, trace_id: str) -> Optional[T]:
        try:
            oid = ObjectId(trace_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=trace_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc
        try:
            doc = self.collection.find_one({"_id": oid})
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find_one",
                message=f"Failed to fetch from {self.collection_name}",
                details={"trace_id": trace_id, "error": str(exc)},
            ) from exc
        if doc is None:
            return None
        return self.entity_class.from_mongo(doc)  # type: ignore[return-value]

    def find_by_conversation(self, conversation_id: str) -> list[T]:
        """All traces for a conversation, ordered by turn_index."""
        try:
            cursor = (
                self.collection.find({"conversation_id": conversation_id})
                .sort("turn_index", ASCENDING)
            )
            return [self.entity_class.from_mongo(doc) for doc in cursor]  # type: ignore[misc]
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find",
                message=f"Failed to query {self.collection_name}",
                details={"conversation_id": conversation_id, "error": str(exc)},
            ) from exc

    # -- update -------------------------------------------------------------

    def mark_teacher_evaluated(self, trace_id: str, judgment_id: str) -> bool:
        """Called by the teacher worker after writing a TeacherJudgment."""
        try:
            oid = ObjectId(trace_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=trace_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc
        try:
            result = self.collection.update_one(
                {"_id": oid},
                {
                    "$set": {
                        "teacher_evaluated": True,
                        "teacher_judgment_id": judgment_id,
                    }
                },
            )
            return result.modified_count > 0
        except PyMongoError as exc:
            raise DatabaseError(
                operation="update_one",
                message=f"Failed to mark teacher_evaluated on {trace_id}",
                details={"error": str(exc)},
            ) from exc


class ClassifierTraceRepository(_TraceRepository):
    collection_name = "ClassifierTrace"
    entity_class = ClassifierTrace


class StateUpdaterTraceRepository(_TraceRepository):
    collection_name = "StateUpdaterTrace"
    entity_class = StateUpdaterTrace


def repository_for_stage(stage: TraceStage, db: Database) -> _TraceRepository:
    """Dispatch helper used by the teacher worker."""
    if stage == TraceStage.CLASSIFIER:
        return ClassifierTraceRepository(db)
    if stage == TraceStage.STATE_UPDATER:
        return StateUpdaterTraceRepository(db)
    raise ValueError(f"Unknown trace stage: {stage}")


# ===========================================================================
# Teacher judgment repository
# ===========================================================================


class TeacherJudgmentRepository:
    collection_name = "TeacherJudgment"

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[self.collection_name]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        try:
            self.collection.create_index(
                [("created_at", ASCENDING)],
                expireAfterSeconds=JUDGMENT_TTL_SECONDS,
                name="created_at_ttl",
            )
            # Review queue: open judgments ordered newest first.
            self.collection.create_index(
                [("review_status", ASCENDING), ("created_at", DESCENDING)],
                name="status_created",
            )
            # Per-conversation drilldown.
            self.collection.create_index(
                [("conversation_id", ASCENDING)],
                name="conversation_id",
            )
            # Trace join — find judgment for a trace.
            self.collection.create_index(
                [("trace_id", ASCENDING)],
                name="trace_id_unique",
                unique=True,
            )
        except PyMongoError as exc:
            logger.warning(
                "Failed to ensure indexes on %s: %s", self.collection_name, exc
            )

    def create(self, judgment: TeacherJudgment) -> str:
        try:
            doc = judgment.to_mongo()
            result = self.collection.insert_one(doc)
            return str(result.inserted_id)
        except PyMongoError as exc:
            logger.error("Failed to insert TeacherJudgment: %s", exc)
            raise DatabaseError(
                operation="insert_one",
                message="Failed to insert TeacherJudgment",
                details={"trace_id": judgment.trace_id, "error": str(exc)},
            ) from exc

    def get_by_id(self, judgment_id: str) -> Optional[TeacherJudgment]:
        try:
            oid = ObjectId(judgment_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=judgment_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc
        try:
            doc = self.collection.find_one({"_id": oid})
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch TeacherJudgment",
                details={"judgment_id": judgment_id, "error": str(exc)},
            ) from exc
        return TeacherJudgment.from_mongo(doc) if doc else None

    def get_by_trace_id(self, trace_id: str) -> Optional[TeacherJudgment]:
        try:
            doc = self.collection.find_one({"trace_id": trace_id})
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find_one",
                message="Failed to fetch judgment by trace_id",
                details={"trace_id": trace_id, "error": str(exc)},
            ) from exc
        return TeacherJudgment.from_mongo(doc) if doc else None

    def list_for_review(
        self,
        status: Optional[ReviewStatus] = ReviewStatus.NEW,
        stage: Optional[TraceStage] = None,
        limit: int = 50,
        skip: int = 0,
    ) -> list[TeacherJudgment]:
        """Daily review query — defaults to all NEW judgments newest first."""
        query: dict[str, Any] = {}
        if status is not None:
            query["review_status"] = status.value
        if stage is not None:
            query["stage"] = stage.value
        try:
            cursor = (
                self.collection.find(query)
                .sort("created_at", DESCENDING)
                .skip(skip)
                .limit(limit)
            )
            return [TeacherJudgment.from_mongo(doc) for doc in cursor]
        except PyMongoError as exc:
            raise DatabaseError(
                operation="find",
                message="Failed to list judgments for review",
                details={"query": str(query), "error": str(exc)},
            ) from exc

    def update_review_status(
        self,
        judgment_id: str,
        status: ReviewStatus,
        reviewer_notes: Optional[str] = None,
    ) -> bool:
        try:
            oid = ObjectId(judgment_id)
        except (InvalidId, TypeError) as exc:
            raise NotFoundError(
                entity=self.collection_name,
                entity_id=judgment_id,
                details={"reason": "invalid ObjectId format"},
            ) from exc
        updates: dict[str, Any] = {
            "review_status": status.value,
            "updated_at": datetime.now(timezone.utc),
        }
        if reviewer_notes is not None:
            updates["reviewer_notes"] = reviewer_notes
        try:
            result = self.collection.update_one({"_id": oid}, {"$set": updates})
            return result.modified_count > 0
        except PyMongoError as exc:
            raise DatabaseError(
                operation="update_one",
                message="Failed to update review status",
                details={"judgment_id": judgment_id, "error": str(exc)},
            ) from exc
