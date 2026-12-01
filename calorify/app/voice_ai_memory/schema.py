"""
VoiceAIMemory schema — Pydantic models for the ``VoiceAIMemory`` MongoDB collection.

Follows the specification in ``03_CORE_MEMORY_SCHEMA.md`` exactly.

The VoiceAIMemory collection stores one document per user — the central
memory hub containing user profile, preferences, goals, recent mentions,
references to all 15 module memories, onboarding status, and metadata.

Collection name: ``VoiceAIMemory``
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self

from calorify.core.enums import (
    AlcoholFrequency,
    DetailLevel,
    DietaryType,
    EatingStyle,
    Gender,
    GoalStatus,
    MentionStatus,
    PrimaryGoal,
    TonePreference,
    TrainingEnvironment,
    TypicalSchedule,
    WorkoutTimingPreference,
    WorkType,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# User Profile
# ---------------------------------------------------------------------------


class UserProfile(BaseModel):
    """User demographic and identity information."""

    gender: Optional[Gender] = None
    age: Optional[int] = None
    location: Optional[str] = None
    timezone: Optional[str] = None
    occupation: Optional[str] = None


# ---------------------------------------------------------------------------
# Preferences sub-models
# ---------------------------------------------------------------------------


class DietaryPreferences(BaseModel):
    """User-declared dietary preferences."""

    type: Optional[DietaryType] = None
    restrictions: list[str] = Field(default_factory=list)
    food_preferences: list[str] = Field(default_factory=list)
    eating_style: Optional[EatingStyle] = None


class TrainingPreferences(BaseModel):
    """User-declared training preferences."""

    training_modality: list[str] = Field(default_factory=list)
    environment: Optional[TrainingEnvironment] = None
    training_partner: Optional[str] = None


class LifestylePreferences(BaseModel):
    """User-declared lifestyle preferences."""

    workout_timing_preference: Optional[WorkoutTimingPreference] = None
    sleep_routine_preference: list[str] = Field(default_factory=list)
    typical_schedule: Optional[TypicalSchedule] = None


class AlcoholPreferences(BaseModel):
    """User-declared alcohol habits."""

    drinks_alcohol: Optional[bool] = None
    preferred_drinks: list[str] = Field(default_factory=list)
    typical_frequency: Optional[AlcoholFrequency] = None
    typical_amount: Optional[str] = None


class ContextualPreferences(BaseModel):
    """User-declared work and contextual info."""

    work_type: Optional[WorkType] = None
    stress_management_methods: list[str] = Field(default_factory=list)


class CommunicationPreferences(BaseModel):
    """User-declared communication preferences with the AI."""

    preferred_name: Optional[str] = None
    tone_preference: Optional[TonePreference] = None
    detail_level: Optional[DetailLevel] = None
    asks_follow_up_questions: Optional[bool] = None


class Preferences(BaseModel):
    """All user-declared preferences (6 sub-sections)."""

    dietary: DietaryPreferences = Field(default_factory=DietaryPreferences)
    training: TrainingPreferences = Field(default_factory=TrainingPreferences)
    lifestyle: LifestylePreferences = Field(default_factory=LifestylePreferences)
    alcohol: AlcoholPreferences = Field(default_factory=AlcoholPreferences)
    contextual: ContextualPreferences = Field(default_factory=ContextualPreferences)
    communication: CommunicationPreferences = Field(default_factory=CommunicationPreferences)


# ---------------------------------------------------------------------------
# Goals
# ---------------------------------------------------------------------------


class SpecificGoal(BaseModel):
    """A single specific user goal tied to a module."""

    goal_id: Optional[str] = None
    module: Optional[str] = None
    goal_description: str = ""
    target_value: Optional[float] = None
    target_date: Optional[datetime] = None
    status: GoalStatus = GoalStatus.ACTIVE
    created_at: datetime = Field(default_factory=_utcnow)


class Goals(BaseModel):
    """User goals — primary and module-specific."""

    primary_goal: Optional[PrimaryGoal] = None
    specific_goals: list[SpecificGoal] = Field(default_factory=list)
    current_focus: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Recent Mentions (conversational memory)
# ---------------------------------------------------------------------------


class ExtractedInfo(BaseModel):
    """What changed in a recent mention."""

    old_value: Optional[str] = None
    new_value: Optional[str] = None


class RecentMention(BaseModel):
    """A short-term conversational memory item — auto-expires after 30 days."""

    mention_id: Optional[str] = None
    mention: str = ""
    # Accept any string — the memory update LLM writes free-form
    # categories (e.g. "injury", "sleep", "concern") that may not
    # match the MentionCategory enum.  A strict enum here crashes
    # VoiceAIMemory loading and breaks all conversations for the user.
    category: Optional[str] = None
    related_module: Optional[str] = None
    actionable: bool = False
    extracted_info: ExtractedInfo = Field(default_factory=ExtractedInfo)
    first_mentioned: datetime = Field(default_factory=_utcnow)
    last_mentioned: datetime = Field(default_factory=_utcnow)
    mention_count: int = 1
    expires_at: Optional[datetime] = None
    status: MentionStatus = MentionStatus.ACTIVE
    converted_to_preference: bool = False
    converted_date: Optional[datetime] = None
    last_validated: Optional[datetime] = None


# ---------------------------------------------------------------------------
# Module Memory References
# ---------------------------------------------------------------------------


class ModuleMemoryRefs(BaseModel):
    """ObjectId references to the 15 module-specific memory documents."""

    nutrition_memory_id: Optional[str] = None
    supplements_memory_id: Optional[str] = None
    caffeine_memory_id: Optional[str] = None
    alcohol_memory_id: Optional[str] = None
    training_memory_id: Optional[str] = None
    competition_memory_id: Optional[str] = None
    sleep_memory_id: Optional[str] = None
    recovery_memory_id: Optional[str] = None
    energy_memory_id: Optional[str] = None
    mental_memory_id: Optional[str] = None
    menstrual_memory_id: Optional[str] = None
    illness_memory_id: Optional[str] = None
    contextual_memory_id: Optional[str] = None
    hunger_satiety_memory_id: Optional[str] = None
    body_composition_memory_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Onboarding
# ---------------------------------------------------------------------------


class InitialDataCollected(BaseModel):
    """Which onboarding data points have been collected."""

    gender: bool = False
    goals: bool = False
    dietary_preferences: bool = False
    training_background: bool = False
    sleep_habits: bool = False
    menstrual_cycle_info: bool = False


class Onboarding(BaseModel):
    """Onboarding status for a user."""

    completed: bool = False
    completed_at: Optional[datetime] = None
    initial_data_collected: InitialDataCollected = Field(default_factory=InitialDataCollected)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


class MemoryMetadata(BaseModel):
    """Document-level metadata for the VoiceAIMemory doc."""

    created_at: datetime = Field(default_factory=_utcnow)
    last_updated: datetime = Field(default_factory=_utcnow)
    last_conversation: Optional[datetime] = None
    last_pattern_detection_run: Optional[datetime] = None
    last_memory_update_run: Optional[datetime] = None
    memory_version: int = 1
    total_conversations: int = 0
    total_events_logged: int = 0


# ---------------------------------------------------------------------------
# Main VoiceAIMemory document
# ---------------------------------------------------------------------------


class VoiceAIMemory(BaseModel):
    """Central memory hub — one document per user in the ``VoiceAIMemory`` collection.

    This model follows ``03_CORE_MEMORY_SCHEMA.md`` exactly.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    # Core identification
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # User profile
    user_profile: UserProfile = Field(default_factory=UserProfile)

    # Preferences
    preferences: Preferences = Field(default_factory=Preferences)

    # Goals
    goals: Goals = Field(default_factory=Goals)

    # Recent mentions (conversational memory)
    recent_mentions: list[RecentMention] = Field(default_factory=list)

    # Module memory references
    module_memory: ModuleMemoryRefs = Field(default_factory=ModuleMemoryRefs)

    # Onboarding
    onboarding: Onboarding = Field(default_factory=Onboarding)

    # Metadata
    metadata: MemoryMetadata = Field(default_factory=MemoryMetadata)

    # ------------------------------------------------------------------
    # MongoDB serialisation (follows Pattern / BaseEvent conventions)
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict."""
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        # Enums → raw strings for storage
        _serialise_enums(data)

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct from a raw MongoDB document.

        Sanitises known-bad shapes before validation so that historical
        corruption from the Flow-4 memory-update pipeline (which used to
        $set arbitrary strings into typed fields) doesn't break reads.
        New corruption is prevented at the write path in memory_update.py;
        this sanitiser handles existing bad docs so reads never raise.
        """
        if doc is None:
            raise ValueError("Cannot construct VoiceAIMemory from None document")

        data = dict(doc)

        # ObjectId → str
        if "_id" in data:
            data["_id"] = str(data["_id"])
        if "user_id" in data and isinstance(data["user_id"], ObjectId):
            data["user_id"] = str(data["user_id"])

        # Convert module_memory ObjectId refs to str
        mm = data.get("module_memory")
        if isinstance(mm, dict):
            for key, val in mm.items():
                if isinstance(val, ObjectId):
                    mm[key] = str(val)

        # Sanitise known-bad shapes from historical corruption.
        _sanitise_legacy_corruption(data)

        return cls.model_validate(data)


