"""
Supplements module schemas — event, memory, and supporting models.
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


class SupplementTiming(str, Enum):
    """When the supplement was taken."""

    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    WITH_MEAL = "with_meal"
    PRE_WORKOUT = "pre_workout"
    POST_WORKOUT = "post_workout"


class SupplementStatus(str, Enum):
    """Frequency-based status of a supplement in the user's routine."""

    ACTIVE = "active"
    OCCASIONAL = "occasional"
    LAPSED = "lapsed"


# ---------------------------------------------------------------------------
# Event sub-models
# ---------------------------------------------------------------------------


class SupplementItem(BaseModel):
    """A single supplement entry within a supplement event."""

    supplement_name: str
    dosage: Optional[str] = None
    brand: Optional[str] = None
    timing: Optional[SupplementTiming] = None
    taken: bool = True
    protein_g: Optional[float] = None  # protein content (e.g., whey shake = 25g)


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class SupplementEvent(BaseEvent):
    """Supplement-specific event stored in the ``SupplementEvent`` collection."""

    module: ModuleName = ModuleName.SUPPLEMENTS
    supplements_taken: List[SupplementItem] = Field(default_factory=list)
    adherence_notes: Optional[str] = None
    notes: Optional[str] = None
    # Set when this event was auto-created by the nutrition processor
    # because the parent meal contained a protein-supplement dish
    # (effect_tags included "protein_supplement"). Used by
    # NutritionService.delete to cascade.
    derived_from_event_id: Optional[str] = None

    def to_mongo(self) -> Dict[str, Any]:
        """Extend base serialisation with nested enum conversions."""
        data = super().to_mongo()
        if data.get("supplements_taken"):
            for item in data["supplements_taken"]:
                if item.get("timing") and hasattr(item["timing"], "value"):
                    item["timing"] = item["timing"].value
        return data


# ---------------------------------------------------------------------------
# Memory sub-models
# ---------------------------------------------------------------------------


class UsualSupplement(BaseModel):
    """A supplement the user regularly takes."""

    supplement_name: str
    typical_dosage: Optional[str] = None
    typical_timing: Optional[SupplementTiming] = None
    last_taken: Optional[datetime] = None
    frequency_14d: Optional[int] = None
    status: Optional[SupplementStatus] = None


class SupplementsTemplates(BaseModel):
    """Template patterns for a user's supplement routine."""

    usual_supplements: List[UsualSupplement] = Field(default_factory=list)
    morning_stack: List[str] = Field(default_factory=list)
    pre_workout_stack: List[str] = Field(default_factory=list)
    night_stack: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


class SupplementEventLLMResponse(BaseModel):
    """LLM extraction schema for supplement events."""

    event_date: datetime
    supplements_taken: List[SupplementItem] = Field(default_factory=list)
    adherence_notes: Optional[str] = None
    notes: Optional[str] = None


class SupplementsMemory(BaseModuleMemory):
    """Persistent memory document for the supplements module."""

    module: ModuleName = ModuleName.SUPPLEMENTS
    templates: SupplementsTemplates = Field(default_factory=SupplementsTemplates)
