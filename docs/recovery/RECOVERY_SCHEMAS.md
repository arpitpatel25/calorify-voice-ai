# Recovery Engine — Schema Design

> **What this file is:** Schema definitions for the two new collections introduced by the Recovery Engine. These are OUTPUT schemas — the engine consumes data from existing module event collections and produces these documents.
>
> **Existing schemas consumed by the engine (NOT defined here):**
> All 16 module event collections (SleepEvent, TrainingEvent, RecoveryCheckin, EnergyEvent, NutritionEvent, CaffeineEvent, AlcoholEvent, MentalStateEvent, ContextualEvent, MenstrualCycleEvent, InjuryEvent, IllnessEvent, etc.) plus RecoveryMemory, TrainingMemory, SleepMemory, and all other module memories. These are inputs. See the existing module schemas in `calorify/app/*/schema.py`.

---

## Collection 1: RecoveryEngineBaseline

**Collection name:** `RecoveryEngineBaseline`
**Cardinality:** One document per user (persistent, updated by nightly job)
**Purpose:** Stores the personal recovery fingerprint and pre-computed context that the morning assessment uses. This is the "coach's notebook" — everything the engine has learned about this specific user's recovery profile, plus the nightly pre-computed training load analysis.

### Schema

```python
class RecoveryFingerprint(BaseModel):
    """Personal recovery parameters learned from the user's data.

    These are LLM-interpreted from historical data patterns, not
    arithmetic formulas. Updated every 3-5 days by the nightly job.
    """

    deposit_rate: Optional[str] = None
        # How quickly this person replenishes recovery per day
        # Values: "very_slow" | "slow" | "moderate" | "fast" | "very_fast"
        # Learned from: RPE recovery speed after hard sessions

    debt_tolerance: Optional[str] = None
        # How many consecutive hard sessions before breakdown signals appear
        # Values: "very_low" | "low" | "moderate" | "high" | "very_high"
        # Learned from: observed pattern before fatigue flags emerge

    recovery_curve_shape: Optional[str] = None
        # Fast bouncer (recovers quickly then plateaus) vs slow steady
        # Values: "fast_bounce" | "steady" | "slow_start"
        # Learned from: days to return to baseline RPE post hard session

    sleep_sensitivity: Optional[str] = None
        # How much one bad night impacts next day performance
        # Values: "very_sensitive" | "sensitive" | "moderate" | "resilient"
        # Learned from: correlation between sleep quality and next-day RPE
        # Cold start: self-reported in onboarding

    systemic_bleed_rate: Optional[str] = None
        # How much hard training in one area suppresses others
        # Values: "high" | "moderate" | "low" | "very_low"
        # Learned from: cross-account fatigue patterns
        # Generally lower for advanced athletes

    bank_strength: Optional[str] = None
        # Overall systemic capacity — CNS and hormonal resilience
        # Values: "weak" | "developing" | "strong" | "very_strong"
        # Learned from: training age + consistency pattern

    training_age: Optional[str] = None
        # Years of consistent structured training
        # Values: "beginner" | "intermediate" | "advanced" | "elite"
        # Source: onboarding, refined over time

    stress_sensitivity: Optional[str] = None
        # How much life stress suppresses deposit
        # Values: "very_sensitive" | "sensitive" | "moderate" | "resilient"
        # Learned from: correlation between stress mentions and performance

    plateau_threshold_weeks: Optional[int] = None
        # How many weeks of flat load before under-stimulation flag
        # Default: 4 weeks

    last_updated: Optional[datetime] = None
    confidence: Optional[str] = None
        # "cold_start" | "early" | "established"

    raw_assessment: Optional[str] = None
        # LLM's full text reasoning for the current parameter values
        # Useful for debugging and transparency


class SubAccountLoad(BaseModel):
    """Pre-computed acute load for a single sub-account."""

    account: str
        # "lower_body" | "upper_body" | "core" | "cardiovascular"

    acute_load_rating: str
        # "low" | "moderate" | "high" | "very_high"

    last_trained: Optional[datetime] = None
        # When this sub-account was last significantly loaded

    days_since_trained: Optional[float] = None
        # Decimal days since last training

    recent_sessions_summary: Optional[str] = None
        # Brief text: "Heavy squats + RDLs 24h ago (RPE 8), moderate lunges 72h ago"

    exercises_mapped: list[str] = []
        # Exercises that loaded this account: ["squats", "romanian_deadlift", "leg_press"]


class PreComputedContext(BaseModel):
    """Nightly pre-computed recovery context.

    Everything the morning LLM call needs that doesn't depend on
    today's sleep/wellness data. Computed by the nightly job.
    """

    sub_account_loads: list[SubAccountLoad] = []
        # Acute load per sub-account (last 5 days)

    bank_indicators: BankIndicators
        # Systemic fatigue signals

    chronic_load_baseline: Optional[str] = None
        # Average weekly volume description: "4 sessions/week, ~12,000kg total volume"

    acute_chronic_ratio: Optional[float] = None
        # This week's load / recent average. >1.3 = injury risk flag

    training_phase: Optional[str] = None
        # "accumulation" | "overreaching" | "deload" | "peak" | "maintenance" | "undetermined"

    training_phase_reasoning: Optional[str] = None
        # Why this phase was detected: "Volume trending up 15% per week for 3 weeks"

    warnings: list[str] = []
        # Active warning flags: ["acute_chronic_ratio_high", "deload_overdue", etc.]

    warning_details: list[str] = []
        # Human-readable warning descriptions

    active_injury_flags: list[str] = []
        # Body areas with active injury/pain mentions

    active_illness: bool = False
        # Whether illness is currently flagged

    menstrual_phase: Optional[str] = None
        # "follicular" | "ovulation" | "luteal" | "menstrual" | null

    menstrual_phase_modifier: Optional[str] = None
        # Effect on recovery: "+15% deposit" or "-20% deposit"

    break_detected: bool = False
        # Whether a 7+ day training gap was detected

    detraining_adjustment: Optional[str] = None
        # If break detected: "10% limit reduction estimated"

    recent_performance_summaries: list[str] = []
        # Last 3-5 workout performance summaries (from Conversation docs)

    data_completeness_score: Optional[float] = None
        # 0.0 - 1.0: what % of expected inputs were available

    computed_at: datetime
        # When this pre-computation was done


class BankIndicators(BaseModel):
    """Systemic (CNS + hormonal) fatigue indicators."""

    rpe_trend: Optional[str] = None
        # "rising" | "stable" | "declining"
        # Rising = same loads feeling harder = fatigue accumulating

    consecutive_hard_days: Optional[int] = None
        # Days in a row with high-load sessions

    motivation_trend: Optional[str] = None
        # "declining" | "stable" | "good"
        # From recent energy/motivation reports

    deposit_quality_trend: Optional[str] = None
        # "strong" | "adequate" | "poor" | "very_poor"
        # From last 3 nights' sleep + nutrition + stress

    bank_state_estimate: Optional[str] = None
        # "full" | "moderate" | "low" | "depleted"


class RecoveryEngineBaseline(BaseModel):
    """Per-user persistent document for the Recovery Engine.

    Stores the personal fingerprint (learned parameters) and the
    nightly pre-computed context. Updated by the nightly job.

    Collection: RecoveryEngineBaseline
    """

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # Personal recovery fingerprint
    fingerprint: RecoveryFingerprint = Field(default_factory=RecoveryFingerprint)

    # Nightly pre-computed context
    pre_computed: Optional[PreComputedContext] = None

    # Onboarding status
    onboarding_complete: bool = False
    onboarding_answers: Optional[dict] = None
        # Raw onboarding answers stored for reference

    # Metadata
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
```

