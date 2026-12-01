"""
Competition module schemas — event, memory, and supporting models.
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


class CompetitionType(str, Enum):
    """Type of competition."""

    TEAM_SPORT = "team_sport"
    INDIVIDUAL_RACE = "individual_race"
    STRENGTH_COMPETITION = "strength_competition"
    OTHER = "other"


class EventLevel(str, Enum):
    """Competitive level of the event."""

    RECREATIONAL = "recreational"
    AMATEUR = "amateur"
    SEMI_PRO = "semi_pro"
    PROFESSIONAL = "professional"
    ELITE = "elite"


class MatchResult(str, Enum):
    """Outcome of a team sport match."""

    WIN = "win"
    LOSS = "loss"
    DRAW = "draw"


class PerformanceQuality(str, Enum):
    """Self-assessed performance quality."""

    GREAT = "great"
    GOOD = "good"
    OKAY = "okay"
    POOR = "poor"
    TERRIBLE = "terrible"


class PreparationRating(str, Enum):
    """How well-prepared the athlete felt."""

    WELL_PREPARED = "well_prepared"
    ADEQUATELY_PREPARED = "adequately_prepared"
    UNDERPREPARED = "underprepared"


class CompetitionFrequency(str, Enum):
    """How often the user competes."""

    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    YEARLY = "yearly"


# ---------------------------------------------------------------------------
# Event sub-models
# ---------------------------------------------------------------------------


class PersonalStats(BaseModel):
    """Personal statistics from a team sport match."""

    points: Optional[int] = None
    assists: Optional[int] = None
    rebounds: Optional[int] = None
    goals: Optional[int] = None
    saves: Optional[int] = None
    minutes_played: Optional[int] = None


class TeamSportResult(BaseModel):
    """Result details for a team sport competition."""

    result: Optional[MatchResult] = None
    score_for: Optional[int] = None
    score_against: Optional[int] = None
    personal_stats: Optional[PersonalStats] = None
    notes: Optional[str] = None


class Split(BaseModel):
    """A single split / lap entry for a race."""

    distance: Optional[str] = None
    time: Optional[str] = None


class IndividualRaceResult(BaseModel):
    """Result details for an individual race."""

    finish_time: Optional[str] = None
    distance_km: Optional[float] = None
    distance_miles: Optional[float] = None
    placement: Optional[int] = None
    total_participants: Optional[int] = None
    age_group_placement: Optional[int] = None
    personal_best: Optional[bool] = None
    splits: List[Split] = Field(default_factory=list)
    notes: Optional[str] = None


class LiftAttempt(BaseModel):
    """A single lift attempt in a strength competition event."""

    weight_kg: Optional[float] = None
    successful: Optional[bool] = None


class StrengthEvent(BaseModel):
    """A single lift event within a strength competition."""

    lift_name: Optional[str] = None
    attempts: List[LiftAttempt] = Field(default_factory=list)
    best_successful: Optional[float] = None


class StrengthCompetitionResult(BaseModel):
    """Result details for a strength competition."""

    weight_class: Optional[str] = None
    events: List[StrengthEvent] = Field(default_factory=list)
    total_kg: Optional[float] = None
    placement: Optional[int] = None
    notes: Optional[str] = None


class CompetitionFeel(BaseModel):
    """Subjective feel metrics during competition."""

    energy: Optional[int] = Field(default=None, ge=1, le=10)
    focus: Optional[int] = Field(default=None, ge=1, le=10)
    confidence: Optional[int] = Field(default=None, ge=1, le=10)
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Event
# ---------------------------------------------------------------------------


class CompetitionEvent(BaseEvent):
    """Competition-specific event stored in the ``CompetitionEvent`` collection."""

    module: ModuleName = ModuleName.COMPETITION
    competition_type: CompetitionType = CompetitionType.OTHER
    sport: Optional[str] = None
    event_name: Optional[str] = None
    event_level: Optional[EventLevel] = None
    team_sport_result: Optional[TeamSportResult] = None
    individual_race_result: Optional[IndividualRaceResult] = None
    strength_competition_result: Optional[StrengthCompetitionResult] = None
    performance_quality: Optional[PerformanceQuality] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    feel: Optional[CompetitionFeel] = None
    preparation_rating: Optional[PreparationRating] = None

    def to_mongo(self) -> Dict[str, Any]:
        """Extend base serialisation with enum conversions."""
        data = super().to_mongo()
        data["competition_type"] = self.competition_type.value
        if self.event_level is not None:
            data["event_level"] = self.event_level.value
        if self.performance_quality is not None:
            data["performance_quality"] = self.performance_quality.value
        if self.preparation_rating is not None:
            data["preparation_rating"] = self.preparation_rating.value
        if data.get("team_sport_result") and data["team_sport_result"].get("result"):
            val = data["team_sport_result"]["result"]
            if hasattr(val, "value"):
                data["team_sport_result"]["result"] = val.value
        return data


class CompetitionEventLLMResponse(BaseModel):
    """LLM extraction schema for competition events."""

    event_date: datetime
    competition_type: CompetitionType = CompetitionType.OTHER
    sport: Optional[str] = None
    event_name: Optional[str] = None
    event_level: Optional[EventLevel] = None
    team_sport_result: Optional[TeamSportResult] = None
    individual_race_result: Optional[IndividualRaceResult] = None
    strength_competition_result: Optional[StrengthCompetitionResult] = None
    performance_quality: Optional[PerformanceQuality] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    feel: Optional[CompetitionFeel] = None
    preparation_rating: Optional[PreparationRating] = None


# ---------------------------------------------------------------------------
# Memory sub-models
# ---------------------------------------------------------------------------


class CompetitionBaselines(BaseModel):
    """Computed baseline metrics for a user's competition history."""

    sport: Optional[str] = None
    competition_frequency: Optional[CompetitionFrequency] = None
    last_calculated: Optional[datetime] = None


class PreCompRoutine(BaseModel):
    """Template for pre-competition preparation routine."""

    night_before: List[str] = Field(default_factory=list)
    morning_of: List[str] = Field(default_factory=list)
    typical_meal: Optional[str] = None
    last_used: Optional[datetime] = None


class WarmUpRoutine(BaseModel):
    """Template for competition warm-up routine."""

    activities: List[str] = Field(default_factory=list)
    duration_minutes: Optional[int] = None
    last_used: Optional[datetime] = None


class CompetitionTemplates(BaseModel):
    """Template patterns for a user's competition preparation."""

    pre_comp_routine: Optional[PreCompRoutine] = None
    warm_up_routine: Optional[WarmUpRoutine] = None


# ---------------------------------------------------------------------------
# Memory
# ---------------------------------------------------------------------------


class CompetitionMemory(BaseModuleMemory):
    """Persistent memory document for the competition module."""

    module: ModuleName = ModuleName.COMPETITION
    baselines: CompetitionBaselines = Field(default_factory=CompetitionBaselines)
    templates: CompetitionTemplates = Field(default_factory=CompetitionTemplates)
