"""
Recovery Engine schemas — two new collections for the recovery system.

RecoveryEngineBaseline: Per-user persistent document storing the personal
recovery fingerprint and nightly pre-computed context.

RecoveryAssessment: Per-user per-day document storing the daily recovery
assessment produced by the morning trigger after sleep is logged.

These are OUTPUT schemas — the engine consumes data from all 16 module
event collections and produces these documents.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class DepositRate(str, Enum):
    VERY_SLOW = "very_slow"
    SLOW = "slow"
    MODERATE = "moderate"
    FAST = "fast"
    VERY_FAST = "very_fast"


class DebtTolerance(str, Enum):
    VERY_LOW = "very_low"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


class RecoveryCurveShape(str, Enum):
    FAST_BOUNCE = "fast_bounce"
    STEADY = "steady"
    SLOW_START = "slow_start"


class Sensitivity(str, Enum):
    """Used for sleep_sensitivity and stress_sensitivity."""
    VERY_SENSITIVE = "very_sensitive"
    SENSITIVE = "sensitive"
    MODERATE = "moderate"
    RESILIENT = "resilient"


class SystemicBleedRate(str, Enum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    VERY_LOW = "very_low"


class BankStrength(str, Enum):
    WEAK = "weak"
    DEVELOPING = "developing"
    STRONG = "strong"
    VERY_STRONG = "very_strong"


class TrainingAgeLevel(str, Enum):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    ELITE = "elite"


class FingerprintConfidence(str, Enum):
    COLD_START = "cold_start"
    EARLY = "early"
    ESTABLISHED = "established"


class SubAccountName(str, Enum):
    LOWER_BODY = "lower_body"
    UPPER_BODY = "upper_body"
    CORE = "core"
    CARDIOVASCULAR = "cardiovascular"


class AcuteLoadRating(str, Enum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


class BankState(str, Enum):
    FULL = "full"
    MODERATE = "moderate"
    LOW = "low"
    DEPLETED = "depleted"


class DepositQuality(str, Enum):
    STRONG = "strong"
    ADEQUATE = "adequate"
    POOR = "poor"
    VERY_POOR = "very_poor"


class TrainingPhase(str, Enum):
    ACCUMULATION = "accumulation"
    OVERREACHING = "overreaching"
    DELOAD = "deload"
    PEAK = "peak"
    MAINTENANCE = "maintenance"
    UNDETERMINED = "undetermined"


class BalanceStatusLabel(str, Enum):
    WELL_RECOVERED = "well_recovered"
    MODERATELY_RECOVERED = "moderately_recovered"
    PARTIALLY_RECOVERED = "partially_recovered"
    SIGNIFICANTLY_FATIGUED = "significantly_fatigued"
    DEPLETED = "depleted"


class TrendDirection(str, Enum):
    RISING = "rising"
    STABLE = "stable"
    DECLINING = "declining"


class ConfidenceLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class PeakDayStatus(str, Enum):
    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    OFF_TRACK = "off_track"


# ---------------------------------------------------------------------------
# RecoveryEngineBaseline — Sub-models
# ---------------------------------------------------------------------------


class RecoveryFingerprint(BaseModel):
    """Personal recovery parameters learned from the user's data.

    These are LLM-interpreted from historical data patterns, not
    arithmetic formulas. Updated daily by the nightly job.
    """

    deposit_rate: Optional[str] = None
    debt_tolerance: Optional[str] = None
    recovery_curve_shape: Optional[str] = None
    sleep_sensitivity: Optional[str] = None
    systemic_bleed_rate: Optional[str] = None
    bank_strength: Optional[str] = None
    training_age: Optional[str] = None
    stress_sensitivity: Optional[str] = None
    plateau_threshold_weeks: Optional[int] = Field(default=4)

    last_updated: Optional[datetime] = None
    confidence: Optional[str] = Field(default="cold_start")

    raw_assessment: Optional[str] = None


class SubAccountLoad(BaseModel):
    """Pre-computed acute load for a single sub-account."""

    account: str
    acute_load_rating: str
    last_trained: Optional[datetime] = None
    days_since_trained: Optional[float] = None
    recent_sessions_summary: Optional[str] = None
    exercises_mapped: list[str] = Field(default_factory=list)


class BankIndicators(BaseModel):
    """Systemic (CNS + hormonal) fatigue indicators."""

    rpe_trend: Optional[str] = None
    consecutive_hard_days: Optional[int] = None
    motivation_trend: Optional[str] = None
    deposit_quality_trend: Optional[str] = None
    bank_state_estimate: Optional[str] = None


class PreComputedContext(BaseModel):
    """Nightly pre-computed recovery context.

    Everything the morning LLM call needs that doesn't depend on
    today's sleep/wellness data.
    """

    sub_account_loads: list[SubAccountLoad] = Field(default_factory=list)
    bank_indicators: BankIndicators = Field(default_factory=BankIndicators)

    chronic_load_baseline: Optional[str] = None
    acute_chronic_ratio: Optional[float] = None
    training_phase: Optional[str] = Field(default="undetermined")
    training_phase_reasoning: Optional[str] = None

    warnings: list[str] = Field(default_factory=list)
    warning_details: list[str] = Field(default_factory=list)

    active_injury_flags: list[str] = Field(default_factory=list)
    active_illness: bool = False
    menstrual_phase: Optional[str] = None
    menstrual_phase_modifier: Optional[str] = None

    break_detected: bool = False
    detraining_adjustment: Optional[str] = None

    recent_performance_summaries: list[str] = Field(default_factory=list)
    data_completeness_score: Optional[float] = None

    # Raw data for the morning LLM call
    training_events_formatted: Optional[str] = None
    sleep_data_formatted: Optional[str] = None
    nutrition_data_formatted: Optional[str] = None
    wellness_data_formatted: Optional[str] = None
    stress_context_formatted: Optional[str] = None
    caffeine_data_formatted: Optional[str] = None
    alcohol_data_formatted: Optional[str] = None
    active_patterns_formatted: Optional[str] = None

    computed_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# RecoveryEngineBaseline — Main Document
# ---------------------------------------------------------------------------


class RecoveryEngineBaseline(BaseModel):
    """Per-user persistent document for the Recovery Engine.

    Stores the personal fingerprint (learned parameters) and the
    nightly pre-computed context. Updated by the nightly job.

    Collection: RecoveryEngineBaseline
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    fingerprint: RecoveryFingerprint = Field(
        default_factory=RecoveryFingerprint,
    )
    pre_computed: Optional[PreComputedContext] = None

    onboarding_complete: bool = False
    onboarding_answers: Optional[dict[str, Any]] = None

    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def to_mongo(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=False, exclude={"id"})
        if self.id is not None:
            data["_id"] = ObjectId(self.id)
        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        if doc is None:
            raise ValueError("Cannot construct RecoveryEngineBaseline from None")
        data = dict(doc)
        if "_id" in data:
            data["_id"] = str(data["_id"])
        return cls.model_validate(data)


