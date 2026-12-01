"""
Training module schemas — event, memory, and supporting models.

Collection: ``TrainingEvent``   Module: ``training``

This is the most complex module with multiple training type sub-models
(strength, cardio, sport-specific, mobility).
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from calorify.core.base_event import BaseEvent
from calorify.core.base_memory import BaseModuleMemory
from calorify.core.enums import ModuleName

# ===========================================================================
# Enums
# ===========================================================================


class TrainingType(str, Enum):
    """Top-level training type."""

    STRENGTH = "strength"
    CARDIO = "cardio"
    SPORT_SPECIFIC = "sport_specific"
    MOBILITY = "mobility"


class PerformanceQuality(str, Enum):
    """Self-assessed performance quality for a session."""

    GREAT = "great"
    GOOD = "good"
    OKAY = "okay"
    POOR = "poor"
    TERRIBLE = "terrible"


class StrengthFeeling(str, Enum):
    """Perceived strength level during training."""

    STRONG = "strong"
    NORMAL = "normal"
    WEAK = "weak"


# --- Strength enums -------------------------------------------------------


class Equipment(str, Enum):
    """Equipment used for a strength exercise."""

    BARBELL = "barbell"
    DUMBBELL = "dumbbell"
    KETTLEBELL = "kettlebell"
    MACHINE = "machine"
    CABLE = "cable"
    BODYWEIGHT = "bodyweight"
    BAND = "band"
    SMITH_MACHINE = "smith_machine"
    OTHER = "other"


class SetType(str, Enum):
    """Type of an individual set."""

    WARMUP = "warmup"
    WORKING = "working"
    DROP = "drop"
    AMRAP = "amrap"
    CLUSTER = "cluster"
    REST_PAUSE = "rest_pause"
    OTHER = "other"


# --- Cardio enums ----------------------------------------------------------


class CardioActivity(str, Enum):
    """Type of cardio activity."""

    RUNNING = "running"
    CYCLING = "cycling"
    SWIMMING = "swimming"
    ROWING = "rowing"
    WALKING = "walking"
    HIKING = "hiking"
    ELLIPTICAL = "elliptical"
    STAIR_CLIMBER = "stair_climber"
    JUMP_ROPE = "jump_rope"
    OTHER = "other"


# --- Sport-specific enums --------------------------------------------------


class Sport(str, Enum):
    """Sport type for sport-specific training."""

    BASKETBALL = "basketball"
    SOCCER = "soccer"
    TENNIS = "tennis"
    SWIMMING = "swimming"
    MARTIAL_ARTS = "martial_arts"
    BOXING = "boxing"
    ROCK_CLIMBING = "rock_climbing"
    VOLLEYBALL = "volleyball"
    BASEBALL = "baseball"
    GOLF = "golf"
    OTHER = "other"


class SportActivityType(str, Enum):
    """Type of sport-specific activity."""

    PRACTICE = "practice"
    GAME = "game"
    DRILL = "drill"
    SCRIMMAGE = "scrimmage"
    OTHER = "other"


class SportIntensity(str, Enum):
    """Intensity level for sport-specific training."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    MAX_EFFORT = "max_effort"


# --- Mobility enums --------------------------------------------------------


class MobilityActivityType(str, Enum):
    """Type of mobility work."""

    STRETCHING = "stretching"
    YOGA = "yoga"
    FOAM_ROLLING = "foam_rolling"
    MASSAGE = "massage"
    PHYSICAL_THERAPY = "physical_therapy"
    OTHER = "other"


# ===========================================================================
# Sub-models — Feel
# ===========================================================================


class TrainingFeel(BaseModel):
    """How the user felt during the training session."""

    energy: Optional[int] = Field(default=None, ge=1, le=10)
    focus: Optional[int] = Field(default=None, ge=1, le=10)
    strength: Optional[StrengthFeeling] = None
    soreness_areas: List[str] = Field(default_factory=list)
    notes: Optional[str] = None


# ===========================================================================
# Sub-models — Strength
# ===========================================================================


class StrengthSet(BaseModel):
    """A single set within a strength exercise."""

    set_number: Optional[int] = None
    reps: Optional[int] = None
    weight_kg: Optional[float] = None
    weight_lbs: Optional[float] = None
    duration_seconds: Optional[int] = None
    set_type: Optional[SetType] = None
    to_failure: Optional[bool] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    rest_after_seconds: Optional[int] = None
    notes: Optional[str] = None


