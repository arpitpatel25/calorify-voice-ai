"""
Conversation schema — Pydantic models for the ``Conversation`` MongoDB collection.

Follows the specification in ``16_CONVERSATION_SCHEMA.md`` exactly.

Each document represents one voice conversation (standard or workout) between
a user and the CalorifyAI voice AI.  Stores conversation metadata, transcript,
pre-conversation context snapshot, and post-conversation processing results.

Collection name: ``Conversation``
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


class ConversationStatus(str, Enum):
    """Lifecycle status of a conversation."""

    ACTIVE = "active"
    COMPLETED = "completed"
    ABANDONED = "abandoned"
    ERROR = "error"


class ConversationChannel(str, Enum):
    """Channel through which the conversation occurred."""

    VOICE_CALL = "voice_call"
    WORKOUT_SESSION = "workout_session"


class ConversationMode(str, Enum):
    """Mode of the conversation."""

    STANDARD = "standard"
    WORKOUT = "workout"
    ONBOARDING = "onboarding"


class PostProcessingStatus(str, Enum):
    """Status of a post-conversation processing step."""

    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class WorkoutPhase(str, Enum):
    """Phase of a workout mode conversation."""

    PRE_WORKOUT = "pre_workout"
    AMBIENT = "ambient"
    ENDING = "ending"


class WorkoutMode(str, Enum):
    """Whether the user is in ambient (self-directed) or assist (guided) mode."""

    AMBIENT = "ambient"
    ASSIST = "assist"


class ExerciseStatus(str, Enum):
    """Status of an exercise within a workout block."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class BlockStatus(str, Enum):
    """Status of a workout block."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"


class WorkoutEndTrigger(str, Enum):
    """How a workout session ended."""

    VOICE_COMMAND = "voice_command"
    APP_BUTTON = "app_button"
    INACTIVITY = "inactivity"
    ERROR = "error"


# ---------------------------------------------------------------------------
# Workout state sub-models
# ---------------------------------------------------------------------------


class LiveEntry(BaseModel):
    """A single logged entry during a workout (set, interval, rep, lap, etc.).

    Each entry represents one discrete data point the user reports during an
    exercise.  The granularity depends on the sport:

    - Strength: 1 entry = 1 set  (e.g. "8 reps at 80kg")
    - Sprint:   1 entry = 1 rep/run  (e.g. "2.56 seconds")
    - Swimming: 1 entry = 1 interval  (e.g. "200m in 3:00")
    - Running:  1 entry = 1 check-in or segment  (e.g. "5km at 4:30/km")
    - Timed hold: 1 entry = 1 attempt  (e.g. "65 second plank")

    Entry position in the ``LiveExercise.entries`` list gives the implicit
    set/rep number (index 0 = first, index 1 = second, etc.).

    All fields are optional because no single sport uses every dimension.
    ``detail`` captures anything that doesn't fit the structured fields
    (drop-set segments, splits within a rep, technique notes, etc.).
    Post-conversation processing extracts the authoritative ``TrainingEvent``
    from the full transcript; these fields exist to help the AI reason
    accurately during the live session.
    """

    detail: Optional[str] = None  # free-text — raw user utterance or overflow

    # Universal training dimensions
    reps: Optional[int] = None                     # rep count for this set
    weight: Optional[str] = None                   # "80kg", "bodyweight", "light band"
    duration_seconds: Optional[float] = None       # seconds (centisecond precision for sprints)
    distance: Optional[str] = None                 # "400m", "5km", "30m"
    pace: Optional[str] = None                     # "4:30/km", "0:38/50m"

    # Physiological / output metrics
    heart_rate: Optional[int] = None               # bpm
    power_watts: Optional[int] = None              # watts (cycling, rowing, etc.)
    cadence: Optional[int] = None                  # rpm or spm

    # Effort
    rpe: Optional[float] = Field(default=None, ge=1, le=10)  # float for half-values (7.5, 9.5)

    timestamp: datetime = Field(default_factory=_utcnow)


class LiveExercise(BaseModel):
    """An exercise or activity recorded during a workout.

    Covers any training type — strength ("Bench Press"), swimming ("Butterfly"),
    running ("Tempo Run"), drills ("Ladder Drill"), etc.  The ``name`` is
    free-text as the user states it.  Each exercise holds an append-only list
    of entries (sets, intervals, rounds, laps — whatever applies).

    In assist mode, ``routine_step_id`` links back to the routine template.
    ``is_planned`` is False for exercises the user added on the fly outside
    the routine.  ``skipped`` is True if the user skipped this exercise.
    ``superset_group`` links two exercises that are performed back to back
    with no rest — exercises sharing the same group label are a superset pair.
    """

    name: str
    started_at: datetime = Field(default_factory=_utcnow)
    entries: list[LiveEntry] = Field(default_factory=list)
    notes: Optional[str] = None              # exercise-level observations ("shoulder pain throughout")
    status: ExerciseStatus = ExerciseStatus.PENDING  # pending → in_progress → completed/skipped

    # Assist mode fields
    routine_step_id: Optional[str] = None   # links to routine template step
    is_planned: bool = True                  # False = user added on the fly
    skipped: bool = False                    # True = user skipped this exercise (kept for backward compat)
    superset_group: Optional[str] = None     # e.g. "A" — links superset pairs
    target_description: Optional[str] = None  # "4 sets of 8 at 80kg, rest 90s"


class LiveBlock(BaseModel):
    """A block within a workout session (e.g. Warm-up, Main Workout, Cooldown).

    In ambient mode there is a single block named "Session".
    In assist mode blocks come from the routine template.
    """

    name: str                                        # "Warm-up", "Main Workout", etc.
    status: BlockStatus = BlockStatus.PENDING
    exercises: list[LiveExercise] = Field(default_factory=list)


class TimerState(BaseModel):
    """State of an active countdown rest timer."""

    seconds: int
    started_at: datetime = Field(default_factory=_utcnow)
    warning_sent: bool = False


class ActivityTimerState(BaseModel):
    """State of an active activity timer (a stopwatch tied to a named
    duration-based activity like plank, wall sit, treadmill walk).

    Replaces the legacy ``StopwatchState``. Adds ``activity_id`` so UI
    events can correlate started → stopped, and ``activity_name`` so
    the engine can announce the duration when the timer stops.
    """

    activity_id: str
    activity_name: str
    started_at: datetime = Field(default_factory=_utcnow)


class ToolExecution(BaseModel):
    """Record of a single tool invocation during the workout.

    Stored for debugging and analytics — lets us verify tool accuracy
    against the transcript in post-processing.
    """

    tool_name: str
    params: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=_utcnow)


class TimestampedNote(BaseModel):
    """A timestamped free-text note — used for plans and user instructions.

    Stored as a list so mid-session changes are preserved, not overwritten.
    The LLM reads the latest entry for current context, but the full list
    is available for post-session analysis.
    """

    text: str
    timestamp: datetime = Field(default_factory=_utcnow)


class WorkoutState(BaseModel):
    """Live workout state — populated only when ``mode == WORKOUT``.

    This is the best-effort live view of the workout maintained by tool
    calls during the session.  Post-conversation processing extracts the
    authoritative ``TrainingEvent`` from the full transcript; this state
    exists to serve the active conversation (prompt injection, counters,
    recall) and is archived for analytics/debugging afterward.
    """

    # Session context
    phase: WorkoutPhase = WorkoutPhase.PRE_WORKOUT
    workout_mode: WorkoutMode = WorkoutMode.AMBIENT
    training_type_hint: Optional[str] = None  # from Twilio customParameters

    # Assist mode — routine reference and current position
    routine_id: Optional[str] = None           # which routine is being followed
    current_block_index: int = 0               # which block we are in
    current_exercise_index: int = 0            # which exercise within the block

    # Exercise tracking — structured as blocks containing exercises
    # Ambient mode: single block named "Session", exercises appended as user speaks
    # Assist mode: blocks come from routine, exercises mapped to routine steps
    blocks: list[LiveBlock] = Field(default_factory=list)
    current_exercise: Optional[str] = None

    # Live counters (updated by tool executor after each log_entry/log_exercise_start)
    total_entries: int = 0
    total_exercises: int = 0

    # User's stated plans (append-only — user may revise mid-workout)
    plans: list[TimestampedNote] = Field(default_factory=list)

    # User behavior instructions (append-only — "keep quiet", "you can talk now")
    instructions: list[TimestampedNote] = Field(default_factory=list)

    # RPE prompting state
    rpe_education_done: bool = False
    rpe_nudge_count: int = 0

    # Active rest countdown (ephemeral — meaningful only during live session)
    active_timer: Optional[TimerState] = None

    # Active activity (stopwatch) timer for duration-based exercises.
    # Replaces the legacy active_stopwatch.
    active_activity_timer: Optional[ActivityTimerState] = None

    # Session-wide auto-rest preference in seconds. None = not set.
    # Set via voice ("rest 90 seconds between sets"). Disabled by setting
    # to 0 from the state updater output (engine clears the field on 0).
    auto_rest_seconds: Optional[int] = None

    # Tool execution log (append-only — every tool call with params and results)
    tool_log: list[ToolExecution] = Field(default_factory=list)

    # Session end metadata (populated when session ends)
    end_trigger: Optional[WorkoutEndTrigger] = None

    # ------------------------------------------------------------------
    # Auto-init: ensure ambient mode always has a default block
    # ------------------------------------------------------------------

    def model_post_init(self, __context: Any) -> None:
        if self.workout_mode == WorkoutMode.AMBIENT and not self.blocks:
            self.blocks.append(LiveBlock(name="Session", status=BlockStatus.IN_PROGRESS))

    # ------------------------------------------------------------------
    # Helper properties
    # ------------------------------------------------------------------

    @property
    def active_block(self) -> Optional[LiveBlock]:
        """The block currently being worked on."""
        if not self.blocks or self.current_block_index >= len(self.blocks):
            return None
        return self.blocks[self.current_block_index]

    @property
    def exercises(self) -> list[LiveExercise]:
        """Exercises in the active block.

        Backward-compatible with the old flat ``exercises`` field.
        Tool handlers that write (log_exercise_start, log_entry, correct_entry)
        use this so mutations go to the correct block.  Returns a reference to
        the actual list, so ``workout_state.exercises.append(...)`` works.
        """
        block = self.active_block
        if block is None:
            return []
        return block.exercises

    @property
    def all_exercises(self) -> list[LiveExercise]:
        """All exercises across all blocks (read-only flattened view).

        Used by display/summary code (prompt_builder, recall_session,
        terminal_app) that needs the full session picture.
        """
        return [ex for block in self.blocks for ex in block.exercises]


# ---------------------------------------------------------------------------
# Transcript sub-models
# ---------------------------------------------------------------------------


class SpeechChunk(BaseModel):
    """One turn in the conversation (user or AI speaking).

    For user turns, ``classification`` records what the system decided about
    this utterance (e.g. "silent_log", "needs_llm", "ignore").  AI turns
    have ``classification`` set to None.  Ignored utterances are still stored
    so the full audio record is preserved, but context-window logic should
    skip them when building LLM message history.
    """

    sequence_number: int
    speaker: str  # "user" | "ai"
    text: str
    timestamp: datetime = Field(default_factory=_utcnow)
    duration_seconds: Optional[float] = None
    classification: Optional[str] = None  # "silent_log" | "needs_llm" | "fixed_response" | "ignore" | None for AI turns


class Transcript(BaseModel):
    """Full conversation transcript with structured chunks."""

    full_text: str = ""
    speech_chunks: list[SpeechChunk] = Field(default_factory=list)
    total_chunks: int = 0
    total_audio_seconds: Optional[float] = None


# ---------------------------------------------------------------------------
# Pre-conversation context sub-models
# ---------------------------------------------------------------------------


class PreConversationQuestion(BaseModel):
    """A question from the pre-conversation context, with post-conversation tracking."""

    question_text: str
    priority: int
    related_module: Optional[str] = None
    related_pattern_id: Optional[str] = None
    was_asked: bool = False
    user_answered: bool = False


class OnTheFlyInsight(BaseModel):
    """An on-the-fly insight detected before conversation."""

    type: str  # "late_caffeine" | "training_gap" | etc.
    detail: str


class PreConversationSnapshot(BaseModel):
    """Snapshot of the pre-conversation context at conversation start."""

    questions_generated: list[PreConversationQuestion] = Field(default_factory=list)
    conversation_opener: Optional[str] = None
    tone_guidance: Optional[str] = None
    topics_to_avoid: list[str] = Field(default_factory=list)
    active_pattern_ids: list[str] = Field(default_factory=list)
    on_the_fly_insights: list[OnTheFlyInsight] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Post-conversation result sub-models
# ---------------------------------------------------------------------------


class EventStorageResult(BaseModel):
    """Results from Flow 06: Post-Conversation Event Storage."""

    status: PostProcessingStatus = PostProcessingStatus.PENDING
    completed_at: Optional[datetime] = None
    events_extracted: int = 0
    events_stored: int = 0
    event_ids: list[str] = Field(default_factory=list)
    modules_with_events: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class PatternActivationResult(BaseModel):
    """Results from Flow 07: Post-Conversation Pattern Activation."""

    status: PostProcessingStatus = PostProcessingStatus.PENDING
    completed_at: Optional[datetime] = None
    patterns_checked: int = 0
    patterns_triggered: int = 0
    triggered_pattern_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class PatternReaction(BaseModel):
    """How a user reacted to a surfaced pattern."""

    pattern_id: str
    reaction: str  # "acknowledged" | "dismissed" | "acted_on" | "asked_followup"
    guidance_surfaced: str = ""


class PatternUpdateResult(BaseModel):
    """Results from Flow 08: Post-Conversation Pattern Update."""

    status: PostProcessingStatus = PostProcessingStatus.PENDING
    completed_at: Optional[datetime] = None
    patterns_surfaced: int = 0
    user_reactions: list[PatternReaction] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class MemoryUpdateResult(BaseModel):
    """Results from Flow 09: Post-Conversation Memory Update."""

    status: PostProcessingStatus = PostProcessingStatus.PENDING
    completed_at: Optional[datetime] = None
    modules_updated: list[str] = Field(default_factory=list)
    new_mentions_extracted: int = 0
    preferences_changed: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class PostConversationResults(BaseModel):
    """Aggregated results from all 4 post-conversation processing flows."""

    event_storage: EventStorageResult = Field(default_factory=EventStorageResult)
    pattern_activation: PatternActivationResult = Field(
        default_factory=PatternActivationResult
    )
    pattern_update: PatternUpdateResult = Field(default_factory=PatternUpdateResult)
    memory_update: MemoryUpdateResult = Field(default_factory=MemoryUpdateResult)


# ---------------------------------------------------------------------------
# Conversation metrics
# ---------------------------------------------------------------------------


class ConversationMetrics(BaseModel):
    """High-level metrics about the conversation."""

    user_messages_count: int = 0
    ai_messages_count: int = 0
    questions_asked: int = 0
    questions_answered: int = 0
    topics_discussed: list[str] = Field(default_factory=list)
    user_initiated_topics: list[str] = Field(default_factory=list)
    denied_modules: list[str] = Field(default_factory=list)


class PerformanceSummary(BaseModel):
    """Post-workout performance summary generated by LLM.

    Captures what happened, how it compared to the user's usual,
    and what contextual factors influenced the session. Consumed by
    the recovery engine, workout view, and pattern engine.
    """

    summary: str = ""
    session_quality: Optional[str] = None  # strong / normal / below_normal / intentional_light
    volume_vs_baseline: Optional[str] = None
    key_observation: Optional[str] = None
    limiting_factors: list[str] = Field(default_factory=list)
    was_intentional_light: bool = False
    generated_at: Optional[datetime] = None


# ---------------------------------------------------------------------------
# UI Summary (post-conversation overlay widget)
# ---------------------------------------------------------------------------


class ConversationSummaryItem(BaseModel):
    """One line item in the post-conversation summary overlay."""

    module: str  # "sleep", "nutrition", "training", "supplements", etc.
    text: str  # "7 hours sleep (1 AM - 8 AM)"
    event_id: Optional[str] = None  # For navigation to event detail


class ConversationSummary(BaseModel):
    """UI-targeted summary for the post-conversation overlay widget.

    Generated at the end of the post-conversation pipeline from extracted
    events. Quick call shows module-by-module items. Workout mode adds
    a workout headline and conversation_id for navigation to workout detail.
    """

    mode: str  # "standard", "workout", "onboarding"

    # Module-by-module items (all modes)
    items: list[ConversationSummaryItem] = Field(default_factory=list)

    # Workout-specific (only when mode == "workout")
    workout_headline: Optional[str] = None  # "Leg Day — 5 exercises, 18 sets, 45 min"

    # Quick stats
    events_logged: int = 0
    modules_involved: list[str] = Field(default_factory=list)

    generated_at: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# Main Conversation document
# ---------------------------------------------------------------------------


class Conversation(BaseModel):
    """A voice conversation record stored in the ``Conversation`` collection.

    This model follows ``16_CONVERSATION_SCHEMA.md`` exactly.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    # Core identification
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # Conversation metadata
    status: ConversationStatus = ConversationStatus.ACTIVE
    channel: ConversationChannel = ConversationChannel.VOICE_CALL
    mode: ConversationMode = ConversationMode.STANDARD
    started_at: datetime = Field(default_factory=_utcnow)
    ended_at: Optional[datetime] = None
    duration_minutes: Optional[float] = None
    user_timezone: Optional[str] = None

    # Transcript
    transcript: Transcript = Field(default_factory=Transcript)

    # Pre-conversation context snapshot
    pre_conversation_context: PreConversationSnapshot = Field(
        default_factory=PreConversationSnapshot
    )

    # Post-conversation processing results
    post_conversation: PostConversationResults = Field(
        default_factory=PostConversationResults
    )

    # Conversation metrics
    metrics: ConversationMetrics = Field(default_factory=ConversationMetrics)

    # Workout state (populated only when mode == WORKOUT, None for standard)
    workout_state: Optional[WorkoutState] = None

    # Performance summary (generated post-workout by LLM)
    performance_summary: Optional[PerformanceSummary] = None

    # Post-conversation processing lifecycle
    processing_status: str = "pending"  # "pending" | "processing" | "completed" | "failed"
    processing_completed_at: Optional[datetime] = None

    # UI summary (generated at end of pipeline for overlay widget)
    ui_summary: Optional[ConversationSummary] = None

    # Whether the user has seen/dismissed the summary overlay
    summary_reviewed: bool = False
    summary_reviewed_at: Optional[datetime] = None

    # Metadata
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    # ------------------------------------------------------------------
    # MongoDB serialisation
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict."""
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        # Enums → raw strings for storage
        data["status"] = self.status.value
        data["channel"] = self.channel.value
        data["mode"] = self.mode.value

        # Workout state enums
        ws = data.get("workout_state")
        if ws and isinstance(ws, dict):
            if "phase" in ws and hasattr(ws["phase"], "value"):
                ws["phase"] = ws["phase"].value
            if "workout_mode" in ws and hasattr(ws["workout_mode"], "value"):
                ws["workout_mode"] = ws["workout_mode"].value
            if "end_trigger" in ws and ws["end_trigger"] is not None:
                if hasattr(ws["end_trigger"], "value"):
                    ws["end_trigger"] = ws["end_trigger"].value

        # Nested enum serialisation
        _serialise_enums(data)

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct from a raw MongoDB document."""
        if doc is None:
            raise ValueError("Cannot construct Conversation from None document")

        data = dict(doc)

        # ObjectId → str
        if "_id" in data:
            data["_id"] = str(data["_id"])
        if "user_id" in data and isinstance(data["user_id"], ObjectId):
            data["user_id"] = str(data["user_id"])

        # Convert any ObjectId values in event_ids list
        post = data.get("post_conversation", {})
        es = post.get("event_storage", {}) if isinstance(post, dict) else {}
        if isinstance(es, dict) and "event_ids" in es:
            es["event_ids"] = [
                str(eid) if isinstance(eid, ObjectId) else eid
                for eid in es["event_ids"]
            ]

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