---

## Collection 2: RecoveryAssessment

**Collection name:** `RecoveryAssessment`
**Cardinality:** One document per user per day (created by morning trigger after sleep logged)
**Purpose:** The actual recovery output shown to the user. Contains sub-account balances, bank state, narrative, and user feedback. This is what appears on the home screen recovery card and detail view.

### Schema

```python
class SubAccountBalance(BaseModel):
    """Recovery balance for a single sub-account."""

    account: str
        # "lower_body" | "upper_body" | "core" | "cardiovascular"

    balance: int = Field(ge=0, le=100)
        # 0-100 recovery balance
        # 80-100: well recovered (push hard)
        # 60-79: moderately recovered (train normally)
        # 40-59: partially recovered (reduce intensity 15-25%)
        # 20-39: significantly fatigued (light work only)
        # 0-19: depleted (rest this account)

    trend: str
        # "rising" | "stable" | "declining"
        # Based on comparison to previous day's assessment

    confidence: str
        # "high" | "medium" | "low"

    status_label: str
        # Human-readable: "well_recovered" | "moderately_recovered" |
        # "partially_recovered" | "significantly_fatigued" | "depleted"

    detail: str
        # Specific reason: "Heavy squats 24h ago, typically need 48h. Soreness 4/10 reported."

    last_trained: Optional[datetime] = None
    exercises_involved: list[str] = []
        # What exercises loaded this account recently


class BankState(BaseModel):
    """Systemic (CNS + hormonal) recovery state."""

    balance: int = Field(ge=0, le=100)
    state: str
        # "full" | "moderate" | "low" | "depleted"
    detail: str
        # Why: "3 consecutive hard days + poor sleep trend"


class RecoveryAssessment(BaseModel):
    """Daily recovery assessment for a user.

    Produced by the morning trigger after sleep is logged.
    One document per user per day.

    Collection: RecoveryAssessment
    """

    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str
    assessment_date: datetime
        # The date this assessment is for (today)

    # === Sub-account balances ===
    accounts: list[SubAccountBalance]
        # Four sub-accounts: lower_body, upper_body, core, cardiovascular

    # === Systemic state ===
    bank: BankState

    # === Training phase ===
    phase: str
        # "accumulation" | "overreaching" | "deload" | "peak" | "maintenance" | "undetermined"

    # === Key factors ===
    key_factors: list[str]
        # 3-5 most important signals driving today's assessment
        # e.g. ["Sleep debt — 5.5h average over 3 nights", "High acute load — 4 sessions in 5 days"]

    # === Warnings ===
    warnings: list[str]
        # Active warning flags in human-readable form
        # e.g. ["Acute:chronic ratio 1.4 — injury risk elevated", "Deload overdue — 4 weeks of high load"]

    # === Readiness ===
    readiness_recommendation: str
        # Overall recommendation: what this means for today's training
        # e.g. "Upper body is fresh — good day for pressing. Legs need another day."

    peak_day_status: Optional[str] = None
        # "on_track" | "at_risk" | "off_track" | null (if no peak day set)

    # === Narrative ===
    narrative: str
        # The full human-readable assessment (150-250 words)
        # Grounded in athlete's own data, no scores, always explains why

    # === Confidence ===
    confidence: str
        # "high" | "medium" | "low"

    data_completeness: float
        # 0.0 - 1.0: what % of expected inputs were available

    estimated_inputs: list[str]
        # Which inputs were estimated vs actual
        # e.g. ["sleep_tuesday_estimated", "rpe_monday_estimated"]

    # === Context ===
    active_scenarios: list[str]
        # Which user scenarios are active: ["C", "G", "H"]

    active_patterns_referenced: list[str]
        # Pattern IDs that were relevant to this assessment

    # === User's self-report ===
    user_self_report: Optional[str] = None
        # What the user said about how they feel today
        # Always shown alongside assessment, never hidden

    # === Inputs summary ===
    sleep_summary: Optional[str] = None
        # "7h, quality 4/5, morning freshness 3/5"

    training_load_summary: Optional[str] = None
        # "4 sessions in 5 days, heavy legs yesterday"

    nutrition_summary: Optional[str] = None
        # "Protein adequate, calories in surplus"

    stress_summary: Optional[str] = None
        # "Work stress mentioned, menstrual phase: luteal"

    # === User Feedback ===
    feedback_rating: Optional[int] = Field(default=None, ge=1, le=5)
        # Star rating from user (1-5), nullable until user provides

    feedback_at: Optional[datetime] = None
        # When the user provided feedback

    # === Metadata ===
    computed_at: datetime
        # When this assessment was generated

    engine_version: str = "1.0"
        # For tracking which version of the engine produced this

    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
```

