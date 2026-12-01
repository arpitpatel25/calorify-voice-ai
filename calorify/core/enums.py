"""
Enums for all string constants used across the CalorifyAI backend.

DB stores raw string values; application code always uses these enums.
Convert with `.value` when writing to DB, and `EnumClass(raw_string)`
when reading from DB.
"""

from __future__ import annotations

from enum import Enum


class ModuleName(str, Enum):
    """All trackable health modules in the system."""

    NUTRITION = "nutrition"
    SLEEP = "sleep"
    TRAINING = "training"
    SUPPLEMENTS = "supplements"
    CAFFEINE = "caffeine"
    ALCOHOL = "alcohol"
    COMPETITION = "competition"
    RECOVERY = "recovery"
    ENERGY = "energy"
    MENTAL_STATE = "mental_state"
    MENSTRUAL_CYCLE = "menstrual_cycle"
    ILLNESS = "illness"
    INJURY = "injury"
    CONTEXTUAL = "contextual"
    BODY_COMPOSITION = "body_composition"
    HUNGER_SATIETY = "hunger_satiety"


class EventSource(str, Enum):
    """How an event was originally logged."""

    VOICE_CONVERSATION = "voice_conversation"
    WORKOUT_MODE = "workout_mode"
    MANUAL = "manual"
    IMAGE = "image"
    TEXT = "text"
    # Caffeine/alcohol/supplement events created automatically as a
    # side effect of nutrition processing — see
    # nutrition/processor.py::_emit_derived_events. Lets us tell apart
    # "user logged a coffee directly via voice" from "user logged a
    # meal that contained coffee, and the LLM tagged it as caffeine".
    DERIVED_FROM_MEAL = "derived_from_meal"
    # Events created during voice onboarding from the user's recap of
    # their recent days.  These are intentionally sparse (no set/rep
    # detail, approximate sleep quality, etc.) because they're captured
    # conversationally, not logged in real time.  They exist to seed the
    # recovery engine and other workflows from day 1.
    ONBOARDING = "onboarding"


class EventStatus(str, Enum):
    """Processing status of an event in the post-processing pipeline."""

    UNPROCESSED = "unprocessed"
    PROCESSED = "processed"
    FAILED = "failed"


# ---------------------------------------------------------------------------
# Pattern enums (04_PATTERN_SCHEMAS.md)
# ---------------------------------------------------------------------------


class PatternType(str, Enum):
    """The four discoverable pattern types."""

    SIMPLE_DIRECT = "simple_direct"
    MULTI_DAY_SEQUENCE = "multi_day_sequence"
    CYCLICAL = "cyclical"
    LONG_TERM_TREND = "long_term_trend"


class PatternConfidence(str, Enum):
    """Confidence level of a discovered pattern."""

    OBSERVING = "observing"
    EMERGING = "emerging"
    CONFIRMED = "confirmed"


class PatternState(str, Enum):
    """Lifecycle state of a pattern."""

    ACTIVE = "active"
    DORMANT = "dormant"
    EXPIRED = "expired"


class InterventionType(str, Enum):
    """How a pattern should be surfaced to the user."""

    WARNING = "warning"
    SUGGESTION = "suggestion"
    ENCOURAGEMENT = "encouragement"
    INSIGHT = "insight"


class ImpactLevel(str, Enum):
    """How impactful a pattern is on the user's goals."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Actionability(str, Enum):
    """Whether the user can act on this pattern."""

    HIGHLY_ACTIONABLE = "highly_actionable"
    MODERATELY_ACTIONABLE = "moderately_actionable"
    AWARENESS_ONLY = "awareness_only"


class SurfaceTiming(str, Enum):
    """When to surface a pattern to the user."""

    TRIGGER_DETECTED = "trigger_detected"
    OUTCOME_WINDOW = "outcome_window"
    PATTERN_ACTIVE = "pattern_active"
    CHECK_IN = "check_in"


class SurfaceChannel(str, Enum):
    """Through which channel to surface a pattern."""

    VOICE_CALL = "voice_call"
    NOTIFICATION = "notification"
    BOTH = "both"


class SurfaceFrequency(str, Enum):
    """How often to surface a pattern."""

    EVERY_OCCURRENCE = "every_occurrence"
    ONCE_PER_PATTERN = "once_per_pattern"
    DAILY_MAX_ONCE = "daily_max_once"


# ---------------------------------------------------------------------------
# VoiceAIMemory enums (03_CORE_MEMORY_SCHEMA.md)
# ---------------------------------------------------------------------------


class Gender(str, Enum):
    """User gender options."""

    MALE = "male"
    FEMALE = "female"
    NON_BINARY = "non_binary"
    PREFER_NOT_TO_SAY = "prefer_not_to_say"


class DietaryType(str, Enum):
    """User dietary type."""

    OMNIVORE = "omnivore"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"
    PESCATARIAN = "pescatarian"
    KETO = "keto"
    PALEO = "paleo"
    OTHER = "other"


class EatingStyle(str, Enum):
    """User eating style."""

    STRUCTURED = "structured"
    INTUITIVE = "intuitive"
    FLEXIBLE = "flexible"


class TrainingEnvironment(str, Enum):
    """Where the user trains."""

    GYM = "gym"
    HOME = "home"
    OUTDOOR = "outdoor"
    MIXED = "mixed"


class WorkoutTimingPreference(str, Enum):
    """Preferred workout time of day."""

    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    FLEXIBLE = "flexible"


class TypicalSchedule(str, Enum):
    """User's typical daily schedule."""

    NINE_TO_FIVE = "9_to_5"
    SHIFT_WORK = "shift_work"
    FLEXIBLE = "flexible"
    STUDENT = "student"


class AlcoholFrequency(str, Enum):
    """How often the user drinks alcohol."""

    DAILY = "daily"
    WEEKENDS = "weekends"
    OCCASIONALLY = "occasionally"
    RARELY = "rarely"
    NEVER = "never"


class WorkType(str, Enum):
    """User's type of work."""

    OFFICE = "office"
    REMOTE = "remote"
    HYBRID = "hybrid"
    PHYSICAL_LABOR = "physical_labor"
    STUDENT = "student"


class TonePreference(str, Enum):
    """AI communication tone preference."""

    CASUAL = "casual"
    PROFESSIONAL = "professional"
    MOTIVATIONAL = "motivational"
    EMPATHETIC = "empathetic"


class DetailLevel(str, Enum):
    """Communication detail level preference."""

    BRIEF = "brief"
    MODERATE = "moderate"
    DETAILED = "detailed"


class PrimaryGoal(str, Enum):
    """User's primary health/fitness goal."""

    LOSE_WEIGHT = "lose_weight"
    GAIN_MUSCLE = "gain_muscle"
    IMPROVE_PERFORMANCE = "improve_performance"
    GENERAL_HEALTH = "general_health"
    BODY_RECOMPOSITION = "body_recomposition"


class GoalStatus(str, Enum):
    """Status of a specific user goal."""

    ACTIVE = "active"
    ACHIEVED = "achieved"
    ABANDONED = "abandoned"
    PAUSED = "paused"


class MentionCategory(str, Enum):
    """Category of a recent user mention."""

    TRAVEL = "travel"
    EXPERIMENT = "experiment"
    LIFE_EVENT = "life_event"
    SCHEDULE_CHANGE = "schedule_change"
    INJURY_UPDATE = "injury_update"
    OTHER = "other"


class MentionStatus(str, Enum):
    """Status of a recent mention."""

    ACTIVE = "active"
    EXPIRED = "expired"
    CONVERTED = "converted"
