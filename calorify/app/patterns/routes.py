"""
Pattern API routes.

- GET  /v2/patterns/active                — active pattern cards (home screen + patterns tab)
- GET  /v2/patterns/active/{instance_id}  — active pattern instance detail
- GET  /v2/patterns/library               — all patterns (library tab)
- GET  /v2/patterns/library/{pattern_id}  — single pattern detail
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    ActivePatternDetailResponse,
    ActivePatternsResponse,
    PatternDetailResponse,
    PatternLibraryResponse,
)
from calorify.core.config import settings
from calorify.core.utils import serialize_doc

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/patterns", tags=["patterns"])


# ---------------------------------------------------------------------------
# Feature-flag guard
# ---------------------------------------------------------------------------
#
# When ``settings.PATTERNS_ENABLED`` is False (default), every GET endpoint
# on this router short-circuits to an empty response. Stale Flutter builds
# that still call /v2/patterns keep working, and we don't touch Mongo.


def _patterns_disabled() -> bool:
    return not settings.PATTERNS_ENABLED


# ---------------------------------------------------------------------------
# Active Patterns
# ---------------------------------------------------------------------------


@router.get("/active", response_model=ActivePatternsResponse)
def get_active_patterns(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch all active pattern instances with parent pattern details."""
    if _patterns_disabled():
        return {"cards": [], "count": 0}

    user_id: str = user["uid"]

    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})

    if not active_doc:
        return {"cards": [], "count": 0}

    # Filter to tracking instances only
    tracking_instances = [
        inst for inst in active_doc.get("active_patterns", [])
        if inst.get("status") == "tracking"
    ]

    if not tracking_instances:
        return {"cards": [], "count": 0}

    # Fetch parent pattern details for each instance
    cards = []
    for instance in tracking_instances:
        pattern = db["Pattern"].find_one(
            {"pattern_id": instance["pattern_id"]},
            {
                "pattern_name": 1,
                "pattern_description": 1,
                "pattern_type": 1,
                "confidence": 1,
                "statistics.times_confirmed": 1,
                "statistics.times_detected": 1,
                "statistics.confirmation_rate": 1,
                "suggestion_text": 1,
                "encouragement_text": 1,
                "warning_text": 1,
                "insight_text": 1,
                "intervention_type": 1,
            },
        )

        if pattern:
            pattern["_id"] = str(pattern["_id"])
            cards.append({
                "instance_id": instance.get("instance_id"),
                "pattern_id": instance.get("pattern_id"),
                "started_tracking": instance.get("started_tracking"),
                "relevance_window": instance.get("relevance_window"),
                "pattern_name": pattern.get("pattern_name"),
                "pattern_description": pattern.get("pattern_description"),
                "pattern_type": pattern.get("pattern_type"),
                "confidence": pattern.get("confidence"),
                "suggestion": pattern.get("suggestion_text")
                    or pattern.get("encouragement_text")
                    or pattern.get("warning_text")
                    or pattern.get("insight_text"),
                "statistics": pattern.get("statistics"),
            })

    return serialize_doc({"cards": cards, "count": len(cards)})


@router.get("/active/{instance_id}", response_model=ActivePatternDetailResponse)
def get_active_pattern_detail(
    instance_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch full detail for an active pattern instance."""
    if _patterns_disabled():
        raise HTTPException(404, "Patterns feature is disabled")

    user_id: str = user["uid"]

    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})
    if not active_doc:
        raise HTTPException(404, "No active patterns found")

    # Find the specific instance
    instance = None
    for inst in active_doc.get("active_patterns", []):
        if inst.get("instance_id") == instance_id:
            instance = inst
            break

    if not instance:
        raise HTTPException(404, f"Instance {instance_id} not found")

    # Get parent pattern (full document)
    pattern = db["Pattern"].find_one({"pattern_id": instance["pattern_id"]})
    if not pattern:
        raise HTTPException(404, "Parent pattern not found")

    pattern["_id"] = str(pattern["_id"])

    # Get recent evidence (last 3 entries)
    evidence = pattern.get("supporting_evidence", [])[-3:]

    return serialize_doc({
        "available": True,
        "current_instance": instance,
        "pattern": pattern,
        "recent_evidence": evidence,
    })


# ---------------------------------------------------------------------------
# Pattern Library
# ---------------------------------------------------------------------------


@router.get("/library", response_model=PatternLibraryResponse)
def get_pattern_library(
    sort: str = Query(default="recent", description="Sort by: recent, confidence, type"),
    include_invalidated: bool = Query(default=False),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch all patterns for the user (library view)."""
    if _patterns_disabled():
        return {"patterns": [], "count": 0}

    user_id: str = user["uid"]

    query: dict[str, Any] = {"user_id": user_id}
    if not include_invalidated:
        query["status"] = {"$ne": "invalidated"}

    # Determine sort order
    sort_field = "updated_at"
    if sort == "confidence":
        sort_field = "confidence"
    elif sort == "type":
        sort_field = "pattern_type"

    patterns = list(db["Pattern"].find(
        query,
        {
            "pattern_id": 1,
            "pattern_name": 1,
            "pattern_description": 1,
            "pattern_type": 1,
            "confidence": 1,
            "status": 1,
            "suggestion_text": 1,
            "encouragement_text": 1,
            "warning_text": 1,
            "insight_text": 1,
            "intervention_type": 1,
            "statistics": 1,
            "created_at": 1,
            "updated_at": 1,
        },
        sort=[(sort_field, -1)],
    ))

    # Get active pattern IDs for marking which are currently active
    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})
    active_pattern_ids = set()
    if active_doc:
        for inst in active_doc.get("active_patterns", []):
            if inst.get("status") == "tracking":
                active_pattern_ids.add(inst.get("pattern_id"))

    # Build response
    library = []
    for p in patterns:
        p["_id"] = str(p["_id"])
        p["is_active"] = p.get("pattern_id") in active_pattern_ids
        library.append(p)

    return serialize_doc({"patterns": library, "count": len(library)})


@router.get("/library/{pattern_id}", response_model=PatternDetailResponse)
def get_pattern_detail(
    pattern_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Fetch full detail for a single pattern."""
    if _patterns_disabled():
        raise HTTPException(404, "Patterns feature is disabled")

    user_id: str = user["uid"]

    pattern = db["Pattern"].find_one({
        "pattern_id": pattern_id,
        "user_id": user_id,
    })

    if not pattern:
        raise HTTPException(404, f"Pattern {pattern_id} not found")

    pattern["_id"] = str(pattern["_id"])

    # Check if currently active
    active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})
    is_active = False
    active_instance = None
    if active_doc:
        for inst in active_doc.get("active_patterns", []):
            if inst.get("pattern_id") == pattern_id and inst.get("status") == "tracking":
                is_active = True
                active_instance = inst
                break

    return serialize_doc({
        "available": True,
        "pattern": pattern,
        "is_active": is_active,
        "active_instance": active_instance,
    })
