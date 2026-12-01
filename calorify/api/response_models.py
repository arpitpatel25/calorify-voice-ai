"""
API Response Models — Pydantic models defining the exact JSON contract for every endpoint.

These models serve three purposes:
1. Guarantee consistent response structure (no missing fields)
2. Auto-generate OpenAPI/Swagger documentation
3. Serve as the single source of truth for Flutter model generation

Every API endpoint should use a response model via FastAPI's response_model parameter.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Common / Shared
# ---------------------------------------------------------------------------


class StatusResponse(BaseModel):
    """Generic status response for mutations."""

    status: str
    event_id: Optional[str] = None
    message: Optional[str] = None


# ---------------------------------------------------------------------------
# Module Events (CRUD — all 16 modules)
# ---------------------------------------------------------------------------


class EventCreateResponse(BaseModel):
    """Response for POST /v2/modules/{module}/events"""

    event_id: str


class EventUpdateResponse(BaseModel):
    """Response for PUT /v2/modules/{module}/events/{id}"""

    status: str = "updated"
    event_id: str


class EventDeleteResponse(BaseModel):
    """Response for DELETE /v2/modules/{module}/events/{id}"""

    status: str = "deleted"
    event_id: str


class EventDetailResponse(BaseModel):
    """Response for GET /v2/modules/{module}/events/{id} — single event.

    Base fields are defined here. Module-specific fields are allowed via extra="allow".
    """

    id: Optional[str] = None
    user_id: Optional[str] = None
    module: Optional[str] = None
    event_date: Optional[str] = None
    logged_via: Optional[str] = None
    conversation_id: Optional[str] = None
    deleted: bool = False
    processed: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = {"extra": "allow"}


class EventListResponse(BaseModel):
    """Response for GET /v2/modules/{module}/events — paginated list."""

    events: List[Dict[str, Any]]
    count: int


class MemoryResponse(BaseModel):
    """Response for GET /v2/modules/{module}/memory"""

    available: bool
    memory: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Nutrition
# ---------------------------------------------------------------------------


class NutritionAnalyzeResponse(BaseModel):
    """Response for POST /v2/nutrition/analyze — async submission."""

    event_id: str
    status: str = "processing"
    message: str = "Food analysis started"


class NutritionEventStatusResponse(BaseModel):
    """Response for GET /v2/nutrition/events/{id}/status — poll for completion."""

    event_id: str
    status: str  # "processing" | "completed" | "failed"

    # Present when status == "completed"
    total_calories: Optional[float] = None
    total_protein_g: Optional[float] = None
    total_carbs_g: Optional[float] = None
    total_fat_g: Optional[float] = None
    meal_name: Optional[str] = None
    meal_type: Optional[str] = None
    foods: List[Dict[str, Any]] = Field(default_factory=list)

    # Present when status == "failed"
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Protein
# ---------------------------------------------------------------------------


class ProteinProgressResponse(BaseModel):
    """Response for GET /v2/protein/progress — today's protein tracking."""

    date: str  # YYYY-MM-DD
    consumed_g: float
    target_g: Optional[float] = None
    target_met: bool = False
    progress_percentage: float = 0.0
    meal_count: int = 0


class ProteinHistoryRecord(BaseModel):
    """Single day in protein history."""

    date: str  # YYYY-MM-DD
    consumed_g: float
    target_g: Optional[float] = None
    target_met: bool = False
    meal_count: int = 0


class ProteinHistoryResponse(BaseModel):
    """Response for GET /v2/protein/history"""

    days_requested: int
    records: List[ProteinHistoryRecord]
    count: int


class ProteinTargetResponse(BaseModel):
    """Response for PUT /v2/protein/target"""

    status: str = "updated"
    target_g: float


# ---------------------------------------------------------------------------
# Sleep
# ---------------------------------------------------------------------------


class SleepLogResponse(BaseModel):
    """Response for POST /v2/sleep/log.

    Recovery assessment runs asynchronously via SQS — the client should
    poll GET /v2/recovery to pick up the result once it's ready.
    """

    event_id: str
    status: str = "created"
    recovery_queued: bool = False


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------


class BankTrendPoint(BaseModel):
    """Single point in the 7-day bank trend."""

    date: str
    score: Optional[int] = None


class RecoveryResponse(BaseModel):
    """Response for GET /v2/recovery — covers both available and not-available states.

    When available=False: only `reason` is set.
    When available=True: `assessment`, `trend_7day`, `active_patterns` are populated.
    """

    available: bool
    reason: Optional[str] = None  # Set when available=False
    assessment: Optional[Dict[str, Any]] = None  # Full RecoveryAssessment (serialized)
    trend_7day: Optional[Dict[str, Any]] = None
    active_patterns: List[Dict[str, Any]] = Field(default_factory=list)


