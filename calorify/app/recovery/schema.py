"""
Recovery module schemas — two event types, memory, and supporting models.

Collections: ``RecoveryCheckin`` and ``RecoveryAction``   Module: ``recovery``

The recovery module is unique in having two distinct event types:
- RecoveryCheckinEvent: how the user feels (soreness, fatigue, readiness)
- RecoveryActionEvent: what recovery actions the user took
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class SorenessBodyPart(str, Enum):
    """Body parts for soreness tracking."""

    LEGS = "legs"
    BACK = "back"
    CHEST = "chest"
    SHOULDERS = "shoulders"
    ARMS = "arms"
    CORE = "core"
    GLUTES = "glutes"
    CALVES = "calves"
    NECK = "neck"
    FULL_BODY = "full_body"


class SorenessType(str, Enum):
    """Types of soreness experienced."""

    DOMS = "doms"
    TIGHTNESS = "tightness"
    STIFFNESS = "stiffness"
    SHARP_PAIN = "sharp_pain"
    GENERAL = "general"


class RecoveryActionType(str, Enum):
    """Types of recovery actions."""

    STRETCHING = "stretching"
    FOAM_ROLLING = "foam_rolling"
    MASSAGE = "massage"
    ICE_BATH = "ice_bath"
    COLD_SHOWER = "cold_shower"
    HOT_BATH = "hot_bath"
    SAUNA = "sauna"
    COMPRESSION = "compression"
    ELEVATION = "elevation"
    ACTIVE_RECOVERY = "active_recovery"
    REST_DAY = "rest_day"
    OTHER = "other"


class TemplateStatus(str, Enum):
    """Lifecycle status of a recovery template."""

    ESTABLISHED = "established"
    EMERGING = "emerging"
    FADING = "fading"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class SorenessArea(BaseModel):
    """A single body area with soreness details."""

    body_part: SorenessBodyPart
    severity: int = Field(ge=1, le=10)
    type: Optional[SorenessType] = None
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


class RecoveryCheckinEvent(BaseEvent):
    """Recovery check-in event stored in the ``RecoveryCheckin`` collection.

    Captures how the user feels: soreness, fatigue, and readiness to train.
    """

    module: ModuleName = ModuleName.RECOVERY

    overall_soreness: Optional[int] = Field(default=None, ge=1, le=10)
    overall_fatigue: Optional[int] = Field(default=None, ge=1, le=10)
    readiness_to_train: Optional[int] = Field(default=None, ge=1, le=10)
    soreness_areas: List[SorenessArea] = Field(default_factory=list)
    hours_since_last_training: Optional[float] = None
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()

        # Serialize soreness area enums
        if data.get("soreness_areas"):
            for area in data["soreness_areas"]:
                if "body_part" in area and hasattr(area["body_part"], "value"):
                    area["body_part"] = area["body_part"].value
                if "type" in area and area["type"] is not None and hasattr(area["type"], "value"):
                    area["type"] = area["type"].value

        return data


class RecoveryActionEvent(BaseEvent):
    """Recovery action event stored in the ``RecoveryAction`` collection.

    Captures what recovery actions the user performed.
    """

    module: ModuleName = ModuleName.RECOVERY

    action_type: RecoveryActionType
    duration_minutes: Optional[int] = None
    body_areas: List[str] = Field(default_factory=list)
    perceived_benefit: Optional[int] = Field(default=None, ge=1, le=10)
    pain_before: Optional[int] = Field(default=None, ge=1, le=10)
    pain_after: Optional[int] = Field(default=None, ge=1, le=10)
    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        data["action_type"] = self.action_type.value
        return data


# ---------------------------------------------------------------------------
# Memory — baselines
# ---------------------------------------------------------------------------


class IntensityRecoveryProfile(BaseModel):
    """Recovery profile for a given training intensity band.

    Computed by the nightly job from TrainingEvent RPE + subsequent
    RecoveryCheckin data over the last 14-30 days.
    """

    typical_hours_to_ready: Optional[float] = None  # Hours until readiness > 7
    typical_peak_soreness: Optional[float] = None    # Peak soreness score (1-10)
    typical_doms_peak_day: Optional[int] = None      # Day when soreness peaks (1, 2, or 3)
    sample_count: Optional[int] = None               # Sessions this profile is based on


class RecoveryBaselines(BaseModel):
    """Computed baseline metrics for a user's recovery history.

    ``recovery_by_intensity`` groups training sessions by RPE into
    high (8-10), moderate (5-7), and low (1-4), then measures recovery
    checkins that follow each session to build per-intensity profiles.
    """

    typical_soreness_duration: Optional[float] = None
    recovery_by_intensity: dict[str, IntensityRecoveryProfile] = Field(
        default_factory=dict
    )  # Keys: "high", "moderate", "low"
    frequent_soreness_areas: List[str] = Field(
        default_factory=list
    )  # Top 2-3 body parts that appear most in checkins
    last_calculated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Memory — templates
# ---------------------------------------------------------------------------


class RecoveryActionTemplate(BaseModel):
    """A single recovery action within a routine template.

    Richer than a plain string — captures what the user typically does
    for this action type so the question engine and pattern engine
    have context.
    """

    action_type: str                                     # e.g. "foam_rolling"
    typical_duration_minutes: Optional[int] = None       # How long they usually do it
    typical_body_areas: List[str] = Field(default_factory=list)  # Areas they usually target
    perceived_benefit_avg: Optional[float] = None        # Average reported benefit (1-10)


class RecoveryRoutineTemplate(BaseModel):
    """A recurring recovery routine template."""

    actions: List[RecoveryActionTemplate] = Field(default_factory=list)
    last_done: Optional[datetime] = None
    frequency_14d: Optional[int] = None
    status: Optional[TemplateStatus] = None


class RecoveryTemplates(BaseModel):
    """Recurring templates for a user's recovery patterns."""

    post_workout_recovery: RecoveryRoutineTemplate = Field(default_factory=RecoveryRoutineTemplate)
    rest_day_routine: RecoveryRoutineTemplate = Field(default_factory=RecoveryRoutineTemplate)


