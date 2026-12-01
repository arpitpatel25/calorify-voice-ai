"""
Energy module schemas — event, memory, and supporting models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName


class TimeOfDay(str, Enum):
    """Recognised times of day for energy logging."""

    MORNING = "morning"
    MID_MORNING = "mid_morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    NIGHT = "night"


class EnergyTrend(str, Enum):
    """Recognised energy trends."""

    RISING = "rising"
    STABLE = "stable"
    DECLINING = "declining"
    CRASHED = "crashed"


class ContributingFactor(str, Enum):
    """Known contributing factors for energy levels."""

    POOR_SLEEP = "poor_sleep"
    CAFFEINE = "caffeine"
    BIG_MEAL = "big_meal"
    EXERCISE = "exercise"
    STRESS = "stress"
    DEHYDRATION = "dehydration"


class EnergyEvent(BaseEvent):
    """Energy-specific event stored in the ``EnergyEvent`` collection."""

    module: ModuleName = ModuleName.ENERGY
    time_of_day: Optional[TimeOfDay] = None
    energy_level: Optional[int] = Field(default=None, ge=1, le=10)
    trend: Optional[EnergyTrend] = None
    contributing_factors: list[ContributingFactor] = Field(default_factory=list)
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        if self.time_of_day is not None:
            data["time_of_day"] = self.time_of_day.value
        if self.trend is not None:
            data["trend"] = self.trend.value
        data["contributing_factors"] = [f.value for f in self.contributing_factors]
        return data


class EnergyBaselines(BaseModel):
    """Computed baseline metrics for a user's energy history."""

    typical_energy_level: Optional[float] = None
    last_calculated: Optional[datetime] = None


class EnergyEventLLMResponse(BaseModel):
    """LLM extraction schema for energy events."""

    event_date: datetime
    time_of_day: Optional[TimeOfDay] = None
    energy_level: Optional[int] = None
    trend: Optional[EnergyTrend] = None
    contributing_factors: list[ContributingFactor] = Field(default_factory=list)
    notes: Optional[str] = None


class EnergyMemory(BaseModuleMemory):
    """Persistent memory document for the energy module."""

    module: ModuleName = ModuleName.ENERGY
    baselines: EnergyBaselines = Field(default_factory=EnergyBaselines)