class RecoveryFeedbackResponse(BaseModel):
    """Response for POST /v2/recovery/feedback"""

    status: str = "updated"
    rating: int


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------


class PatternCardStatistics(BaseModel):
    """Statistics for a pattern card."""

    times_confirmed: Optional[int] = None
    times_detected: Optional[int] = None
    confirmation_rate: Optional[float] = None


class ActivePatternCard(BaseModel):
    """Single active pattern card for home screen / patterns tab."""

    instance_id: Optional[str] = None
    pattern_id: Optional[str] = None
    started_tracking: Optional[str] = None
    relevance_window: Optional[Any] = None
    pattern_name: Optional[str] = None
    pattern_description: Optional[str] = None
    pattern_type: Optional[str] = None
    confidence: Optional[str] = None
    suggestion: Optional[str] = None
    statistics: Optional[Dict[str, Any]] = None


class ActivePatternsResponse(BaseModel):
    """Response for GET /v2/patterns/active"""

    cards: List[ActivePatternCard] = Field(default_factory=list)
    count: int = 0


class ActivePatternDetailResponse(BaseModel):
    """Response for GET /v2/patterns/active/{instance_id}"""

    available: bool = True
    current_instance: Dict[str, Any]
    pattern: Dict[str, Any]
    recent_evidence: List[Dict[str, Any]] = Field(default_factory=list)


class PatternLibraryItem(BaseModel):
    """Single pattern in the library list."""

    pattern_id: Optional[str] = None
    pattern_name: Optional[str] = None
    pattern_description: Optional[str] = None
    pattern_type: Optional[str] = None
    confidence: Optional[str] = None
    status: Optional[str] = None
    suggestion_text: Optional[str] = None
    encouragement_text: Optional[str] = None
    warning_text: Optional[str] = None
    insight_text: Optional[str] = None
    intervention_type: Optional[str] = None
    statistics: Optional[Dict[str, Any]] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    is_active: bool = False


class PatternLibraryResponse(BaseModel):
    """Response for GET /v2/patterns/library"""

    patterns: List[PatternLibraryItem] = Field(default_factory=list)
    count: int = 0


class PatternDetailResponse(BaseModel):
    """Response for GET /v2/patterns/library/{pattern_id}"""

    available: bool = True
    pattern: Dict[str, Any]
    is_active: bool = False
    active_instance: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Menstrual Cycle
# ---------------------------------------------------------------------------


class CycleStateResult(BaseModel):
    """Cycle state result from period_start trigger."""

    updated: bool = True
    cycle_id: Optional[str] = None
    current_day: int = 1
    current_phase: str = "menstrual"
    next_period_predicted: Optional[str] = None


class MenstrualCycleLogResponse(BaseModel):
    """Response for POST /v2/menstrual-cycle/log"""

    event_id: str
    status: str = "created"
    event_type: str
    cycle_id: Optional[str] = None
    cycle_state_updated: bool = False
    cycle_state: Optional[CycleStateResult] = None


# ---------------------------------------------------------------------------
# Routines
# ---------------------------------------------------------------------------


class RoutineCreateResponse(BaseModel):
    """Response for POST /v2/routines"""

    routine_id: str


class RoutineListResponse(BaseModel):
    """Response for GET /v2/routines"""

    routines: List[Dict[str, Any]]
    count: int


class RoutineDetailResponse(BaseModel):
    """Response for GET /v2/routines/{id} — full routine object."""

    id: str
    user_id: str
    name: str
    description: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    blocks: List[Dict[str, Any]] = Field(default_factory=list)
    times_completed: int = 0
    last_used_at: Optional[str] = None
    is_archived: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    model_config = {"extra": "allow"}


class RoutineDeleteResponse(BaseModel):
    """Response for DELETE /v2/routines/{id}"""

    status: str = "archived"
    routine_id: str


class RoutineDuplicateResponse(BaseModel):
    """Response for POST /v2/routines/{id}/duplicate"""

    routine_id: str
    duplicated_from: str


class RoutineParseResponse(BaseModel):
    """Response for POST /v2/routines/parse — LLM-parsed exercise steps."""

    steps: List[Dict[str, Any]]
    count: int


# ---------------------------------------------------------------------------
# User Account
# ---------------------------------------------------------------------------


