"""
Recovery Engine repository — CRUD for RecoveryEngineBaseline and
RecoveryAssessment collections.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.recovery_engine.schema import (
    RecoveryAssessment,
    RecoveryEngineBaseline,
)

logger = logging.getLogger(__name__)

BASELINE_COLLECTION = "RecoveryEngineBaseline"
ASSESSMENT_COLLECTION = "RecoveryAssessment"


class RecoveryEngineBaselineRepository:
    """Repository for the RecoveryEngineBaseline collection.

    One document per user. Stores fingerprint + pre-computed context.
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[BASELINE_COLLECTION]

    def get_by_user(self, user_id: str) -> Optional[RecoveryEngineBaseline]:
        """Fetch the baseline for a user. Returns None if not found."""
        doc = self.collection.find_one({"user_id": user_id})
        if doc is None:
            return None
        return RecoveryEngineBaseline.from_mongo(doc)

    def create(self, baseline: RecoveryEngineBaseline) -> str:
        """Create a new baseline document. Returns the inserted ID."""
        data = baseline.to_mongo()
        result = self.collection.insert_one(data)
        doc_id = str(result.inserted_id)
        logger.info(
            "Created RecoveryEngineBaseline %s for user %s",
            doc_id, baseline.user_id,
        )
        return doc_id

    def update_fingerprint(
        self,
        user_id: str,
        fingerprint_data: dict[str, Any],
    ) -> None:
        """Update the fingerprint fields on the baseline document."""
        now = datetime.now(timezone.utc)
        update_ops: dict[str, Any] = {"$set": {"updated_at": now}}

        for key, value in fingerprint_data.items():
            update_ops["$set"][f"fingerprint.{key}"] = value

        update_ops["$set"]["fingerprint.last_updated"] = now

        self.collection.update_one(
            {"user_id": user_id},
            update_ops,
        )

    def update_pre_computed(
        self,
        user_id: str,
        pre_computed_data: dict[str, Any],
    ) -> None:
        """Replace the pre-computed context on the baseline document."""
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "pre_computed": pre_computed_data,
                    "updated_at": now,
                },
            },
        )

    def set_onboarding_complete(
        self,
        user_id: str,
        onboarding_answers: dict[str, Any],
    ) -> None:
        """Mark onboarding as complete and store answers."""
        now = datetime.now(timezone.utc)
        self.collection.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "onboarding_complete": True,
                    "onboarding_answers": onboarding_answers,
                    "updated_at": now,
                },
            },
        )

    def exists(self, user_id: str) -> bool:
        """Check if a baseline document exists for this user."""
        return self.collection.count_documents(
            {"user_id": user_id}, limit=1,
        ) > 0


class RecoveryAssessmentRepository:
    """Repository for the RecoveryAssessment collection.

    One document per user per day. Stores the daily recovery output.
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.collection = db[ASSESSMENT_COLLECTION]

    def get_for_day(
        self,
        user_id: str,
        day_start: datetime,
        day_end: datetime,
    ) -> Optional[RecoveryAssessment]:
        """Fetch the assessment whose ``assessment_date`` falls within the
        given [``day_start``, ``day_end``) UTC range.

        The caller is responsible for computing user-local day bounds via
        ``calorify.core.utils.user_local_day_bounds`` — the repository
        itself never computes "today" from UTC.
        """
        doc = self.collection.find_one({
            "user_id": user_id,
            "assessment_date": {"$gte": day_start, "$lt": day_end},
        })
        if doc is None:
            return None
        return RecoveryAssessment.from_mongo(doc)

    def get_recent(
        self,
        user_id: str,
        cutoff: datetime,
    ) -> list[RecoveryAssessment]:
        """Fetch recent assessments with ``assessment_date >= cutoff``.

        Caller computes ``cutoff`` in the user's local timezone (typically
        ``today_start - N days`` via ``user_local_day_bounds``).
        """
        docs = self.collection.find(
            {
                "user_id": user_id,
                "assessment_date": {"$gte": cutoff},
            },
            sort=[("assessment_date", -1)],
        )
        return [RecoveryAssessment.from_mongo(doc) for doc in docs]

    def create(self, assessment: RecoveryAssessment) -> str:
        """Create a new assessment document. Returns the inserted ID."""
        data = assessment.to_mongo()
        result = self.collection.insert_one(data)
        doc_id = str(result.inserted_id)
        logger.info(
            "Created RecoveryAssessment %s for user %s on %s",
            doc_id, assessment.user_id, assessment.assessment_date.date(),
        )
        return doc_id

    def update_feedback(
        self,
        user_id: str,
        day_start: datetime,
        day_end: datetime,
        rating: int,
    ) -> int:
        """Store user's star rating feedback on the assessment whose
        ``assessment_date`` falls within [``day_start``, ``day_end``).

        Returns the number of documents matched so callers can 404 when
        no assessment exists for the requested day.
        """
        now = datetime.now(timezone.utc)
        result = self.collection.update_one(
            {
                "user_id": user_id,
                "assessment_date": {"$gte": day_start, "$lt": day_end},
            },
            {
                "$set": {
                    "feedback_rating": rating,
                    "feedback_at": now,
                    "updated_at": now,
                },
            },
        )
        return result.matched_count

    def exists_for_day(
        self,
        user_id: str,
        day_start: datetime,
        day_end: datetime,
    ) -> bool:
        """Check if an assessment exists within the given [start, end) range."""
        return self.collection.count_documents(
            {
                "user_id": user_id,
                "assessment_date": {"$gte": day_start, "$lt": day_end},
            },
            limit=1,
        ) > 0
