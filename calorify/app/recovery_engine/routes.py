"""
Recovery API routes.

- GET  /v2/recovery          — today's (or any date's) recovery assessment + trend + patterns
- POST /v2/recovery/feedback  — submit star rating for an assessment
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import RecoveryFeedbackResponse, RecoveryResponse
from calorify.app.recovery_engine.repository import RecoveryAssessmentRepository
from calorify.core.utils import (
    user_local_day_bounds,
    user_local_day_bounds_from_date_str,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/recovery", tags=["recovery"])


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class FeedbackRequest(BaseModel):
    # ``date`` is the user's LOCAL calendar day as ``YYYY-MM-DD`` — NOT a
    # UTC instant. The server resolves it into a UTC [day_start, day_end)
    # range using the user's IANA timezone so the correct assessment
    # document is matched regardless of when the user taps the button.
    date: Optional[str] = None
    rating: int = Field(..., ge=1, le=5)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("", response_model=RecoveryResponse)
def get_recovery(
    date: Optional[str] = Query(
        default=None,
        description=(
            "User-local calendar day as YYYY-MM-DD. Defaults to the user's "
            "current local day. NOT a UTC instant — the server resolves the "
            "local range using the user's IANA timezone."
        ),
    ),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch recovery assessment for a date — assessment + 7-day trend + patterns."""
    user_id: str = user["uid"]

    # Resolve the requested day to a user-local [day_start, day_end) UTC
    # range. The old code parsed a full ISO8601 timestamp and zeroed the
    # hour in UTC, which broke for non-UTC users (IST's "today" landed ~18h
    # earlier than the user's actual day). Now the client sends a date
    # string in the user's local calendar and the server respects
    # User.timezone.
    try:
        if date:
            day_start, day_end = user_local_day_bounds_from_date_str(
                user_id, db, date,
            )
        else:
            day_start, day_end = user_local_day_bounds(user_id, db)
    except Exception as exc:
        logger.warning(
            "[RECOVERY-GET] invalid date=%r for user=%s: %s",
            date, user_id, exc,
        )
        raise HTTPException(400, "Invalid date format. Use YYYY-MM-DD.")

    # PRIMARY: Today's assessment
    assessment = db["RecoveryAssessment"].find_one(
        {
            "user_id": user_id,
            "assessment_date": {"$gte": day_start, "$lt": day_end},
        },
    )

    if assessment is None:
        return {"available": False, "reason": "Log your sleep to see today's recovery"}

    from calorify.core.utils import serialize_doc

    # SECONDARY: 7-day trend — last 7 local days ending at the requested day.
    trend_cutoff = day_start - timedelta(days=7)
    trend_assessments = list(db["RecoveryAssessment"].find(
        {
            "user_id": user_id,
            "assessment_date": {"$gte": trend_cutoff, "$lt": day_end},
        },
        {
            "assessment_date": 1,
            "bank.balance": 1,
            "accounts": 1,
        },
        sort=[("assessment_date", 1)],
    ))

    # Build trend data
    bank_trend = []
    for doc in trend_assessments:
        doc_date = doc.get("assessment_date")
        if doc_date:
            bank_trend.append({
                "date": doc_date.strftime("%b %d") if isinstance(doc_date, datetime) else str(doc_date),
                "score": doc.get("bank", {}).get("balance"),
            })

    # TERTIARY: Active patterns referenced in this assessment
    # Short-circuited when the patterns subsystem is disabled — the
    # Flutter UI hides the Patterns tab anyway, and we don't want to
    # resolve stale historical references.
    from calorify.core.config import settings as _settings

    pattern_details: list[dict[str, Any]] = []
    if _settings.PATTERNS_ENABLED and assessment.get("active_patterns_referenced"):
        for pattern_id in assessment["active_patterns_referenced"]:
            pattern = db["Pattern"].find_one(
                {"pattern_id": pattern_id},
                {
                    "pattern_name": 1,
                    "pattern_description": 1,
                    "confidence": 1,
                    "suggestion_text": 1,
                    "statistics.confirmation_rate": 1,
                },
            )
            if pattern:
                pattern_details.append(pattern)

    # Serialize everything (datetimes, ObjectIds, enums)
    return serialize_doc({
        "available": True,
        "assessment": assessment,
        "trend_7day": {"bank": bank_trend},
        "active_patterns": pattern_details,
    })


@router.post("/feedback", response_model=RecoveryFeedbackResponse)
def submit_feedback(
    body: FeedbackRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Submit a star rating (1-5) for a recovery assessment."""
    user_id: str = user["uid"]

    # Resolve the requested day in the user's local timezone.
    try:
        if body.date:
            day_start, day_end = user_local_day_bounds_from_date_str(
                user_id, db, body.date,
            )
        else:
            day_start, day_end = user_local_day_bounds(user_id, db)
    except Exception as exc:
        logger.warning(
            "[RECOVERY-FEEDBACK] invalid date=%r for user=%s: %s",
            body.date, user_id, exc,
        )
        raise HTTPException(400, "Invalid date format. Use YYYY-MM-DD.")

    repo = RecoveryAssessmentRepository(db)
    matched = repo.update_feedback(user_id, day_start, day_end, body.rating)

    if matched == 0:
        raise HTTPException(404, "No recovery assessment found for this date")

    return {"status": "updated", "rating": body.rating}
