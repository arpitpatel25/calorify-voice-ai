"""
Injury module schemas — event and supporting models.

Collection: ``InjuryEvent``   Module: ``injury``

This module does not maintain baselines or persistent memory.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, List, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class BodyPart(str, Enum):
    """Body parts that can be injured."""

    SHOULDER = "shoulder"
    KNEE = "knee"
    LOWER_BACK = "lower_back"
    ANKLE = "ankle"
    WRIST = "wrist"
    ELBOW = "elbow"
    HIP = "hip"
    NECK = "neck"
    HAMSTRING = "hamstring"
    QUAD = "quad"
    CALF = "calf"
    FOOT = "foot"
    OTHER = "other"


class BodySide(str, Enum):
    """Which side of the body is affected."""

    LEFT = "left"
    RIGHT = "right"
    BOTH = "both"
    CENTER = "center"


class InjuryType(str, Enum):
    """Recognised injury types."""

    STRAIN = "strain"
    SPRAIN = "sprain"
    TENDINITIS = "tendinitis"
    FRACTURE = "fracture"
    DISLOCATION = "dislocation"
    BRUISE = "bruise"
    OVERUSE = "overuse"
    OTHER = "other"


class InjuryStatus(str, Enum):
    """Recognised injury progression statuses."""

    NEW = "new"
    ACTIVE = "active"
    RECOVERING = "recovering"
    RESOLVED = "resolved"
    CHRONIC = "chronic"


class TreatmentType(str, Enum):
    """Recognised treatment approaches."""

    REST = "rest"
    ICE = "ice"
    PHYSICAL_THERAPY = "physical_therapy"
    MEDICATION = "medication"
    SURGERY = "surgery"
    BRACE = "brace"


class TrainingImpact(str, Enum):
    """How the injury affects training."""

    NO_IMPACT = "no_impact"
    MODIFIED = "modified"
    LIMITED = "limited"
    UNABLE_TO_TRAIN = "unable_to_train"


class DailyLifeImpact(str, Enum):
    """How the injury affects daily life."""

    NO_IMPACT = "no_impact"
    MINOR = "minor"
    MODERATE = "moderate"
    SIGNIFICANT = "significant"


class OnsetType(str, Enum):
    """How the injury occurred — sudden or gradual."""

    ACUTE = "acute"          # Sudden, during a specific moment (snap, pop, fall)
    GRADUAL = "gradual"      # Built up over days/weeks, no single incident
    OVERUSE = "overuse"      # Repetitive strain from repeated activity


class OnsetContext(str, Enum):
    """Where/when the injury occurred."""

    DURING_TRAINING = "during_training"
    POST_TRAINING = "post_training"
    DURING_COMPETITION = "during_competition"
    DAILY_ACTIVITY = "daily_activity"
    DURING_SLEEP = "during_sleep"
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class InjuryStatusChange(BaseModel):
    """A single status transition in the injury's lifecycle.

    Pushed to ``status_history`` each time the injury status is updated,
    preserving the full timeline and pain trend.
    """

    status: InjuryStatus
    pain_level: Optional[int] = Field(default=None, ge=1, le=10)
    changed_at: datetime
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class InjuryEvent(BaseEvent):
    """Injury-specific event stored in the ``InjuryEvent`` collection."""

    module: ModuleName = ModuleName.INJURY

    body_part: BodyPart
    side: Optional[BodySide] = None
    injury_type: Optional[InjuryType] = None
    status: InjuryStatus
    pain_level: int = Field(ge=1, le=10)
    how_it_happened: Optional[str] = None
    onset_type: Optional[OnsetType] = None
    onset_context: Optional[OnsetContext] = None
    triggering_exercise: Optional[str] = None
    related_event_id: Optional[str] = None
    diagnosed: Optional[bool] = None
    diagnosis: Optional[str] = None
    treatment: List[TreatmentType] = Field(default_factory=list)
    training_impact: Optional[TrainingImpact] = None
    affected_exercises: List[str] = Field(default_factory=list)
    daily_life_impact: Optional[DailyLifeImpact] = None
    status_history: List[InjuryStatusChange] = Field(default_factory=list)
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()

        data["body_part"] = self.body_part.value
        data["status"] = self.status.value

        if self.side is not None:
            data["side"] = self.side.value
        if self.injury_type is not None:
            data["injury_type"] = self.injury_type.value
        if self.onset_type is not None:
            data["onset_type"] = self.onset_type.value
        if self.onset_context is not None:
            data["onset_context"] = self.onset_context.value
        if self.training_impact is not None:
            data["training_impact"] = self.training_impact.value
        if self.daily_life_impact is not None:
            data["daily_life_impact"] = self.daily_life_impact.value

        # Serialize treatment list enums
        if data.get("treatment"):
            data["treatment"] = [t.value if hasattr(t, "value") else t for t in self.treatment]

        # Serialize status history
        if data.get("status_history"):
            for entry in data["status_history"]:
                if "status" in entry and hasattr(entry["status"], "value"):
                    entry["status"] = entry["status"].value

        return data


class InjuryEventLLMResponse(BaseModel):
    """LLM extraction schema for injury events."""

    event_date: datetime
    body_part: BodyPart
    side: Optional[BodySide] = None
    injury_type: Optional[InjuryType] = None
    status: InjuryStatus
    pain_level: int = Field(ge=1, le=10)
    how_it_happened: Optional[str] = None
    onset_type: Optional[OnsetType] = None
    onset_context: Optional[OnsetContext] = None
    triggering_exercise: Optional[str] = None
    related_event_id: Optional[str] = None
    diagnosed: Optional[bool] = None
    diagnosis: Optional[str] = None
    treatment: List[TreatmentType] = Field(default_factory=list)
    training_impact: Optional[TrainingImpact] = None
    affected_exercises: List[str] = Field(default_factory=list)
    daily_life_impact: Optional[DailyLifeImpact] = None
    status_history: List[InjuryStatusChange] = Field(default_factory=list)
    notes: Optional[str] = None
