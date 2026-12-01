"""
Conversation API routes — post-conversation processing status and summaries.

- GET    /v2/conversations/{id}/status   — poll processing status
- GET    /v2/conversations/{id}/summary  — fetch formatted summary
- GET    /v2/users/me/latest-summary     — latest unreviewed summary
- POST   /v2/conversations/{id}/reviewed — mark summary as seen
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

# Only surface an unreviewed summary if the conversation finished within
# this window. Prevents ancient unacknowledged calls (e.g. a broken test
# from weeks ago) from resurfacing on the home banner every app launch.
LATEST_SUMMARY_MAX_AGE_HOURS = 24

from fastapi import APIRouter, Depends, HTTPException
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    ConversationStatusResponse,
    ConversationSummaryResponse,
    LatestSummaryResponse,
)
from calorify.app.conversation.repository import ConversationRepository
from calorify.core.exceptions import NotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["conversations"])


@router.get("/v2/conversations/{conversation_id}/status", response_model=ConversationStatusResponse)
def get_conversation_status(
    conversation_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Poll processing status for a conversation."""
    repo = ConversationRepository(db)
    conv = repo.get_by_id(conversation_id)
    logger.info(
        "[CONV-STATUS] conversation_id=%s, requesting_user=%s, "
        "conv_exists=%s, conv_user_id=%s, match=%s",
        conversation_id,
        user.get("uid"),
        conv is not None,
        conv.user_id if conv else "N/A",
        (conv.user_id == user["uid"]) if conv else False,
    )
    if conv is None or conv.user_id != user["uid"]:
        logger.warning(
            "[CONV-STATUS] 404 — conv_user=%s != requesting_user=%s",
            conv.user_id if conv else "N/A",
            user.get("uid"),
        )
        raise NotFoundError(entity="Conversation", entity_id=conversation_id)

    events_logged = 0
    modules_involved = []
    if conv.ui_summary:
        events_logged = conv.ui_summary.events_logged
        modules_involved = conv.ui_summary.modules_involved

    return {
        "conversation_id": conversation_id,
        "status": conv.status.value if hasattr(conv.status, "value") else conv.status,
        "processing_status": conv.processing_status,
        "processing_completed_at": conv.processing_completed_at.isoformat() if conv.processing_completed_at else None,
        "events_logged": events_logged,
        "modules_involved": modules_involved,
    }


@router.get("/v2/conversations/{conversation_id}/summary", response_model=ConversationSummaryResponse)
def get_conversation_summary(
    conversation_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch the UI summary for a conversation. Only available after processing completes."""
    repo = ConversationRepository(db)
    conv = repo.get_by_id(conversation_id)
    if conv is None or conv.user_id != user["uid"]:
        raise NotFoundError(entity="Conversation", entity_id=conversation_id)

    if conv.processing_status != "completed" or conv.ui_summary is None:
        raise HTTPException(
            status_code=202,
            detail="Processing not yet complete",
        )

    return {
        "conversation_id": conversation_id,
        "mode": conv.ui_summary.mode,
        "items": [
            {"module": item.module, "text": item.text, "event_id": item.event_id}
            for item in conv.ui_summary.items
        ],
        "workout_headline": conv.ui_summary.workout_headline,
        "events_logged": conv.ui_summary.events_logged,
        "modules_involved": conv.ui_summary.modules_involved,
        "summary_reviewed": conv.summary_reviewed,
    }


@router.get("/v2/users/me/latest-summary", response_model=LatestSummaryResponse)
def get_latest_summary(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch the latest unreviewed conversation summary for the current user.

    Scoped to conversations that finished within the last
    ``LATEST_SUMMARY_MAX_AGE_HOURS`` so old unacknowledged calls don't keep
    resurfacing on the home banner forever.
    """
    user_id = user["uid"]
    cutoff = datetime.now(timezone.utc) - timedelta(
        hours=LATEST_SUMMARY_MAX_AGE_HOURS,
    )

    doc = db["Conversation"].find_one(
        {
            "user_id": user_id,
            "processing_status": "completed",
            "summary_reviewed": {"$ne": True},
            "ui_summary": {"$ne": None},
            "ended_at": {"$gte": cutoff},
        },
        sort=[("ended_at", -1)],
    )

    if doc is None:
        return {"available": False}

    ui_summary = doc.get("ui_summary", {})
    return {
        "available": True,
        "conversation_id": str(doc["_id"]),
        "mode": ui_summary.get("mode"),
        "items": [
            {"module": i.get("module", ""), "text": i.get("text", ""), "event_id": i.get("event_id")}
            for i in ui_summary.get("items", [])
        ],
        "workout_headline": ui_summary.get("workout_headline"),
        "events_logged": ui_summary.get("events_logged", 0),
        "modules_involved": ui_summary.get("modules_involved", []),
    }


@router.post("/v2/conversations/{conversation_id}/reviewed")
def mark_summary_reviewed(
    conversation_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    """Mark a conversation summary as reviewed/dismissed by the user."""
    repo = ConversationRepository(db)
    conv = repo.get_by_id(conversation_id)
    if conv is None or conv.user_id != user["uid"]:
        raise NotFoundError(entity="Conversation", entity_id=conversation_id)

    repo.update(conversation_id, {
        "summary_reviewed": True,
        "summary_reviewed_at": datetime.now(timezone.utc),
    })

    return {"status": "reviewed", "conversation_id": conversation_id}