class UserResponse(BaseModel):
    """Response for GET /v2/users/me"""

    user_id: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    timezone: Optional[str] = None
    status: str = "active"
    created_at: Optional[str] = None

    # Onboarding profile fields — populated via POST /users/me/onboarding/profile.
    # All optional with safe defaults so pre-onboarding users serialize cleanly.
    preferred_name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    sport_types: List[str] = Field(default_factory=list)
    training_experience: Optional[str] = None
    training_frequency_days: Optional[int] = None
    sleep_hours: Optional[float] = None
    tracks_menstrual_cycle: Optional[bool] = None
    ui_onboarding_complete: bool = False
    voice_onboarding_complete: bool = False


class UserCreateResponse(BaseModel):
    """Response for POST /v2/users"""

    user_id: str
    created: bool  # True if new account, False if already existed
    timezone: Optional[str] = None


class OnboardingStatusResponse(BaseModel):
    """Response for GET /v2/users/me/onboarding.

    Returns both the UI onboarding state (from User.ui_onboarding_complete)
    and the voice onboarding state (from OnboardingState.onboarding_mode_completed).
    Flutter reads both to route between ProfileOnboardingScreen, voice
    onboarding, and the main app.
    """

    ui_onboarding_complete: bool = False
    voice_onboarding_complete: bool = False
    onboarding_mode_completed: bool
    general_complete: bool
    recovery_complete: bool
    all_complete: bool
    topics_completed: int
    topics_total: int
    pending_topics: List[str]
    voice_pending_topics: List[str] = Field(default_factory=list)


class UserOnboardingProfileResponse(BaseModel):
    """Response for POST /v2/users/me/onboarding/profile."""

    status: str
    ui_onboarding_complete: bool
    cycle_bootstrapped: bool = False
    cycle_state: Optional[Dict[str, Any]] = None


# ---------------------------------------------------------------------------
# Conversation Processing & Summary
# ---------------------------------------------------------------------------


class ConversationStatusResponse(BaseModel):
    """Response for GET /v2/conversations/{id}/status"""

    conversation_id: str
    status: str  # "active" | "completed" | "abandoned"
    processing_status: str  # "pending" | "processing" | "completed" | "failed"
    processing_completed_at: Optional[str] = None
    events_logged: int = 0
    modules_involved: List[str] = Field(default_factory=list)


class ConversationSummaryItemResponse(BaseModel):
    """One line item in the summary."""

    module: str
    text: str
    event_id: Optional[str] = None


class ConversationSummaryResponse(BaseModel):
    """Response for GET /v2/conversations/{id}/summary"""

    conversation_id: str
    mode: str
    items: List[ConversationSummaryItemResponse] = Field(default_factory=list)
    workout_headline: Optional[str] = None
    events_logged: int = 0
    modules_involved: List[str] = Field(default_factory=list)
    summary_reviewed: bool = False


class LatestSummaryResponse(BaseModel):
    """Response for GET /v2/users/me/latest-summary"""

    available: bool
    conversation_id: Optional[str] = None
    mode: Optional[str] = None
    items: List[ConversationSummaryItemResponse] = Field(default_factory=list)
    workout_headline: Optional[str] = None
    events_logged: int = 0
    modules_involved: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Workout Detail View Response
# ---------------------------------------------------------------------------
#
# Shape matches shared-docs/ui/WORKOUT_VIEW_UI.md. Assembled by
# GET /v2/workouts/{conversation_id} via calorify.api.utils.workout_helpers.
#
# Design notes:
# - Returns raw-ish fields, not pre-formatted display strings. Flutter
#   formats "+2.5kg" labels, trend arrows, "Primary: Chest" sentences etc.
# - Backend DOES the heavy lifting (DB queries, muscle map, PR detection,
#   recovery context assembly) because mobile can't efficiently do 8-15
#   sequential requests over flaky networks.


class WorkoutSessionMeta(BaseModel):
    name: Optional[str] = None
    date: Optional[datetime] = None
    duration_minutes: Optional[float] = None
    total_volume_kg: Optional[float] = None
    total_distance_km: Optional[float] = None
    exercise_count: Optional[int] = None
    set_count: Optional[int] = None
    session_quality: Optional[str] = None
    pr_count: int = 0
    training_type: Optional[str] = None
    training_name: Optional[str] = None
    routine_id: Optional[str] = None
    routine_name: Optional[str] = None


class WorkoutPerformanceSummary(BaseModel):
    key_observation: Optional[str] = None
    summary: Optional[str] = None
    volume_vs_baseline: Optional[str] = None
    session_quality: Optional[str] = None
    limiting_factors: List[str] = Field(default_factory=list)
    was_intentional_light: bool = False