class StrengthExercise(BaseModel):
    """A single exercise in a strength workout."""

    exercise_name: str
    equipment: Optional[Equipment] = None
    sets: List[StrengthSet] = Field(default_factory=list)
    notes: Optional[str] = None


class StrengthData(BaseModel):
    """Aggregate strength training data for the session."""

    exercises: List[StrengthExercise] = Field(default_factory=list)
    total_volume_kg: Optional[float] = None
    total_sets: Optional[int] = None
    total_reps: Optional[int] = None


# ===========================================================================
# Sub-models — Cardio
# ===========================================================================


class CardioInterval(BaseModel):
    """A single interval within a cardio segment."""

    interval_number: Optional[int] = None
    duration_seconds: Optional[int] = None
    distance_km: Optional[float] = None
    pace_per_km: Optional[str] = None
    heart_rate: Optional[int] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    rest_after_seconds: Optional[int] = None
    notes: Optional[str] = None


class CardioSegment(BaseModel):
    """A single activity segment within a cardio session."""

    activity: Optional[CardioActivity] = None
    distance_km: Optional[float] = None
    distance_miles: Optional[float] = None
    duration_seconds: Optional[int] = None
    pace_per_km: Optional[str] = None
    pace_per_mile: Optional[str] = None
    avg_heart_rate: Optional[int] = None
    max_heart_rate: Optional[int] = None
    elevation_gain_m: Optional[float] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    intervals: List[CardioInterval] = Field(default_factory=list)
    notes: Optional[str] = None


class CardioData(BaseModel):
    """Aggregate cardio training data for the session."""

    segments: List[CardioSegment] = Field(default_factory=list)
    total_distance_km: Optional[float] = None
    total_duration_seconds: Optional[int] = None
    avg_heart_rate: Optional[int] = None
    max_heart_rate: Optional[int] = None
    calories_burned: Optional[float] = None


# ===========================================================================
# Sub-models — Sport-Specific
# ===========================================================================


class DrillBlock(BaseModel):
    """A single drill or skill block within a sport-specific session."""

    drill_name: str
    duration_seconds: Optional[int] = None
    reps: Optional[int] = None
    intensity: Optional[SportIntensity] = None
    quality_rating: Optional[int] = Field(default=None, ge=1, le=10)
    focus_cue: Optional[str] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    rest_after_seconds: Optional[int] = None
    metrics: Optional[str] = Field(default=None, description="JSON-encoded metrics string")
    notes: Optional[str] = None


class SportSpecificData(BaseModel):
    """Sport-specific training data for the session."""

    sport: Optional[Sport] = None
    activity_type: Optional[SportActivityType] = None
    intensity: Optional[SportIntensity] = None
    drills: List[DrillBlock] = Field(default_factory=list)
    notes: Optional[str] = None


# ===========================================================================
# Sub-models — Mobility
# ===========================================================================


class MobilityFocusArea(BaseModel):
    """A single focus area within a mobility session."""

    area: str
    activity_type: Optional[MobilityActivityType] = None
    duration_seconds: Optional[int] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    notes: Optional[str] = None


class MobilityData(BaseModel):
    """Mobility / flexibility training data for the session."""

    activity_type: Optional[MobilityActivityType] = None
    focus_areas: List[MobilityFocusArea] = Field(default_factory=list)
    flexibility_rating: Optional[int] = Field(default=None, ge=1, le=10)
    pain_during: Optional[bool] = None
    notes: Optional[str] = None


# ===========================================================================
# Event
# ===========================================================================


