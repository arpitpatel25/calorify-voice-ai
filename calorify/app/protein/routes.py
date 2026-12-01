"""
Protein tracking API routes.

- GET  /v2/protein/progress — today's consumption vs target
- GET  /v2/protein/history  — daily records for the last N days
- PUT  /v2/protein/target   — set daily protein target
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    ProteinHistoryResponse,
    ProteinProgressResponse,
    ProteinTargetResponse,
)
from calorify.app.protein.service import (
    get_protein_history,
    get_protein_progress,
    set_protein_target,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/protein", tags=["protein"])


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class SetTargetRequest(BaseModel):
    target_g: float = Field(..., gt=0, description="Daily protein target in grams")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.get("/progress", response_model=ProteinProgressResponse)
def progress(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Get today's protein progress — consumed, target, percentage, met."""
    return get_protein_progress(user["uid"], db)


@router.get("/history", response_model=ProteinHistoryResponse)
def history(
    days: int = Query(default=14, ge=1, le=90),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Get daily protein history for the last N days."""
    records = get_protein_history(user["uid"], days, db)
    return {"days_requested": days, "records": records, "count": len(records)}


@router.put("/target", response_model=ProteinTargetResponse)
def target(
    body: SetTargetRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Set daily protein target."""
    set_protein_target(user["uid"], body.target_g, db)
    return {"status": "updated", "target_g": body.target_g}
