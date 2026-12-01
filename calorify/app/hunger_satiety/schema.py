"""
Hunger & Satiety module schemas — event, memory, and supporting models.

Collection: ``HungerSatietyEvent``   Module: ``hunger_satiety``
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class TimeOfDay(str, Enum):
    """Time of day for hunger/satiety observation."""

    MORNING = "morning"
    MID_MORNING = "mid_morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    NIGHT = "night"


class HungerContext(str, Enum):
    """Context for when hunger/satiety was observed."""

    BEFORE_MEAL = "before_meal"
    AFTER_MEAL = "after_meal"
    BETWEEN_MEALS = "between_meals"
    CRAVING = "craving"


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class HungerSatietyEvent(BaseEvent):
    """Hunger-satiety-specific event stored in the ``HungerSatietyEvent`` collection."""

    module: ModuleName = ModuleName.HUNGER_SATIETY

    time_of_day: TimeOfDay
    hunger_level: int = Field(ge=1, le=10)
    satiety_level: Optional[int] = Field(default=None, ge=1, le=10)
    context: Optional[HungerContext] = None
    craving: Optional[str] = None
    hours_since_last_meal: Optional[float] = None
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()

        data["time_of_day"] = self.time_of_day.value

        if self.context is not None:
            data["context"] = self.context.value

        return data


class HungerSatietyEventLLMResponse(BaseModel):
    """LLM extraction schema for hunger and satiety events."""

    event_date: datetime
    time_of_day: TimeOfDay
    hunger_level: int = Field(ge=1, le=10)
    satiety_level: Optional[int] = Field(default=None, ge=1, le=10)
    context: Optional[HungerContext] = None
    craving: Optional[str] = None
    hours_since_last_meal: Optional[float] = None
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Memory — baselines
# ---------------------------------------------------------------------------


class HungerSatietyBaselines(BaseModel):
    """Computed baseline metrics for a user's hunger and satiety history."""

    typical_satiety_duration: Optional[float] = None
    last_calculated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory document
# ---------------------------------------------------------------------------


class HungerSatietyMemory(BaseModuleMemory):
    """Persistent memory document for the hunger and satiety module."""

    module: ModuleName = ModuleName.HUNGER_SATIETY
    baselines: HungerSatietyBaselines = Field(default_factory=HungerSatietyBaselines)