class TrainingEvent(BaseEvent):
    """Training-specific event stored in the ``TrainingEvent`` collection."""

    module: ModuleName = ModuleName.TRAINING

    # Core fields
    training_type: TrainingType
    training_name: Optional[str] = None
    description: Optional[str] = None
    duration_minutes: Optional[int] = None
    rpe: Optional[int] = Field(default=None, ge=1, le=10)
    performance_quality: Optional[PerformanceQuality] = None

    # Routine correlation — populated when this TrainingEvent was extracted
    # from a voice workout session that used a saved Routine. Enables
    # "how often do you follow routine X?" analytics + Routine.times_completed
    # increment. Populated in post_conversation_worker from
    # Conversation.workout_state.routine_id.
    routine_id: Optional[str] = None
    routine_name: Optional[str] = None  # denormalized for quick display

    # Feel
    feel: Optional[TrainingFeel] = None

    # Type-specific data (only one should be populated per event)
    strength_data: Optional[StrengthData] = None
    cardio_data: Optional[CardioData] = None
    sport_specific_data: Optional[SportSpecificData] = None
    mobility_data: Optional[MobilityData] = None

    notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        """Extend base serialisation with enum conversions for all nested models."""
        data = super().to_mongo()

        # Top-level enums
        data["training_type"] = self.training_type.value
        if self.performance_quality is not None:
            data["performance_quality"] = self.performance_quality.value

        # Feel enums
        feel = data.get("feel")
        if feel and "strength" in feel and hasattr(feel["strength"], "value"):
            feel["strength"] = feel["strength"].value

        # Strength data enums
        strength = data.get("strength_data")
        if strength:
            for exercise in strength.get("exercises", []):
                if "equipment" in exercise and hasattr(exercise["equipment"], "value"):
                    exercise["equipment"] = exercise["equipment"].value
                for s in exercise.get("sets", []):
                    if "set_type" in s and hasattr(s["set_type"], "value"):
                        s["set_type"] = s["set_type"].value

        # Cardio data enums
        cardio = data.get("cardio_data")
        if cardio:
            for segment in cardio.get("segments", []):
                if "activity" in segment and hasattr(segment["activity"], "value"):
                    segment["activity"] = segment["activity"].value

        # Sport-specific data enums
        sport = data.get("sport_specific_data")
        if sport:
            for field_name in ("sport", "activity_type", "intensity"):
                if field_name in sport and hasattr(sport[field_name], "value"):
                    sport[field_name] = sport[field_name].value
            for drill in sport.get("drills", []):
                if "intensity" in drill and hasattr(drill["intensity"], "value"):
                    drill["intensity"] = drill["intensity"].value

        # Mobility data enums
        mobility = data.get("mobility_data")
        if mobility:
            if "activity_type" in mobility and hasattr(mobility["activity_type"], "value"):
                mobility["activity_type"] = mobility["activity_type"].value
            for area in mobility.get("focus_areas", []):
                if "activity_type" in area and hasattr(area["activity_type"], "value"):
                    area["activity_type"] = area["activity_type"].value

        return data


# ===========================================================================
# Memory — templates
# ===========================================================================


class TemplateStatus(str, Enum):
    """Lifecycle status of a training template."""

    ESTABLISHED = "established"
    EMERGING = "emerging"
    FADING = "fading"


class TemplateExercise(BaseModel):
    """An exercise within a workout template (for 'log my usual' flows)."""

    exercise_name: str
    typical_sets: Optional[int] = None
    typical_reps: Optional[int] = None
    typical_weight_kg: Optional[float] = None
    equipment: Optional[Equipment] = None


class DayWorkoutTemplate(BaseModel):
    """A recurring workout template for a specific day of the week."""

    name: Optional[str] = None
    training_type: Optional[TrainingType] = None
    muscle_groups: List[str] = Field(default_factory=list)
    exercises: List[TemplateExercise] = Field(default_factory=list)
    typical_time_of_day: Optional[str] = None
    typical_duration_minutes: Optional[int] = None
    typical_rpe: Optional[float] = None
    last_done: Optional[datetime] = None
    frequency_14d: Optional[int] = None
    status: Optional[TemplateStatus] = None


class TrainingTemplates(BaseModel):
    """Recurring workout templates keyed by day of week.

    Each day holds a list of templates to support multi-session days
    (e.g. morning lifting + evening cardio).
    """

    usual_split: Optional[str] = None
    monday: List[DayWorkoutTemplate] = Field(default_factory=list)
    tuesday: List[DayWorkoutTemplate] = Field(default_factory=list)
    wednesday: List[DayWorkoutTemplate] = Field(default_factory=list)
    thursday: List[DayWorkoutTemplate] = Field(default_factory=list)
    friday: List[DayWorkoutTemplate] = Field(default_factory=list)
    saturday: List[DayWorkoutTemplate] = Field(default_factory=list)
    sunday: List[DayWorkoutTemplate] = Field(default_factory=list)


# ===========================================================================
# Memory document
# ===========================================================================


