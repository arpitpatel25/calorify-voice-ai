"""
Body Composition module schemas — event, memory, and supporting models.

Collection: ``BodyCompositionEvent``   Module: ``body_composition``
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


class MeasurementMethod(str, Enum):
    """Methods used to measure body composition."""

    SCALE = "scale"
    DEXA = "dexa"
    CALIPERS = "calipers"
    MIRROR = "mirror"
    TAPE_MEASURE = "tape_measure"
    VISUAL = "visual"


class BodyFeeling(str, Enum):
    """How the user feels about their body."""

    GREAT = "great"
    GOOD = "good"
    OKAY = "okay"
    NOT_GREAT = "not_great"
    BAD = "bad"


class ClothingFit(str, Enum):
    """How clothing fits relative to usual."""

    TIGHTER = "tighter"
    SAME = "same"
    LOOSER = "looser"


class WeightUnit(str, Enum):
    """Preferred weight unit."""

    KG = "kg"
    LBS = "lbs"


class WeightTrend(str, Enum):
    """Direction of weight change."""

    LOSING = "losing"
    STABLE = "stable"
    GAINING = "gaining"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class BodyMeasurements(BaseModel):
    """Body tape measurements in both metric and imperial."""

    waist_cm: Optional[float] = None
    waist_inches: Optional[float] = None
    chest_cm: Optional[float] = None
    chest_inches: Optional[float] = None
    hips_cm: Optional[float] = None
    hips_inches: Optional[float] = None
    arms_cm: Optional[float] = None
    arms_inches: Optional[float] = None
    thighs_cm: Optional[float] = None
    thighs_inches: Optional[float] = None
    neck_cm: Optional[float] = None
    neck_inches: Optional[float] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class BodyCompositionEvent(BaseEvent):
    """Body-composition-specific event stored in the ``BodyCompositionEvent`` collection."""

    module: ModuleName = ModuleName.BODY_COMPOSITION

    weight_kg: Optional[float] = None
    weight_lbs: Optional[float] = None
    body_fat_percentage: Optional[float] = None
    measurement_method: Optional[MeasurementMethod] = None
    measurements: BodyMeasurements = Field(default_factory=BodyMeasurements)
    how_feeling_about_body: Optional[BodyFeeling] = None
    visual_changes_noticed: Optional[str] = None
    clothing_fit: Optional[ClothingFit] = None
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()

        if self.measurement_method is not None:
            data["measurement_method"] = self.measurement_method.value
        if self.how_feeling_about_body is not None:
            data["how_feeling_about_body"] = self.how_feeling_about_body.value
        if self.clothing_fit is not None:
            data["clothing_fit"] = self.clothing_fit.value

        return data


class BodyCompositionEventLLMResponse(BaseModel):
    """LLM extraction schema for body composition events."""

    event_date: datetime
    weight_kg: Optional[float] = None
    weight_lbs: Optional[float] = None
    body_fat_percentage: Optional[float] = None
    measurement_method: Optional[MeasurementMethod] = None
    measurements: BodyMeasurements = Field(default_factory=BodyMeasurements)
    how_feeling_about_body: Optional[BodyFeeling] = None
    visual_changes_noticed: Optional[str] = None
    clothing_fit: Optional[ClothingFit] = None
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Memory — baselines
# ---------------------------------------------------------------------------


class BodyCompositionBaselines(BaseModel):
    """Computed baseline metrics for a user's body composition history."""

    current_weight: Optional[float] = None
    weight_unit: Optional[WeightUnit] = None
    weight_trend: Optional[WeightTrend] = None
    last_calculated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory document
# ---------------------------------------------------------------------------


class BodyCompositionMemory(BaseModuleMemory):
    """Persistent memory document for the body composition module."""

    module: ModuleName = ModuleName.BODY_COMPOSITION
    baselines: BodyCompositionBaselines = Field(default_factory=BodyCompositionBaselines)