class WorkoutExerciseSet(BaseModel):
    reps: Optional[int] = None
    weight_kg: Optional[float] = None
    duration_seconds: Optional[int] = None
    rpe: Optional[int] = None
    set_type: Optional[str] = None
    timestamp: Optional[datetime] = None


class WorkoutExerciseHistoryEntry(BaseModel):
    date: Optional[datetime] = None
    sets_count: int = 0
    best_set_weight_kg: Optional[float] = None
    best_set_reps: Optional[int] = None
    total_volume: Optional[float] = None
    conversation_id: Optional[str] = None


class WorkoutExercisePRInfo(BaseModel):
    is_pr: bool = False
    weight_kg: Optional[float] = None
    reps: Optional[int] = None
    volume: Optional[float] = None
    previous_best_weight_kg: Optional[float] = None
    previous_best_reps: Optional[int] = None
    previous_best_volume: Optional[float] = None


class WorkoutExerciseDetail(BaseModel):
    name: str
    status: Optional[str] = None  # completed / skipped
    entries: List[WorkoutExerciseSet] = Field(default_factory=list)
    notes: Optional[str] = None
    history: List[WorkoutExerciseHistoryEntry] = Field(default_factory=list)
    pr: Optional[WorkoutExercisePRInfo] = None
    is_new_exercise: bool = False  # true when zero historical results


class WorkoutMuscleDistribution(BaseModel):
    """6-axis muscle distribution, values 0-100 (max-normalized)."""

    chest: int = 0
    back: int = 0
    shoulders: int = 0
    arms: int = 0
    core: int = 0
    legs: int = 0


class WorkoutSessionStats(BaseModel):
    total_volume_kg: Optional[float] = None
    total_sets: Optional[int] = None
    total_reps: Optional[int] = None
    duration_minutes: Optional[float] = None
    avg_rpe: Optional[float] = None
    prs_hit: int = 0
    exercise_count: Optional[int] = None
    total_distance_km: Optional[float] = None
    avg_pace_per_km_seconds: Optional[float] = None


class WorkoutSorenessArea(BaseModel):
    body_part: Optional[str] = None
    severity: Optional[int] = None
    type: Optional[str] = None


class WorkoutRecoveryContext(BaseModel):
    bank_score: Optional[int] = None
    bank_state: Optional[str] = None
    readiness_recommendation: Optional[str] = None
    sleep_hours: Optional[float] = None
    sleep_quality: Optional[int] = None
    energy_level: Optional[int] = None
    overall_soreness: Optional[int] = None
    soreness_areas: List[WorkoutSorenessArea] = Field(default_factory=list)
    available: bool = False


class WorkoutSimilarSession(BaseModel):
    event_date: Optional[datetime] = None
    training_name: Optional[str] = None
    training_type: Optional[str] = None
    duration_minutes: Optional[float] = None
    rpe: Optional[int] = None
    total_volume_kg: Optional[float] = None
    total_sets: Optional[int] = None
    total_reps: Optional[int] = None
    total_distance_km: Optional[float] = None
    conversation_id: Optional[str] = None


class WorkoutDetailResponse(BaseModel):
    """Full response for GET /v2/workouts/{conversation_id}."""

    conversation_id: str
    session_meta: WorkoutSessionMeta
    performance_summary: Optional[WorkoutPerformanceSummary] = None
    exercises: List[WorkoutExerciseDetail] = Field(default_factory=list)
    muscle_distribution: WorkoutMuscleDistribution = Field(
        default_factory=WorkoutMuscleDistribution,
    )
    session_stats: WorkoutSessionStats = Field(default_factory=WorkoutSessionStats)
    recovery_context: WorkoutRecoveryContext = Field(
        default_factory=WorkoutRecoveryContext,
    )
    similar_sessions: List[WorkoutSimilarSession] = Field(default_factory=list)
    user_comments: List[str] = Field(default_factory=list)


class WorkoutListItem(BaseModel):
    """One workout on a date — used by GET /v2/workouts?date=YYYY-MM-DD
    when multiple workouts exist and Flutter needs a picker."""

    conversation_id: str
    training_event_id: Optional[str] = None
    name: Optional[str] = None
    started_at: Optional[datetime] = None
    duration_minutes: Optional[float] = None
    training_type: Optional[str] = None
    total_volume_kg: Optional[float] = None
    total_distance_km: Optional[float] = None
    session_quality: Optional[str] = None
    exercise_count: Optional[int] = None


class WorkoutListResponse(BaseModel):
    date: str
    workouts: List[WorkoutListItem] = Field(default_factory=list)
    count: int = 0