class TrainingEventLLMResponse(BaseModel):
    """LLM extraction schema for training events.

    The schema is a discriminated union: ``training_type`` selects which
    of the four ``*_data`` sub-blocks is meaningful. The default of
    ``STRENGTH`` is kept for backward compatibility with older extraction
    runs, but a reconciling validator below auto-corrects the
    discriminator when the LLM emits a wrong type but populates the
    correct data block. This guarantees no regression: an event that
    would have stored today (mis-labelled) gets stored with the right
    label after reconciliation.
    """

    event_date: datetime
    training_type: TrainingType = TrainingType.STRENGTH
    training_name: Optional[str] = None
    description: Optional[str] = None
    duration_minutes: Optional[int] = None
    rpe: Optional[int] = None
    performance_quality: Optional[PerformanceQuality] = None
    feel: Optional[TrainingFeel] = None
    strength_data: Optional[StrengthData] = None
    cardio_data: Optional[CardioData] = None
    sport_specific_data: Optional[SportSpecificData] = None
    mobility_data: Optional[MobilityData] = None
    notes: Optional[str] = None

    @model_validator(mode="after")
    def _reconcile_training_type(self):
        """Auto-correct ``training_type`` when the LLM mis-labels.

        Behaviour:
        - Exactly one ``*_data`` block populated and it doesn't match the
          declared ``training_type`` → silently fix ``training_type`` to
          the matching value (most common LLM bug — defaults to STRENGTH
          but populates cardio_data).
        - Zero or multiple data blocks populated → leave the declared
          ``training_type`` untouched. Storage layer decides what to do
          with empty events; multi-block events shouldn't happen with
          the new prompt but if they do we trust the LLM's call.

        Never raises — reconciliation is best-effort and must not block
        an event from being stored. The goal is strict enhancement over
        today's behaviour where the silent default-to-STRENGTH would
        mis-categorise the event without recourse.
        """
        block_to_type = {
            TrainingType.STRENGTH: self.strength_data,
            TrainingType.CARDIO: self.cardio_data,
            TrainingType.SPORT_SPECIFIC: self.sport_specific_data,
            TrainingType.MOBILITY: self.mobility_data,
        }
        populated = [t for t, block in block_to_type.items() if block is not None]
        if len(populated) == 1 and self.training_type != populated[0]:
            # The LLM populated exactly one data block but tagged the
            # event with the wrong discriminator. Fix it.
            self.training_type = populated[0]
        return self


class PRRecord(BaseModel):
    """A single personal record for one exercise.

    Cached on TrainingMemory.pr_records keyed by normalized exercise name.
    Maintained by the post-conversation worker after every TrainingEvent
    create (and by the nightly job as a safety net). O(1) lookup for the
    PR Board + workout detail's PR-detection, instead of scanning every
    historical TrainingEvent.
    """

    exercise_name: str  # display form (preserves casing of first occurrence)
    weight_kg: float
    reps: int
    volume: float  # weight × reps
    estimated_1rm: Optional[float] = None  # Epley: weight × (1 + reps/30)
    achieved_at: datetime
    training_event_id: Optional[str] = None  # for drill-down


class StreakSnapshot(BaseModel):
    """Training streak tracking — consecutive days with at least one
    training session logged.

    Updated post-workout (cheap: compare event_date to last_session_date,
    either increment or reset) and by the nightly job as a safety net
    (handles missed-day rollovers).
    """

    current_streak: int = 0
    current_streak_start_date: Optional[datetime] = None
    longest_streak: int = 0
    longest_streak_start_date: Optional[datetime] = None
    longest_streak_end_date: Optional[datetime] = None
    last_session_date: Optional[datetime] = None


class TrainingBaselines(BaseModel):
    """Computed baselines for the training module — used across the
    analytics tab and workout detail view for 'vs your average' comparisons.
    """

    # Volume baselines
    weekly_volume_avg_kg: Optional[float] = None
    weekly_session_count_avg: Optional[float] = None

    # RPE baselines
    session_rpe_avg: Optional[float] = None

    # Per-exercise frequency — times per week averaged over last 28 days.
    # Keyed by normalized exercise name.
    exercise_frequency_per_week: Dict[str, float] = Field(default_factory=dict)

    last_computed: Optional[datetime] = None


class TrainingMemory(BaseModuleMemory):
    """Persistent memory document for the training module."""

    module: ModuleName = ModuleName.TRAINING
    templates: TrainingTemplates = Field(default_factory=TrainingTemplates)

    # Cached PR records — one entry per exercise the user has ever done.
    # Key: normalized exercise name (lowercase, stripped).
    pr_records: Dict[str, PRRecord] = Field(default_factory=dict)

    # Training streak tracking
    streak: StreakSnapshot = Field(default_factory=StreakSnapshot)

    # Pre-computed baselines for analytics
    baselines: TrainingBaselines = Field(default_factory=TrainingBaselines)