# ---------------------------------------------------------------------------
# Memory document
# ---------------------------------------------------------------------------


class RecoveryCheckinEventLLMResponse(BaseModel):
    """LLM extraction schema for recovery check-in events."""

    event_date: datetime
    overall_soreness: Optional[int] = Field(default=None, ge=1, le=10)
    overall_fatigue: Optional[int] = Field(default=None, ge=1, le=10)
    readiness_to_train: Optional[int] = Field(default=None, ge=1, le=10)
    soreness_areas: List[SorenessArea] = Field(default_factory=list)
    hours_since_last_training: Optional[float] = None
    notes: Optional[str] = None


class RecoveryActionEventLLMResponse(BaseModel):
    """LLM extraction schema for recovery action events."""

    event_date: datetime
    action_type: RecoveryActionType
    duration_minutes: Optional[int] = None
    body_areas: List[str] = Field(default_factory=list)
    perceived_benefit: Optional[int] = Field(default=None, ge=1, le=10)
    pain_before: Optional[int] = Field(default=None, ge=1, le=10)
    pain_after: Optional[int] = Field(default=None, ge=1, le=10)
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Combined LLM extraction schema — used by the voice extraction pipeline
# ---------------------------------------------------------------------------
#
# The extraction pipeline calls ``module.llm_response_schema`` and hands
# the schema to the LLM. Recovery is unique: one conversation can contain
# BOTH a check-in ("my legs are sore, 7 out of 10") AND an action ("I foam
# rolled for 20 minutes"). Using only the check-in schema silently drops
# actions. This combined schema lets the LLM return either or both types
# in the same extraction call. The ``event_type`` discriminator tells the
# storage layer which repo/entity class to route to.
#
# The per-type schemas above are kept for backwards compatibility and for
# code paths that need type-specific models (e.g. tests, manual API).


class RecoveryCombinedEventLLMResponse(BaseModel):
    """Combined LLM extraction schema for voice — covers both check-ins
    and actions in one model.

    The LLM sets ``event_type`` to ``"checkin"`` or ``"action"`` and fills
    the relevant fields. The storage layer reads ``event_type`` to route
    to ``RecoveryCheckinEvent`` or ``RecoveryActionEvent``.
    """

    event_type: Literal["checkin", "action"] = Field(
        ...,
        description=(
            "Which type of recovery event this is. "
            "'checkin' = how the user FEELS (soreness, fatigue, readiness). "
            "'action' = what the user DID for recovery (stretching, foam rolling, "
            "ice bath, massage, etc.). A single conversation can produce one of "
            "each — return them as separate objects in the events array."
        ),
    )
    event_date: datetime

    # ----- Check-in fields (fill ONLY when event_type = "checkin") -----
    overall_soreness: Optional[int] = Field(
        default=None, ge=1, le=10,
        description="Overall soreness 1-10. Fill only for checkin.",
    )
    overall_fatigue: Optional[int] = Field(
        default=None, ge=1, le=10,
        description="Overall fatigue 1-10. Fill only for checkin.",
    )
    readiness_to_train: Optional[int] = Field(
        default=None, ge=1, le=10,
        description="Readiness to train 1-10. Fill only for checkin.",
    )
    soreness_areas: List[SorenessArea] = Field(
        default_factory=list,
        description=(
            "Specific sore body parts with severity and type. "
            "Fill only for checkin."
        ),
    )
    hours_since_last_training: Optional[float] = Field(
        default=None,
        description="Hours since last training session. Fill only for checkin.",
    )

    # ----- Action fields (fill ONLY when event_type = "action") -----
    action_type: Optional[RecoveryActionType] = Field(
        default=None,
        description=(
            "Type of recovery action taken. REQUIRED for action events. "
            "Options: stretching, foam_rolling, massage, ice_bath, "
            "cold_shower, hot_bath, sauna, compression, elevation, "
            "active_recovery, rest_day, other."
        ),
    )
    duration_minutes: Optional[int] = Field(
        default=None,
        description="Duration of the recovery action in minutes. Fill only for action.",
    )
    body_areas: List[str] = Field(
        default_factory=list,
        description="Body areas targeted by the action. Fill only for action.",
    )
    perceived_benefit: Optional[int] = Field(
        default=None, ge=1, le=10,
        description="How beneficial the user found the action 1-10. Fill only for action.",
    )
    pain_before: Optional[int] = Field(
        default=None, ge=1, le=10,
        description="Pain level before the action 1-10. Fill only for action.",
    )
    pain_after: Optional[int] = Field(
        default=None, ge=1, le=10,
        description="Pain level after the action 1-10. Fill only for action.",
    )

    notes: Optional[str] = None


class RecoveryMemory(BaseModuleMemory):
    """Persistent memory document for the recovery module."""

    module: ModuleName = ModuleName.RECOVERY
    baselines: RecoveryBaselines = Field(default_factory=RecoveryBaselines)
    templates: RecoveryTemplates = Field(default_factory=RecoveryTemplates)
