"""
Routine API routes — CRUD endpoints for user workout routines.

Mounted at ``/v2/routines`` in server.py.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    RoutineCreateResponse,
    RoutineDeleteResponse,
    RoutineDetailResponse,
    RoutineDuplicateResponse,
    RoutineParseResponse,
)
from calorify.app.routine.schema import Routine
from calorify.app.routine.service import RoutineService

logger = logging.getLogger(__name__)

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class RoutineCreateRequest(BaseModel):
    """Request body for creating a routine."""

    name: str
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    blocks: list[dict[str, Any]] = Field(default_factory=list)


class RoutineUpdateRequest(BaseModel):
    """Request body for updating a routine.

    All fields are optional — only provided fields are updated.
    Blocks are replaced entirely if provided (not merged).
    """

    name: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[list[str]] = None
    blocks: Optional[list[dict[str, Any]]] = None


class RoutineDuplicateRequest(BaseModel):
    """Request body for duplicating a routine."""

    new_name: Optional[str] = None


class RoutineResponse(BaseModel):
    """Single routine in an API response."""

    id: str
    user_id: str
    name: str
    description: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    blocks: list[dict[str, Any]] = Field(default_factory=list)
    times_completed: int = 0
    last_used_at: Optional[str] = None
    is_archived: bool = False
    created_at: str
    updated_at: str


class RoutineListResponse(BaseModel):
    """Paginated list of routines."""

    routines: list[dict[str, Any]]
    count: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _service(db: Database) -> RoutineService:
    return RoutineService(db)


def _routine_to_dict(routine: Routine) -> dict[str, Any]:
    """Serialise a Routine to a JSON-safe dict."""
    data = routine.model_dump(by_alias=False, mode="json")
    # Map internal 'id' to response-friendly 'id'
    if routine.id:
        data["id"] = routine.id
    return data


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Parse (LLM-powered) — MUST be before /{routine_id} routes
# ---------------------------------------------------------------------------


class ExerciseParseInput(BaseModel):
    """Single exercise to parse."""

    exercise_name: str
    target: str
    notes: Optional[str] = None


class RoutineParseRequest(BaseModel):
    """Request body for parsing free-text exercises into structured routine steps."""

    exercises: list[ExerciseParseInput] = Field(..., min_length=1)


@router.post("/parse", response_model=RoutineParseResponse)
def parse_routine_exercises(
    body: RoutineParseRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Parse free-text exercise targets into structured RoutineStep fields."""
    from calorify.app.routine.parse import ExerciseInput, parse_exercises

    inputs = [
        ExerciseInput(
            exercise_name=ex.exercise_name,
            target=ex.target,
            notes=ex.notes,
        )
        for ex in body.exercises
    ]

    parsed_steps = parse_exercises(inputs)
    return {"steps": parsed_steps, "count": len(parsed_steps)}


# ---------------------------------------------------------------------------
# CRUD Routes
# ---------------------------------------------------------------------------


@router.post("", status_code=201, response_model=RoutineCreateResponse)
def create_routine(
    body: RoutineCreateRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Create a new workout routine."""
    svc = _service(db)
    user_id: str = user["uid"]

    routine_id = svc.create_routine(
        user_id=user_id,
        name=body.name,
        description=body.description,
        tags=body.tags,
        blocks=[b.model_dump() if hasattr(b, "model_dump") else b for b in body.blocks],
    )
    return {"routine_id": routine_id}


@router.get("")
def list_routines(
    tag: Optional[str] = Query(default=None),
    include_archived: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    skip: int = Query(default=0, ge=0),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> RoutineListResponse:
    """List routines for the authenticated user."""
    svc = _service(db)
    user_id: str = user["uid"]

    routines = svc.list_routines(
        user_id,
        include_archived=include_archived,
        tag=tag,
        limit=limit,
        skip=skip,
    )
    serialised = [_routine_to_dict(r) for r in routines]
    return RoutineListResponse(routines=serialised, count=len(serialised))


@router.get("/{routine_id}", response_model=RoutineDetailResponse)
def get_routine(
    routine_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Get a single routine by ID."""
    svc = _service(db)
    routine = svc.get_routine(routine_id)
    return _routine_to_dict(routine)


@router.put("/{routine_id}", response_model=RoutineDetailResponse)
def update_routine(
    routine_id: str,
    body: RoutineUpdateRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Update a routine. Blocks are replaced entirely if provided."""
    svc = _service(db)
    user_id: str = user["uid"]

    updated = svc.update_routine(
        routine_id,
        user_id=user_id,
        name=body.name,
        description=body.description,
        tags=body.tags,
        blocks=body.blocks,
    )
    return _routine_to_dict(updated)


@router.delete("/{routine_id}", response_model=RoutineDeleteResponse)
def delete_routine(
    routine_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    """Soft-delete (archive) a routine."""
    svc = _service(db)
    user_id: str = user["uid"]

    svc.archive_routine(routine_id, user_id=user_id)
    return {"status": "archived", "routine_id": routine_id}


@router.post("/{routine_id}/duplicate", response_model=RoutineDuplicateResponse)
def duplicate_routine(
    routine_id: str,
    body: RoutineDuplicateRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Create a copy of an existing routine."""
    svc = _service(db)
    user_id: str = user["uid"]

    new_id = svc.duplicate_routine(
        routine_id,
        user_id=user_id,
        new_name=body.new_name,
    )
    return {"routine_id": new_id, "duplicated_from": routine_id}


