"""
Router factory — auto-generates CRUD routers for every registered module.

IMPORTANT: Route handler closures are created via a factory function to avoid
the classic Python closure-in-loop bug where all handlers would reference the
last module iterated.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    EventCreateResponse,
    EventDeleteResponse,
    EventDetailResponse,
    EventListResponse,
    EventUpdateResponse,
    MemoryResponse,
)
from calorify.core.base_module import BaseModule
from calorify.core.base_service import BaseService
from calorify.core.enums import EventSource
from calorify.core.exceptions import CalorifyError
from calorify.core.registry import ModuleRegistry

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class EventCreateRequest(BaseModel):
    """Request body for creating a new event."""

    event_data: dict[str, Any]
    source: EventSource = EventSource.MANUAL


class EventUpdateRequest(BaseModel):
    """Request body for updating an existing event."""

    updates: dict[str, Any]



# ---------------------------------------------------------------------------
# Factory function — creates a router for a single module
# ---------------------------------------------------------------------------


def _create_module_router(module: BaseModule) -> APIRouter:
    """Build a CRUD router for *module*.

    Each call to this function creates a fresh closure scope, which prevents
    the closure-in-loop bug: without this factory, all route handlers would
    capture the same loop variable and therefore reference whichever module
    was bound last.
    """
    router = APIRouter()

    # ---- POST /events ----
    @router.post("/events", status_code=201, response_model=EventCreateResponse)
    def create_event(
        body: EventCreateRequest,
        db: Database = Depends(get_db),
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        """Create a new event for this module."""
        service = _build_service(module, db)
        user_id: str = user["uid"]

        logger.info(
            "[MODULE-CREATE] ENTRY module=%s user=%s fields=%s source=%s",
            module.name.value,
            user_id,
            list(body.event_data.keys()),
            body.source,
        )

        body.event_data.setdefault("module", module.name.value)
        body.event_data.setdefault("event_date", datetime.utcnow().isoformat())

        # --- Menstrual cycle: gender gate + cycle_id stamping ---
        if module.name.value == "menstrual_cycle":
            from fastapi import HTTPException

            # Gender gate: only female users can create menstrual events
            user_doc = db["User"].find_one(
                {"user_id": user_id}, {"gender": 1},
            )
            user_gender = (user_doc or {}).get("gender")
            if user_gender and user_gender != "female":
                raise HTTPException(
                    400,
                    "Menstrual cycle tracking is only available for female users.",
                )

            # Stamp cycle_id from current memory if not already set
            if not body.event_data.get("cycle_id"):
                mem_doc = db["MenstrualCycleMemory"].find_one(
                    {"user_id": user_id},
                    {"current_cycle.cycle_id": 1},
                )
                if mem_doc:
                    cid = (mem_doc.get("current_cycle") or {}).get("cycle_id")
                    if cid:
                        body.event_data["cycle_id"] = cid

        try:
            event_id = service.create(
                event_data=body.event_data,
                user_id=user_id,
                source=body.source,
            )
        except Exception as exc:
            logger.exception(
                "[MODULE-CREATE] ✗ FAILED module=%s user=%s: %s",
                module.name.value,
                user_id,
                exc,
            )
            raise
        logger.info(
            "[MODULE-CREATE] ✓ created module=%s event_id=%s user=%s",
            module.name.value,
            event_id,
            user_id,
        )
        return {"event_id": event_id}

    # ---- GET /events ----
    @router.get("/events", response_model=EventListResponse)
    def list_events(
        start_date: Optional[datetime] = Query(default=None),
        end_date: Optional[datetime] = Query(default=None),
        limit: int = Query(default=50, ge=1, le=500),
        skip: int = Query(default=0, ge=0),
        db: Database = Depends(get_db),
        user: dict[str, Any] = Depends(get_current_user),
    ) -> EventListResponse:
        """List events for the authenticated user with optional date filtering."""
        service = _build_service(module, db)
        user_id: str = user["uid"]

        events = service.list(
            user_id=user_id,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
            skip=skip,
        )
        serialised = [_event_to_dict(e) for e in events]
        return EventListResponse(events=serialised, count=len(serialised))

    # ---- GET /events/{event_id} ----
    @router.get("/events/{event_id}", response_model=EventDetailResponse)
    def get_event(
        event_id: str,
        db: Database = Depends(get_db),
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, Any]:
        """Retrieve a single event by its ID."""
        service = _build_service(module, db)
        event = service.get(event_id)
        return _event_to_dict(event)

    # ---- PUT /events/{event_id} ----
    @router.put("/events/{event_id}", response_model=EventUpdateResponse)
    def update_event(
        event_id: str,
        body: EventUpdateRequest,
        db: Database = Depends(get_db),
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, str]:
        """Update an existing event."""
        service = _build_service(module, db)
        service.update(event_id, body.updates)
        logger.info(
            "Updated %s event %s",
            module.name.value,
            event_id,
        )
        return {"status": "updated", "event_id": event_id}

    # ---- DELETE /events/{event_id} ----
    @router.delete("/events/{event_id}", response_model=EventDeleteResponse)
    def delete_event(
        event_id: str,
        db: Database = Depends(get_db),
        user: dict[str, Any] = Depends(get_current_user),
    ) -> dict[str, str]:
        """Soft-delete an event."""
        service = _build_service(module, db)
        service.delete(event_id)
        logger.info(
            "Deleted %s event %s",
            module.name.value,
            event_id,
        )
        return {"status": "deleted", "event_id": event_id}

    # ---- GET /memory ----
    if module.has_memory:
        @router.get("/memory", response_model=MemoryResponse)
        def get_memory(
            db: Database = Depends(get_db),
            user: dict[str, Any] = Depends(get_current_user),
        ) -> dict[str, Any]:
            """Fetch the module's memory document (baselines, templates)."""
            user_id: str = user["uid"]
            collection_name = _module_to_memory_collection(module.name.value)
            doc = db[collection_name].find_one({"user_id": user_id})
            if doc is None:
                return {"available": False}
            # Remove MongoDB internal fields and serialize datetimes
            from calorify.core.utils import serialize_doc
            doc.pop("_id", None)
            return {"available": True, "memory": serialize_doc(doc)}

    return router


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _module_to_memory_collection(module_name: str) -> str:
    """Convert module name to PascalCase memory collection name.

    Examples: "nutrition" → "NutritionMemory", "mental_state" → "MentalStateMemory"
    """
    parts = module_name.split("_")
    pascal = "".join(part.capitalize() for part in parts)
    return f"{pascal}Memory"


def _build_service(module: BaseModule, db: Database) -> BaseService:
    """Instantiate the module's repository and service for the current request."""
    repo = module.create_repository(db)
    return module.create_service(repo)


def _event_to_dict(event: Any) -> dict[str, Any]:
    """Serialise a BaseEvent instance to a JSON-safe dict.

    Converts all datetime objects to ISO strings and enums to their values
    so the result is safe for JSON serialization.
    """
    from calorify.core.utils import serialize_doc

    data = event.model_dump(by_alias=False)
    # Run recursive serialization (handles datetimes, ObjectIds, enums)
    data = serialize_doc(data)
    return data


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def create_module_routers(registry: ModuleRegistry) -> list[APIRouter]:
    """Generate CRUD routers for all registered modules.

    Returns a list of ``(prefix, router)`` tuples ready to be included on
    the main FastAPI application.

    Each module's routes are mounted under ``/modules/{module_name}``.
    """
    routers: list[tuple[str, APIRouter]] = []

    for module in registry.get_all():
        module_name = module.name.value
        router = _create_module_router(module)
        prefix = f"/modules/{module_name}"
        routers.append((prefix, router))
        logger.info(
            "Created router for module '%s' at prefix '%s'",
            module_name,
            prefix,
        )

    return routers
