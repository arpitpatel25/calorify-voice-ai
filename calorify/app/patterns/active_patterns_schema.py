"""
UserActivePatterns schema — per-user document tracking active pattern instances.

Each user has ONE document in the ``UserActivePatterns`` collection containing
an array of active pattern instances. Each instance represents a specific,
time-bound occurrence of a pattern being tracked.

This is separate from the ``Pattern`` collection which stores pattern
*definitions* (templates). This collection stores pattern *instances*
(specific occurrences being monitored).

Collection name: ``UserActivePatterns``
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


class ActivePatternStatus(str, Enum):
    """Status of a specific active pattern instance."""

    TRACKING = "tracking"      # Currently being monitored
    COMPLETED = "completed"    # Lifecycle finished (nightly job sets this)
    BROKEN = "broken"          # Sequence interrupted mid-way


class DayStatus(str, Enum):
    """Status of a single day within a pattern's tracking."""

    ON_TRACK = "on_track"      # Expected step/outcome happened
    DEVIATING = "deviating"    # Something diverged from expected
    UNKNOWN = "unknown"        # Not enough info to determine


class UserReactionType(str, Enum):
    """How the user reacted when a pattern was surfaced."""

    ACKNOWLEDGED = "acknowledged"
    DISMISSED = "dismissed"
    FOLLOWED_GUIDANCE = "followed_guidance"
    IGNORED = "ignored"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------


class DailyLogEntry(BaseModel):
    """One day's tracking data for an active pattern instance."""

    day_number: int
    calendar_date: datetime
    relevant_event_ids: list[str] = Field(default_factory=list)
    day_status: DayStatus = DayStatus.UNKNOWN
    notes: Optional[str] = None


class RelevanceWindow(BaseModel):
    """The time window over which a pattern instance is tracked."""

    start_date: datetime
    end_date: datetime
    total_days: int
    current_day: int = 1


class SequenceProgress(BaseModel):
    """Tracks progress through a multi-day sequence pattern."""

    steps_total: int = 0
    steps_completed: int = 0
    current_step: int = 1
    sequence_intact: bool = True
    deviation_reason: Optional[str] = None


class SurfacingHistoryEntry(BaseModel):
    """Record of when a pattern was surfaced to the user."""

    surfaced_at: datetime = Field(default_factory=_utcnow)
    text_surfaced: str
    guidance_type: Optional[str] = None   # "warning" | "suggestion" | "encouragement" | "insight"
    user_reaction: Optional[UserReactionType] = None
    guidance_followed: Optional[bool] = None
    conversation_id: Optional[str] = None


class ActivePatternInstance(BaseModel):
    """A single active pattern instance being tracked.

    Created when a pattern's trigger condition is met (Flow 2).
    Updated daily with new events (Flow 3).
    Completed or broken by nightly job or Flow 3.
    """

    # Pattern reference
    pattern_id: str               # Links to Pattern.pattern_id
    pattern_object_id: str        # Links to Pattern._id
    instance_id: str              # Unique: "{pattern_id}_{date_str}"

    # Trigger info
    triggered_at: datetime = Field(default_factory=_utcnow)
    triggering_events: list[str] = Field(default_factory=list)  # event _ids

    # Status
    status: ActivePatternStatus = ActivePatternStatus.TRACKING

    # Daily tracking
    daily_logs: list[DailyLogEntry] = Field(default_factory=list)
    relevance_window: Optional[RelevanceWindow] = None

    # Multi-day sequence progress (only for multi_day_sequence patterns)
    sequence_progress: Optional[SequenceProgress] = None

    # Outcome tracking
    outcome_status: str = "pending"   # "pending" | "occurred" | "not_occurred" | "unknown"
    outcome_events: list[str] = Field(default_factory=list)  # event _ids
    outcome_verified_at: Optional[datetime] = None

    # Surfacing
    surfacing_history: list[SurfacingHistoryEntry] = Field(default_factory=list)
    total_times_surfaced: int = 0
    user_followed_guidance: Optional[bool] = None

    # Completion
    completion_reason: Optional[str] = None  # "time_expired" | "outcome_occurred" | "sequence_broken" | "user_intervention"
    completed_at: Optional[datetime] = None

    # Validation
    contributes_to_validation: bool = True
    validation_result: str = "pending"  # "pending" | "confirmed" | "broken" | "inconclusive"

    # Timestamps
    created_at: datetime = Field(default_factory=_utcnow)
    last_updated: datetime = Field(default_factory=_utcnow)
    expires_at: Optional[datetime] = None


class ActivePatternsMetadata(BaseModel):
    """Metadata for the UserActivePatterns document."""

    total_active_patterns: int = 0
    last_updated: datetime = Field(default_factory=_utcnow)


# ---------------------------------------------------------------------------
# Main document
# ---------------------------------------------------------------------------


class UserActivePatterns(BaseModel):
    """Per-user document tracking all active pattern instances.

    One document per user in the ``UserActivePatterns`` collection.
    The ``active_patterns`` array holds all instances (tracking, completed, broken).
    Completed/broken instances are cleaned up by the nightly job after a TTL.

    Collection name: ``UserActivePatterns``
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    # Core
    id: Optional[str] = Field(default=None, alias="_id")
    user_id: str

    # Active pattern instances
    active_patterns: list[ActivePatternInstance] = Field(default_factory=list)

    # Metadata
    metadata: ActivePatternsMetadata = Field(default_factory=ActivePatternsMetadata)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def get_tracking_instances(self) -> list[ActivePatternInstance]:
        """Return only instances with status == tracking."""
        return [
            inst for inst in self.active_patterns
            if inst.status == ActivePatternStatus.TRACKING
        ]

    def has_tracking_instance(self, pattern_id: str) -> bool:
        """Check if a pattern already has a tracking instance."""
        return any(
            inst.pattern_id == pattern_id
            and inst.status == ActivePatternStatus.TRACKING
            for inst in self.active_patterns
        )

    # ------------------------------------------------------------------
    # MongoDB serialisation
    # ------------------------------------------------------------------

    def to_mongo(self) -> dict[str, Any]:
        """Convert to a MongoDB-ready dict."""
        data = self.model_dump(by_alias=False, exclude={"id"})

        if self.id is not None:
            data["_id"] = ObjectId(self.id)

        # Serialise enums recursively
        _serialise_enums(data)

        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Construct from a raw MongoDB document."""
        if doc is None:
            raise ValueError("Cannot construct UserActivePatterns from None")

        data = dict(doc)

        if "_id" in data:
            data["_id"] = str(data["_id"])
        if "user_id" in data and isinstance(data["user_id"], ObjectId):
            data["user_id"] = str(data["user_id"])

        return cls.model_validate(data)


def _serialise_enums(data: Any) -> None:
    """Recursively convert Enum values to their .value strings."""
    if isinstance(data, dict):
        for key, value in data.items():
            if hasattr(value, "value") and isinstance(value, (str, Enum)):
                data[key] = value.value if hasattr(value, "value") else value
            elif isinstance(value, (dict, list)):
                _serialise_enums(value)
    elif isinstance(data, list):
        for i, item in enumerate(data):
            if isinstance(item, dict):
                _serialise_enums(item)
            elif hasattr(item, "value") and isinstance(item, (str, Enum)):
                data[i] = item.value
