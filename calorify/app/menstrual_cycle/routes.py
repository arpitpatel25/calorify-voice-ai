"""
Menstrual cycle API routes.

- POST /v2/menstrual-cycle/log — manual period/symptom logging with instant cycle state trigger
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import MenstrualCycleLogResponse
from calorify.app.menstrual_cycle.schema import (
    CycleEventType,
    CyclePhase,
    CycleSymptom,
    CycleSymptomName,
    FlowIntensity,
    MenstrualCycleEvent,
    TrainingImpact,
)
from calorify.core.enums import EventSource

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/menstrual-cycle", tags=["menstrual-cycle"])


# ---------------------------------------------------------------------------
# Request model
# ---------------------------------------------------------------------------


class SymptomEntry(BaseModel):
    symptom: str  # CycleSymptomName value
    severity: int = Field(..., ge=1, le=10)


class MenstrualCycleLogRequest(BaseModel):
    """Manual menstrual cycle log — period start/end or daily symptoms."""

    event_type: str  # period_start / period_end / symptom_log / daily_log
    flow_intensity: Optional[str] = None  # light / medium / heavy / spotting
    symptoms: List[SymptomEntry] = Field(default_factory=list)
    energy_level: Optional[int] = Field(None, ge=1, le=10)
    mood: Optional[str] = None
    training_impact: Optional[str] = None  # no_impact / reduced_intensity / modified_workout / skipped
    notes: Optional[str] = None
    event_date: Optional[str] = None  # ISO date, defaults to today


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/log", status_code=201, response_model=MenstrualCycleLogResponse)
def log_menstrual_cycle(
    body: MenstrualCycleLogRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Log period start/end or daily symptoms manually.

    If event_type is 'period_start', instantly updates cycle state
    (resets to day 1, phase=menstrual, recalculates prediction).
    """
    user_id: str = user["uid"]

    # Parse event date
    if body.event_date:
        try:
            event_date = datetime.fromisoformat(body.event_date)
            if event_date.tzinfo is None:
                event_date = event_date.replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(400, "Invalid event_date format. Use ISO format.")
    else:
        event_date = datetime.now(timezone.utc)

    # Parse enums safely
    event_type = None
    try:
        event_type = CycleEventType(body.event_type)
    except ValueError:
        raise HTTPException(400, f"Invalid event_type: {body.event_type}")

    flow_intensity = None
    if body.flow_intensity:
        try:
            flow_intensity = FlowIntensity(body.flow_intensity)
        except ValueError:
            pass

    training_impact = None
    if body.training_impact:
        try:
            training_impact = TrainingImpact(body.training_impact)
        except ValueError:
            pass

    # Parse symptoms
    symptoms = []
    for s in body.symptoms:
        try:
            symptom_name = CycleSymptomName(s.symptom)
            symptoms.append(CycleSymptom(symptom=symptom_name, severity=s.severity))
        except ValueError:
            logger.warning("[MENSTRUAL] Unknown symptom: %s, skipping", s.symptom)

    # --- Gender gate ---
    # Only female users should log menstrual cycle events. Read from User
    # doc (reliable — set during UI onboarding) not VoiceAIMemory.
    user_doc = db["User"].find_one({"user_id": user_id}, {"gender": 1})
    user_gender = (user_doc or {}).get("gender")
    if user_gender and user_gender != "female":
        raise HTTPException(
            400,
            "Menstrual cycle tracking is only available for female users.",
        )

    # --- Resolve cycle_id ---
    # For period_start: on_period_start() generates a new cycle_id.
    # For everything else: read current_cycle.cycle_id from memory.
    from calorify.app.menstrual_cycle.repository import MenstrualCycleRepository

    cycle_id = None
    cycle_result = None

    if event_type == CycleEventType.PERIOD_START:
        # Create event first (without cycle_id), then run on_period_start
        # to generate the new cycle_id, then stamp it back.
        event = MenstrualCycleEvent(
            user_id=user_id,
            event_date=event_date,
            logged_via=EventSource.MANUAL,
            event_type=event_type,
            flow_intensity=flow_intensity,
            symptoms=symptoms,
            energy_level=body.energy_level,
            mood=body.mood,
            training_impact=training_impact,
            notes=body.notes,
        )
        repo = MenstrualCycleRepository(db)
        event_id = repo.create(event)

        try:
            from calorify.pipeline.menstrual_cycle_state import on_period_start

            cycle_result = on_period_start(user_id, db, event_date)
            cycle_id = cycle_result.get("cycle_id")
            # Stamp the new cycle_id back on the event
            if cycle_id:
                from bson import ObjectId
                db["MenstrualCycleEvent"].update_one(
                    {"_id": ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id},
                    {"$set": {"cycle_id": cycle_id}},
                )
            logger.info(
                "[MENSTRUAL] Cycle state reset: day %d, cycle_id=%s, next predicted: %s",
                cycle_result.get("current_day", 1),
                cycle_id,
                cycle_result.get("next_period_predicted", "unknown"),
            )
        except Exception:
            logger.exception("[MENSTRUAL] Cycle state update failed (non-fatal)")
    else:
        # Non-period_start: read cycle_id from memory and stamp it
        memory = db["MenstrualCycleMemory"].find_one(
            {"user_id": user_id},
            {"current_cycle.cycle_id": 1},
        )
        if memory:
            cycle_id = (memory.get("current_cycle") or {}).get("cycle_id")

        event = MenstrualCycleEvent(
            user_id=user_id,
            event_date=event_date,
            logged_via=EventSource.MANUAL,
            event_type=event_type,
            cycle_id=cycle_id,
            flow_intensity=flow_intensity,
            symptoms=symptoms,
            energy_level=body.energy_level,
            mood=body.mood,
            training_impact=training_impact,
            notes=body.notes,
        )
        repo = MenstrualCycleRepository(db)
        event_id = repo.create(event)

    logger.info(
        "[MENSTRUAL] Manual log for user %s: type=%s, cycle_id=%s",
        user_id, body.event_type, cycle_id,
    )

    from calorify.core.utils import serialize_doc
    return serialize_doc({
        "event_id": str(event_id),
        "status": "created",
        "event_type": body.event_type,
        "cycle_id": cycle_id,
        "cycle_state_updated": cycle_result is not None,
        "cycle_state": cycle_result,
    })