def _serialise_enums(data: dict[str, Any]) -> None:
    """Recursively convert any Enum values to their .value strings."""
    for key, value in data.items():
        if hasattr(value, "value") and isinstance(value, str):
            data[key] = value.value  # type: ignore[assignment]
        elif isinstance(value, dict):
            _serialise_enums(value)
        elif isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, dict):
                    _serialise_enums(item)
                elif hasattr(item, "value") and isinstance(item, str):
                    value[i] = item.value


def _sanitise_legacy_corruption(data: dict[str, Any]) -> None:
    """Coerce legacy-bad shapes back into schema-valid form, in-place.

    Historical bug: the Flow-4 memory-update pipeline (core_memory_update)
    let the LLM write any `new_value: str` into any dot-path on
    VoiceAIMemory, including list/enum/bool/int fields, via a blind
    Mongo `$set`. Over time this corrupted stored documents so that
    reads via ``model_validate`` raised ``ValidationError``.

    This helper walks known-problematic paths and coerces them:
      * string that looks like a JSON list -> json.loads it
      * string for a list-typed field that isn't JSON -> wrap as [value]
      * string for an enum-typed field that isn't a valid member -> None
      * string for a bool-typed field -> None (safer than guessing)

    We only touch fields we know are typed. Anything unrecognised is
    left alone — pydantic will still validate it. The goal is to stop
    known-bad doc shapes from raising, not to rewrite everything.
    """
    prefs = data.get("preferences")
    if not isinstance(prefs, dict):
        return

    # --- preferences.lifestyle ---
    lifestyle = prefs.get("lifestyle")
    if isinstance(lifestyle, dict):
        _coerce_to_list_of_str(lifestyle, "sleep_routine_preference")
        _coerce_to_enum_or_none(
            lifestyle,
            "typical_schedule",
            valid={"9_to_5", "shift_work", "flexible", "student"},
        )
        _coerce_to_enum_or_none(
            lifestyle,
            "workout_timing_preference",
            valid={"morning", "afternoon", "evening", "flexible"},
        )

    # --- preferences.dietary ---
    dietary = prefs.get("dietary")
    if isinstance(dietary, dict):
        _coerce_to_list_of_str(dietary, "restrictions")
        _coerce_to_list_of_str(dietary, "food_preferences")
        _coerce_to_enum_or_none(
            dietary,
            "type",
            valid={
                "vegetarian", "vegan", "pescatarian", "omnivore",
                "keto", "paleo", "mediterranean", "other",
            },
        )
        _coerce_to_enum_or_none(
            dietary,
            "eating_style",
            valid={"flexible", "strict", "intuitive", "scheduled"},
        )

    # --- preferences.training ---
    training = prefs.get("training")
    if isinstance(training, dict):
        _coerce_to_list_of_str(training, "training_modality")
        _coerce_to_enum_or_none(
            training,
            "environment",
            valid={"gym", "home", "outdoors", "mixed"},
        )

    # --- preferences.alcohol ---
    alcohol = prefs.get("alcohol")
    if isinstance(alcohol, dict):
        _coerce_to_list_of_str(alcohol, "preferred_drinks")
        _coerce_to_enum_or_none(
            alcohol,
            "typical_frequency",
            valid={"daily", "weekends", "occasionally", "rarely", "never"},
        )
        # drinks_alcohol: bool field — drop garbage strings
        v = alcohol.get("drinks_alcohol")
        if v is not None and not isinstance(v, bool):
            alcohol["drinks_alcohol"] = None

    # --- preferences.contextual ---
    contextual = prefs.get("contextual")
    if isinstance(contextual, dict):
        _coerce_to_list_of_str(contextual, "stress_management_methods")

    # --- preferences.communication ---
    comm = prefs.get("communication")
    if isinstance(comm, dict):
        v = comm.get("asks_follow_up_questions")
        if v is not None and not isinstance(v, bool):
            comm["asks_follow_up_questions"] = None


def _coerce_to_list_of_str(d: dict[str, Any], key: str) -> None:
    """If d[key] is a string that should be list[str], coerce it in place."""
    if key not in d:
        return
    v = d[key]
    if isinstance(v, list):
        return  # already correct
    if v is None:
        return
    if isinstance(v, str):
        # Try JSON decode first — the common corruption is a json.dumps'd list
        stripped = v.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                import json
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    d[key] = [str(item) for item in parsed]
                    return
            except (ValueError, TypeError):
                pass
        # Fallback — wrap single string as a one-element list
        d[key] = [v]
        return
    # Unknown shape — clear it rather than letting pydantic raise
    d[key] = []


def _coerce_to_enum_or_none(
    d: dict[str, Any], key: str, valid: set[str],
) -> None:
    """If d[key] is not a valid enum member, set it to None."""
    if key not in d:
        return
    v = d[key]
    if v is None:
        return
    if isinstance(v, str) and v in valid:
        return
    # Anything else — coerce to None
    d[key] = None