# ---------------------------------------------------------------------------
# RecoveryAssessment — Sub-models
# ---------------------------------------------------------------------------


class SubAccountBalance(BaseModel):
    """Recovery balance for a single sub-account."""

    account: str
    balance: int = Field(ge=0, le=100)
    trend: str
    confidence: str
    status_label: str
    detail: str
    last_trained: Optional[str] = None
    exercises_involved: list[str] = Field(default_factory=list)


class BankStateAssessment(BaseModel):
    """Systemic (CNS + hormonal) recovery state."""

    balance: int = Field(ge=0, le=100)
    state: str
    detail: str
    systemic_signals_count: int = 0


class ReadinessRecommendation(BaseModel):
    """What this means for today's training."""

    recommendation: str
    peak_day_status: Optional[str] = None


# ---------------------------------------------------------------------------
# RecoveryAssessment — Main Document
# ---------------------------------------------------------------------------


class RecoveryAssessment(BaseModel):
    """Daily recovery assessment for a user.

    Produced by the morning trigger after sleep is logged.
    One document per user per day.

    Collection: RecoveryAssessment
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    assessment_date: datetime

    # Sub-account balances
    accounts: list[SubAccountBalance] = Field(default_factory=list)

    # Systemic state
    bank: BankStateAssessment = Field(
        default_factory=lambda: BankStateAssessment(
            balance=50, state="undetermined", detail="Not yet assessed",
        ),
    )

    # Training phase
    phase: str = "undetermined"

    # Key factors
    key_factors: list[str] = Field(default_factory=list)

    # Warnings
    warnings: list[str] = Field(default_factory=list)

    # Readiness
    readiness: ReadinessRecommendation = Field(
        default_factory=lambda: ReadinessRecommendation(
            recommendation="Not yet assessed",
        ),
    )

    # Narrative
    narrative: str = ""

    # Confidence
    confidence: str = "low"
    data_completeness: float = 0.0
    estimated_inputs: list[str] = Field(default_factory=list)

    # Context
    active_scenarios: list[str] = Field(default_factory=list)
    active_patterns_referenced: list[str] = Field(default_factory=list)
    contradictions_noted: Optional[str] = None

    # User's self-report
    user_self_report: Optional[str] = None

    # Input summaries
    sleep_summary: Optional[str] = None
    training_load_summary: Optional[str] = None
    nutrition_summary: Optional[str] = None
    stress_summary: Optional[str] = None

    # User feedback
    feedback_rating: Optional[int] = Field(default=None, ge=1, le=5)
    feedback_at: Optional[datetime] = None

    # Metadata
    computed_at: datetime = Field(default_factory=_utcnow)
    engine_version: str = "1.0"
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def to_mongo(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=False, exclude={"id"})
        if self.id is not None:
            data["_id"] = ObjectId(self.id)
        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        if doc is None:
            raise ValueError("Cannot construct RecoveryAssessment from None")
        data = dict(doc)
        if "_id" in data:
            data["_id"] = str(data["_id"])
        return cls.model_validate(data)
