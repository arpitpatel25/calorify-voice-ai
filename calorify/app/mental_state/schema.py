"""
Mental State module schemas — event, memory, and supporting models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName


class MoodDescription(str, Enum):
    """Recognised mood descriptions."""

    HAPPY = "happy"
    CALM = "calm"
    ANXIOUS = "anxious"
    STRESSED = "stressed"
    SAD = "sad"
    FRUSTRATED = "frustrated"
    MOTIVATED = "motivated"
    NEUTRAL = "neutral"
    OVERWHELMED = "overwhelmed"
    CONTENT = "content"


class MentalStateContributingFactor(str, Enum):
    """Known contributing factors for mental state."""

    WORK_STRESS = "work_stress"
    RELATIONSHIP = "relationship"
    FINANCIAL = "financial"
    HEALTH = "health"
    TRAINING = "training"
    SLEEP = "sleep"
    SOCIAL = "social"


class CopingAction(str, Enum):
    """Recognised coping actions."""

    MEDITATION = "meditation"
    EXERCISE = "exercise"
    JOURNALING = "journaling"
    TALKING_TO_FRIEND = "talking_to_friend"
    BREATHING_EXERCISES = "breathing_exercises"


class MentalStateEvent(BaseEvent):
    """Mental-state-specific event stored in the ``MentalStateEvent`` collection."""

    module: ModuleName = ModuleName.MENTAL_STATE
    mood: Optional[int] = Field(default=None, ge=1, le=10)
    mood_description: Optional[MoodDescription] = None
    stress_level: Optional[int] = Field(default=None, ge=1, le=10)
    anxiety_level: Optional[int] = Field(default=None, ge=1, le=10)
    focus_level: Optional[int] = Field(default=None, ge=1, le=10)
    motivation_level: Optional[int] = Field(default=None, ge=1, le=10)
    confidence_level: Optional[int] = Field(default=None, ge=1, le=10)
    contributing_factors: list[MentalStateContributingFactor] = Field(default_factory=list)
    coping_actions: list[CopingAction] = Field(default_factory=list)
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        if self.mood_description is not None:
            data["mood_description"] = self.mood_description.value
        data["contributing_factors"] = [f.value for f in self.contributing_factors]
        data["coping_actions"] = [a.value for a in self.coping_actions]
        return data


class TypicalStressLevel(str, Enum):
    """Recognised baseline stress level categories."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class MentalStateBaselines(BaseModel):
    """Computed baseline metrics for a user's mental state history."""

    typical_mood: Optional[str] = None
    typical_stress_level: Optional[TypicalStressLevel] = None
    last_calculated: Optional[datetime] = None


class MentalStateEventLLMResponse(BaseModel):
    """LLM extraction schema for mental state events."""

    event_date: datetime
    mood: Optional[int] = None
    mood_description: Optional[MoodDescription] = None
    stress_level: Optional[int] = None
    anxiety_level: Optional[int] = None
    focus_level: Optional[int] = None
    motivation_level: Optional[int] = None
    confidence_level: Optional[int] = None
    contributing_factors: list[MentalStateContributingFactor] = Field(default_factory=list)
    coping_actions: list[CopingAction] = Field(default_factory=list)
    notes: Optional[str] = None


class MentalStateMemory(BaseModuleMemory):
    """Persistent memory document for the mental state module."""

    module: ModuleName = ModuleName.MENTAL_STATE
    baselines: MentalStateBaselines = Field(default_factory=MentalStateBaselines)
