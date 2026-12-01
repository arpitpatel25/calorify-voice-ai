"""
Alcohol module schemas — event, memory, and supporting models.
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


class DrinkType(str, Enum):
    """Type of alcoholic drink."""

    BEER = "beer"
    WINE = "wine"
    SPIRITS = "spirits"
    COCKTAIL = "cocktail"
    OTHER = "other"


class DrinkSize(str, Enum):
    """Size / serving style of the drink."""

    STANDARD = "standard"
    PINT = "pint"
    LARGE = "large"
    SHOT = "shot"
    GLASS = "glass"
    BOTTLE = "bottle"


class DrinkingContext(str, Enum):
    """Social context for the drinking session."""

    SOCIAL = "social"
    DINNER = "dinner"
    CELEBRATION = "celebration"
    RELAXATION = "relaxation"
    ALONE = "alone"
    OTHER = "other"


class DrinkingLocation(str, Enum):
    """Where the drinking took place."""

    HOME = "home"
    BAR = "bar"
    RESTAURANT = "restaurant"
    FRIENDS_HOUSE = "friend's_house"
    EVENT = "event"


class IntoxicationLevel(str, Enum):
    """Self-reported intoxication level."""

    SOBER = "sober"
    LIGHT_BUZZ = "light_buzz"
    TIPSY = "tipsy"
    DRUNK = "drunk"
    VERY_DRUNK = "very_drunk"


class SleepImpact(str, Enum):
    """Impact on sleep quality the following night."""

    BETTER = "better"
    NO_CHANGE = "no_change"
    WORSE = "worse"
    MUCH_WORSE = "much_worse"


class TrainingImpact(str, Enum):
    """Impact on next-day training."""

    NO_IMPACT = "no_impact"
    SLIGHT_IMPACT = "slight_impact"
    SIGNIFICANT_IMPACT = "significant_impact"
    SKIPPED_TRAINING = "skipped_training"


class AlcoholTemplateStatus(str, Enum):
    """Frequency-based status of an alcohol pattern."""

    ACTIVE = "active"
    OCCASIONAL = "occasional"
    LAPSED = "lapsed"


# ---------------------------------------------------------------------------
# Event sub-models
# ---------------------------------------------------------------------------


class DrinkItem(BaseModel):
    """A single drink entry within an alcohol event.

    Only ``drink_name`` is meaningful for the meal-derived path —
    the LLM gives us a free-text dish name like "glass of red wine"
    and that's all the home card needs to display. The structured
    fields (drink_type, size, abv_percent) exist for future direct-log
    paths and aren't populated by the derivation pipeline.
    """

    drink_name: Optional[str] = None
    drink_type: Optional[DrinkType] = None
    quantity: int = 1
    size: Optional[DrinkSize] = None
    abv_percent: Optional[float] = None


class NextDayEffects(BaseModel):
    """Self-reported effects the morning after drinking."""

    hangover: Optional[bool] = None
    hangover_severity: Optional[int] = Field(default=None, ge=1, le=10)
    sleep_impact: Optional[SleepImpact] = None
    training_impact: Optional[TrainingImpact] = None
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class AlcoholEvent(BaseEvent):
    """Alcohol-specific event stored in the ``AlcoholEvent`` collection."""

    module: ModuleName = ModuleName.ALCOHOL
    drinks: List[DrinkItem] = Field(default_factory=list)
    total_standard_drinks: Optional[float] = None
    duration_hours: Optional[float] = None
    context: Optional[DrinkingContext] = None
    location: Optional[DrinkingLocation] = None
    intoxication_level: Optional[IntoxicationLevel] = None
    next_day_effects: Optional[NextDayEffects] = None
    notes: Optional[str] = None
    # Set when this event was auto-created by the nutrition processor
    # because the parent meal contained an alcoholic dish (effect_tags
    # included "alcohol"). Used by NutritionService.delete to cascade.
    derived_from_event_id: Optional[str] = None

    def to_mongo(self) -> Dict[str, Any]:
        """Extend base serialisation with nested enum conversions."""
        data = super().to_mongo()
        if data.get("drinks"):
            for item in data["drinks"]:
                if item.get("drink_type") and hasattr(item["drink_type"], "value"):
                    item["drink_type"] = item["drink_type"].value
                if item.get("size") and hasattr(item["size"], "value"):
                    item["size"] = item["size"].value
        if self.context is not None:
            data["context"] = self.context.value
        if self.location is not None:
            data["location"] = self.location.value
        if self.intoxication_level is not None:
            data["intoxication_level"] = self.intoxication_level.value
        if data.get("next_day_effects"):
            nde = data["next_day_effects"]
            if nde.get("sleep_impact") and hasattr(nde["sleep_impact"], "value"):
                nde["sleep_impact"] = nde["sleep_impact"].value
            if nde.get("training_impact") and hasattr(nde["training_impact"], "value"):
                nde["training_impact"] = nde["training_impact"].value
        return data


# ---------------------------------------------------------------------------
# Memory sub-models
# ---------------------------------------------------------------------------


class AlcoholBaselines(BaseModel):
    """Computed baseline metrics for a user's alcohol history."""

    drinks_alcohol: Optional[bool] = None
    typical_days: List[str] = Field(default_factory=list)
    last_calculated: Optional[datetime] = None


class TypicalSession(BaseModel):
    """Template for a user's typical drinking session."""

    drink_types: List[str] = Field(default_factory=list)
    typical_amount: Optional[float] = None
    last_consumed: Optional[datetime] = None
    frequency_30d: Optional[int] = None
    status: Optional[AlcoholTemplateStatus] = None


class AlcoholTemplates(BaseModel):
    """Template patterns for a user's alcohol consumption."""

    typical_session: Optional[TypicalSession] = None


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


class AlcoholEventLLMResponse(BaseModel):
    """LLM extraction schema for alcohol events."""

    event_date: datetime
    drinks: List[DrinkItem] = Field(default_factory=list)
    total_standard_drinks: Optional[float] = None
    duration_hours: Optional[float] = None
    context: Optional[DrinkingContext] = None
    location: Optional[DrinkingLocation] = None
    intoxication_level: Optional[IntoxicationLevel] = None
    next_day_effects: Optional[NextDayEffects] = None
    notes: Optional[str] = None


class AlcoholMemory(BaseModuleMemory):
    """Persistent memory document for the alcohol module."""

    module: ModuleName = ModuleName.ALCOHOL
    baselines: AlcoholBaselines = Field(default_factory=AlcoholBaselines)
    templates: AlcoholTemplates = Field(default_factory=AlcoholTemplates)
