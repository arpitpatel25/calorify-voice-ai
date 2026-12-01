"""
Sleep-specific API routes.

- POST /v2/sleep/log — manual sleep logging (creates SleepEvent + triggers recovery)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import SleepLogResponse
from calorify.app.sleep.schema import (
    Restfulness,
    SleepEvent,
)
from calorify.app.sleep.repository import SleepRepository
from calorify.core.enums import EventSource

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/sleep", tags=["sleep"])


# ---------------------------------------------------------------------------
# Request model
# ---------------------------------------------------------------------------


class SleepLogRequest(BaseModel):
    """Manual sleep log — all fields optional except duration or bed/wake times."""

    duration_hours: Optional[float] = Field(None, ge=0, le=24)
    sleep_quality: Optional[int] = Field(None, ge=1, le=10)
    bedtime: Optional[str] = None  # "11:30 PM" or "23:30"
    wake_time: Optional[str] = None  # "7:00 AM" or "07:00"
    restfulness: Optional[str] = None  # very_rested / rested / okay / tired / exhausted
    time_to_fall_asleep_minutes: Optional[int] = Field(None, ge=0)
    nap: Optional[bool] = None
    notes: Optional[str] = None
    event_date: Optional[str] = None  # ISO date, defaults to today


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/log", status_code=201, response_model=SleepLogResponse)
def log_sleep(
    body: SleepLogRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Log sleep manually from the app.

    Creates a SleepEvent and triggers the morning recovery assessment
    (same as when sleep is logged via voice conversation).

    At least one of duration_hours, bedtime+wake_time, or sleep_quality
    must be provided.
    """
    user_id: str = user["uid"]

    logger.info(
        "[SLEEP-LOG] ENTRY user=%s duration=%s quality=%s bedtime=%s wake=%s restfulness=%s nap=%s",
        user_id,
        body.duration_hours,
        body.sleep_quality,
        body.bedtime,
        body.wake_time,
        body.restfulness,
        body.nap,
    )

    # Validate: at least some sleep data provided
    if (
        body.duration_hours is None
        and body.sleep_quality is None
        and body.bedtime is None
    ):
        logger.warning(
            "[SLEEP-LOG] REJECTED user=%s: no duration, quality, or bedtime provided",
            user_id,
        )
        from fastapi import HTTPException
        raise HTTPException(
            400,
            "Provide at least duration_hours, sleep_quality, or bedtime",
        )

    # Parse event date
    if body.event_date:
        try:
            event_date = datetime.fromisoformat(body.event_date)
            if event_date.tzinfo is None:
                event_date = event_date.replace(tzinfo=timezone.utc)
        except ValueError:
            from fastapi import HTTPException
            raise HTTPException(400, "Invalid event_date format. Use ISO format.")
    else:
        event_date = datetime.now(timezone.utc)

    # Parse restfulness enum if provided
    restfulness = None
    if body.restfulness:
        try:
            restfulness = Restfulness(body.restfulness)
        except ValueError:
            pass  # Ignore invalid values

    # Create (or merge into existing) SleepEvent via the service layer.
    # The service handles one-main-sleep-per-day deduplication: if a main
    # sleep already exists for this calendar day, the incoming data is
    # merged into it rather than creating a duplicate.
    from calorify.app.sleep.service import SleepService

    event_data = {
        "event_date": event_date.isoformat(),
        "duration_hours": body.duration_hours,
        "sleep_quality": body.sleep_quality,
        "bedtime": body.bedtime,
        "wake_time": body.wake_time,
        "restfulness": restfulness.value if restfulness else None,
        "time_to_fall_asleep_minutes": body.time_to_fall_asleep_minutes,
        "nap": body.nap,
        "notes": body.notes,
    }
    # Strip None values so the merge logic doesn't see them as explicit nulls
    event_data = {k: v for k, v in event_data.items() if v is not None}

    repo = SleepRepository(db)
    service = SleepService(repo)
    event_id = service.create(
        event_data=event_data,
        user_id=user_id,
        source=EventSource.MANUAL,
    )

    logger.info(
        "[SLEEP-LOG] ✓ event_id=%s user=%s (%.1fh, quality=%s)",
        event_id,
        user_id,
        body.duration_hours or 0,
        body.sleep_quality,
    )

    # Trigger async recompute of check-in context so the next voice
    # session won't re-ask about sleep.
    try:
        from calorify.app.check_in_context import CheckInContextOrchestrator
        CheckInContextOrchestrator().request_recompute(
            user_id, reason="manual_sleep_log",
        )
    except Exception:
        logger.debug(
            "[SLEEP-LOG] Check-in context recompute trigger failed for %s",
            user_id, exc_info=True,
        )

    # Enqueue async recovery assessment (sleep is the gate, but we don't
    # want to block the HTTP response on an LLM call — see v1 where this
    # took 9+ seconds and hung the Flutter sheet). The postConversationWorker
    # SQS consumer picks up the job_type="recovery_assessment" message and
    # runs run_morning_assessment in the background. Flutter polls
    # GET /v2/recovery to see when the result is ready.
    recovery_queued = False
    if not body.nap:  # Only trigger for main sleep, not naps
        try:
            from calorify.core.queue import SQSClient

            sqs = SQSClient()
            sqs.send_event_job(
                user_id=user_id,
                payload={
                    "job_type": "recovery_assessment",
                    "user_id": user_id,
                    "sleep_event_id": str(event_id),
                },
            )
            recovery_queued = True
            logger.info(
                "[SLEEP-LOG] ✓ SQS enqueued recovery_assessment user=%s event_id=%s",
                user_id,
                event_id,
            )
        except Exception as exc:
            logger.exception(
                "[SLEEP-LOG] SQS enqueue failed for recovery_assessment user=%s: %s",
                user_id,
                exc,
            )
            # Don't fail the sleep log — the event is already persisted.
            # The user can refresh the recovery card later or we can
            # retry via a nightly reconciliation job.

    from calorify.core.utils import serialize_doc
    return serialize_doc({
        "event_id": str(event_id),
        "status": "created",
        "recovery_queued": recovery_queued,
    })
