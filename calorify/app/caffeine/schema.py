"""
Caffeine module schemas — event, memory, and supporting models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class CaffeineSource(str, Enum):
    """Source of caffeine consumption."""

    COFFEE = "coffee"
    ESPRESSO = "espresso"
    TEA = "tea"
    ENERGY_DRINK = "energy_drink"
    PRE_WORKOUT = "pre_workout"
    SODA = "soda"
    OTHER = "other"


class CaffeineSize(str, Enum):
    """Drink size."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"
    XL = "xl"


class CaffeineTemplateStatus(str, Enum):
    """Frequency-based status of a caffeine habit."""

    ACTIVE = "active"
    OCCASIONAL = "occasional"
    LAPSED = "lapsed"


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class CaffeineEvent(BaseEvent):
    """Caffeine-specific event stored in the ``CaffeineEvent`` collection.

    The only required-ish field is ``drink_name`` (free text from the
    LLM, e.g. "Filter coffee", "Masala chai"). Everything else is
    optional — the v1 model only carried a description, a timestamp,
    and a meal reference, and that's enough for every UI today. The
    structured fields (source enum, caffeine_mg, energy_boost, jitters,
    crash_later, size) exist for future direct-log paths and analytics
    but are never populated by the meal-derivation pipeline.
    """

    module: ModuleName = ModuleName.CAFFEINE
    drink_name: Optional[str] = None
    source: Optional[CaffeineSource] = None
    caffeine_mg: Optional[float] = None
    size: Optional[CaffeineSize] = None
    time_consumed: Optional[str] = None
    energy_boost: Optional[int] = Field(default=None, ge=1, le=10)
    jitters: Optional[bool] = None
    crash_later: Optional[bool] = None
    notes: Optional[str] = None
    # Set when this event was auto-created by the nutrition processor
    # because the parent meal contained a caffeinated dish (effect_tags
    # included "caffeine"). Used by NutritionService.delete to cascade,
    # and by the processor's idempotent re-emit on edits/retries.
    derived_from_event_id: Optional[str] = None

    def to_mongo(self) -> Dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        if self.source is not None:
            data["source"] = self.source.value
        if self.size is not None:
            data["size"] = self.size.value
        return data


# ---------------------------------------------------------------------------
# Memory sub-models
# ---------------------------------------------------------------------------


class CaffeineBaselines(BaseModel):
    """Computed baseline metrics for a user's caffeine history."""

    typical_first_caffeine: Optional[str] = None
    late_caffeine_threshold: Optional[str] = None
    last_calculated: Optional[datetime] = None


class CaffeineHabit(BaseModel):
    """A single recurring caffeine habit entry."""

    source: Optional[CaffeineSource] = None
    usual_time: Optional[str] = None
    last_consumed: Optional[datetime] = None
    frequency_14d: Optional[int] = None
    status: Optional[CaffeineTemplateStatus] = None


class CaffeineTemplates(BaseModel):
    """Template patterns for a user's caffeine routine."""

    morning_caffeine: List[CaffeineHabit] = Field(default_factory=list)
    afternoon_caffeine: List[CaffeineHabit] = Field(default_factory=list)
    evening_caffeine: List[CaffeineHabit] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


class CaffeineEventLLMResponse(BaseModel):
    """LLM extraction schema for caffeine events."""

    event_date: datetime
    source: CaffeineSource = CaffeineSource.COFFEE
    drink_name: Optional[str] = None
    caffeine_mg: Optional[float] = None
    size: Optional[CaffeineSize] = None
    time_consumed: Optional[str] = None
    energy_boost: Optional[int] = None
    jitters: Optional[bool] = None
    crash_later: Optional[bool] = None
    notes: Optional[str] = None


class CaffeineMemory(BaseModuleMemory):
    """Persistent memory document for the caffeine module."""

    module: ModuleName = ModuleName.CAFFEINE
    baselines: CaffeineBaselines = Field(default_factory=CaffeineBaselines)
    templates: CaffeineTemplates = Field(default_factory=CaffeineTemplates)
