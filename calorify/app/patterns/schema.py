"""
Pattern schema — Pydantic models for the ``Pattern`` MongoDB collection.

Follows the specification in ``04_PATTERN_SCHEMAS.md`` exactly.

The Pattern collection stores discovered pattern *definitions*. Each pattern
has a type, involved modules, confidence level, actionable guidance, and
type-specific data. Patterns are per-user and discovered by the Pattern
Discovery Job (``11_FLOW_PATTERN_DISCOVERY.md``).

Collection name: ``Pattern``
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self

from calorify.core.enums import (
    Actionability,
    ImpactLevel,
    InterventionType,
    PatternConfidence,
    PatternState,
    PatternType,
    SurfaceChannel,
    SurfaceFrequency,
    SurfaceTiming,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Type-specific sub-models
# ---------------------------------------------------------------------------


class SimpleDirectData(BaseModel):
    """A→B causation between two modules."""

    trigger_module: str
    trigger_condition: str
    outcome_module: str
    expected_outcome: str
    typical_delay: str  # "same_night" | "next_day" | "2_days"
    strength: str  # "strong" | "moderate" | "weak"


class SequenceStep(BaseModel):
    """One step in a multi-day sequence."""

    day: int
    module: str
    expected_event: str
    is_trigger: bool = False


class MultiDaySequenceData(BaseModel):
    """A→B→C→D cascade across multiple days."""

    sequence_steps: list[SequenceStep] = Field(default_factory=list)
    total_days: int = 0
    critical_break_points: list[int] = Field(default_factory=list)
    cascade_probability: float = 0.0


class CycleDayRange(BaseModel):
    """Start/end cycle days for cyclical patterns."""

    start: int = 0
    end: int = 0


class CyclicalData(BaseModel):
    """Recurring patterns tied to cycles (menstrual, weekly, seasonal)."""

    cycle_type: str  # "menstrual" | "weekly" | "seasonal" | "monthly"
    phase_or_period: str
    expected_pattern: str
    cycle_day_range: CycleDayRange = Field(default_factory=CycleDayRange)
    recurrence_rate: float = 0.0


class LongTermTrendData(BaseModel):
    """Gradual shifts over weeks."""

    metric: str
    module: str
    direction: str  # "increasing" | "decreasing" | "fluctuating"
    rate_of_change: str  # "gradual" | "moderate" | "rapid"
    time_window_days: int = 0
    start_value: float = 0.0
    current_value: float = 0.0
    target_value: Optional[float] = None


# ---------------------------------------------------------------------------
# Supporting sub-models
# ---------------------------------------------------------------------------


class PatternStatistics(BaseModel):
    """Tracking stats for a discovered pattern."""

    times_detected: int = 1
    times_confirmed: int = 0
    times_broken: int = 0
    first_detected: datetime = Field(default_factory=_utcnow)
    last_detected: datetime = Field(default_factory=_utcnow)
    average_duration_days: Optional[int] = None
    confirmation_rate: float = 0.0


class WhenToSurface(BaseModel):
    """Rules for when and how to present this pattern to the user."""

    timing: SurfaceTiming = SurfaceTiming.TRIGGER_DETECTED
    channel: SurfaceChannel = SurfaceChannel.VOICE_CALL
    frequency: SurfaceFrequency = SurfaceFrequency.EVERY_OCCURRENCE
    minimum_confidence: PatternConfidence = PatternConfidence.EMERGING


class UserReaction(BaseModel):
    """A single user reaction to a surfaced pattern."""

    reaction: str  # "acknowledged" | "dismissed" | "acted_on" | "asked_followup"
    date: datetime = Field(default_factory=_utcnow)


class UserInteraction(BaseModel):
    """Tracks how the user has interacted with this pattern."""

    times_surfaced: int = 0
    user_reactions: list[UserReaction] = Field(default_factory=list)
    user_found_helpful: Optional[bool] = None
    last_surfaced: Optional[datetime] = None


class Invalidation(BaseModel):
    """Tracks whether and why a pattern was invalidated."""

    invalidated: bool = False
    invalidation_reason: Optional[str] = None  # "insufficient_data" | "user_feedback" | "contradicted_by_evidence"
    invalidated_at: Optional[datetime] = None


class RelatedPattern(BaseModel):
    """Reference to a related pattern."""

    pattern_id: str
    relationship: str  # "contributes_to" | "conflicts_with" | "similar_to" | "precedes"


class SupportingEvidence(BaseModel):
    """One piece of evidence supporting a discovered pattern."""

    date: datetime
    description: str
    event_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main Pattern document
# ---------------------------------------------------------------------------


class Pattern(BaseModel):
    """A discovered behavioral pattern stored in the ``Pattern`` collection.

    This model follows ``04_PATTERN_SCHEMAS.md`` exactly.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    # Core identification
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # Pattern identity
    pattern_id: str  # Human-readable: "late_meal_poor_sleep_001"
    pattern_type: PatternType
    pattern_name: str
    pattern_description: str

    # Modules involved
    modules_involved: list[str] = Field(default_factory=list)

    # Confidence & state
    confidence: PatternConfidence = PatternConfidence.OBSERVING
    state: PatternState = PatternState.ACTIVE

    # Statistics
    statistics: PatternStatistics = Field(default_factory=PatternStatistics)

    # Type-specific data (only one populated, matching pattern_type)
    simple_direct_data: Optional[SimpleDirectData] = None
    multi_day_sequence_data: Optional[MultiDaySequenceData] = None
    cyclical_data: Optional[CyclicalData] = None
    long_term_trend_data: Optional[LongTermTrendData] = None

    # Actionable guidance (generated by LLM during discovery)
    warning_text: Optional[str] = None
    suggestion_text: Optional[str] = None
    encouragement_text: Optional[str] = None
    insight_text: Optional[str] = None

    # Surfacing rules
    when_to_surface: WhenToSurface = Field(default_factory=WhenToSurface)
    intervention_type: InterventionType = InterventionType.INSIGHT
    impact_level: ImpactLevel = ImpactLevel.MEDIUM
    actionability: Actionability = Actionability.AWARENESS_ONLY

    # User interaction tracking
    user_interaction: UserInteraction = Field(default_factory=UserInteraction)

    # Relevance scoring
    relevance_score: float = 50.0  # 0-100
    priority_rank: Optional[int] = None

    # Invalidation tracking
    invalidation: Invalidation = Field(default_factory=Invalidation)

    # Related patterns
    related_patterns: list[RelatedPattern] = Field(default_factory=list)

    # Supporting evidence (from discovery)
    supporting_evidence: list[SupportingEvidence] = Field(default_factory=list)

    # Metadata
    discovered_at: datetime = Field(default_factory=_utcnow)
    last_validated: datetime = Field(default_factory=_utcnow)
    discovery_job_id: str = ""
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    # ------------------------------------------------------------------
    # MongoDB serialisation (follows BaseEvent pattern)
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict."""
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        # Enums → raw strings for storage
        data["pattern_type"] = self.pattern_type.value
        data["confidence"] = self.confidence.value
        data["state"] = self.state.value
        data["intervention_type"] = self.intervention_type.value
        data["impact_level"] = self.impact_level.value
        data["actionability"] = self.actionability.value

        # Nested enum serialisation
        wts = data.get("when_to_surface", {})
        if wts:
            wts["timing"] = self.when_to_surface.timing.value
            wts["channel"] = self.when_to_surface.channel.value
            wts["frequency"] = self.when_to_surface.frequency.value
            wts["minimum_confidence"] = self.when_to_surface.minimum_confidence.value

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct from a raw MongoDB document."""
        if doc is None:
            raise ValueError("Cannot construct Pattern from None document")

        data = dict(doc)

        # ObjectId → str
        if "_id" in data:
            data["_id"] = str(data["_id"])
        if "user_id" in data and isinstance(data["user_id"], ObjectId):
            data["user_id"] = str(data["user_id"])

        return cls.model_validate(data)