---

## How They Relate to Existing Schemas

```
EXISTING (inputs to engine):
├── SleepEvent              → sleep duration, quality, disruptions
├── TrainingEvent           → exercises, volume, RPE, duration
├── RecoveryCheckinEvent    → soreness, fatigue, readiness (user-reported)
├── RecoveryActionEvent     → stretching, foam rolling, etc. (what user did)
├── EnergyEvent             → energy level, trend
├── NutritionEvent          → calories, protein, meal timing
├── MentalStateEvent        → stress, mood, motivation
├── CaffeineEvent           → caffeine timing, amount
├── AlcoholEvent            → drinks, timing
├── InjuryEvent             → active injuries, pain levels
├── IllnessEvent            → active illness, symptoms
├── MenstrualCycleEvent     → cycle phase, symptoms
├── ContextualEvent         → travel, work stress, life events
├── RecoveryMemory          → module-level baselines (soreness duration, recovery by intensity)
├── TrainingMemory          → training templates, baselines
├── SleepMemory             → sleep baselines
├── Conversation            → performance summaries, transcripts
└── Pattern / UserActivePatterns → active patterns relevant to recovery

NEW (engine output):
├── RecoveryEngineBaseline  → per user (persistent) — fingerprint + pre-computed context
└── RecoveryAssessment      → per user per day — the actual recovery shown to user
```

---

## Index Recommendations

**RecoveryEngineBaseline:**
- Unique index on `user_id`

**RecoveryAssessment:**
- Compound index on `(user_id, assessment_date)` — unique per user per day
- Index on `user_id` for fetching user's assessment history
- Index on `assessment_date` for admin/analytics queries
