"""
Contextual module schemas — event, memory, and supporting models.

Collection: ``ContextualEvent``   Module: ``contextual``
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ContextType(str, Enum):
    """Recognised context types that may affect health routines."""

    TRAVEL = "travel"
    WORK_STRESS = "work_stress"
    LIFE_EVENT = "life_event"
    SCHEDULE_DISRUPTION = "schedule_disruption"
    ENVIRONMENT = "environment"
    SOCIAL = "social"
    OTHER = "other"


class WorkStressType(str, Enum):
    """Types of work-related stress."""

    DEADLINE = "deadline"
    PRESENTATION = "presentation"
    CONFLICT = "conflict"
    LONG_HOURS = "long_hours"
    TRAVEL = "travel"
    OTHER = "other"


class LifeEventType(str, Enum):
    """Types of significant life events."""

    CELEBRATION = "celebration"
    LOSS = "loss"
    MOVING = "moving"
    RELATIONSHIP = "relationship"
    FINANCIAL = "financial"
    HEALTH_SCARE = "health_scare"
    OTHER = "other"


class LifeEventDuration(str, Enum):
    """Duration of a life event's impact."""

    ONE_DAY = "one_day"
    FEW_DAYS = "few_days"
    ONGOING = "ongoing"


class ContextualImpact(str, Enum):
    """Areas impacted by a contextual event."""

    SLEEP_SCHEDULE = "sleep_schedule"
    MEAL_TIMING = "meal_timing"
    TRAINING_SCHEDULE = "training_schedule"
    SUPPLEMENT_ROUTINE = "supplement_routine"
    STRESS_LEVEL = "stress_level"


class WorkType(str, Enum):
    """Types of work arrangements."""

    OFFICE = "office"
    REMOTE = "remote"
    SHIFT_WORK = "shift_work"
    STUDENT = "student"


class TypicalSchedule(str, Enum):
    """Typical work schedule patterns."""

    NINE_TO_FIVE = "9-5"
    FLEXIBLE = "flexible"
    ROTATING = "rotating"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class TravelData(BaseModel):
    """Travel-specific contextual data."""

    destination: Optional[str] = None
    timezone_change: Optional[bool] = None
    timezone_from: Optional[str] = None
    timezone_to: Optional[str] = None
    travel_duration_hours: Optional[float] = None
    return_date: Optional[str] = None


class WorkData(BaseModel):
    """Work-specific contextual data."""

    stress_level: Optional[int] = Field(default=None, ge=1, le=10)
    hours_worked: Optional[float] = None
    type: Optional[WorkStressType] = None


class LifeEventData(BaseModel):
    """Life-event-specific contextual data."""

    event_type: Optional[LifeEventType] = None
    emotional_impact: Optional[int] = Field(default=None, ge=1, le=10)
    duration: Optional[LifeEventDuration] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class ContextualEvent(BaseEvent):
    """Contextual event stored in the ``ContextualEvent`` collection."""

    module: ModuleName = ModuleName.CONTEXTUAL

    context_type: ContextType
    description: Optional[str] = None
    severity_impact: Optional[int] = Field(default=None, ge=1, le=10)
    travel_data: Optional[TravelData] = None
    work_data: Optional[WorkData] = None
    life_event_data: Optional[LifeEventData] = None
    impacts: List[ContextualImpact] = Field(default_factory=list)
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()

        data["context_type"] = self.context_type.value

        # Serialize impacts list enums
        if data.get("impacts"):
            data["impacts"] = [i.value if hasattr(i, "value") else i for i in self.impacts]

        # Serialize nested sub-model enums
        if data.get("work_data") and self.work_data and self.work_data.type is not None:
            data["work_data"]["type"] = self.work_data.type.value

        if data.get("life_event_data") and self.life_event_data:
            if self.life_event_data.event_type is not None:
                data["life_event_data"]["event_type"] = self.life_event_data.event_type.value
            if self.life_event_data.duration is not None:
                data["life_event_data"]["duration"] = self.life_event_data.duration.value

        return data


class ContextualEventLLMResponse(BaseModel):
    """LLM extraction schema for contextual events."""

    event_date: datetime
    context_type: ContextType
    description: Optional[str] = None
    severity_impact: Optional[int] = Field(default=None, ge=1, le=10)
    travel_data: Optional[TravelData] = None
    work_data: Optional[WorkData] = None
    life_event_data: Optional[LifeEventData] = None
    impacts: List[ContextualImpact] = Field(default_factory=list)
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Memory — baselines
# ---------------------------------------------------------------------------


class ContextualBaselines(BaseModel):
    """Computed baseline metrics for a user's contextual history."""

    work_type: Optional[WorkType] = None
    typical_schedule: Optional[TypicalSchedule] = None
    last_calculated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory document
# ---------------------------------------------------------------------------


class ContextualMemory(BaseModuleMemory):
    """Persistent memory document for the contextual module."""

    module: ModuleName = ModuleName.CONTEXTUAL
    baselines: ContextualBaselines = Field(default_factory=ContextualBaselines)
