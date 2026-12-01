"""
User schema — per-user account document.

Collection: User
One document per Firebase uid. Stores account-level data
(email, timezone, status). NOT the AI memory — that's VoiceAIMemory.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field
from typing_extensions import Self

from calorify.core.enums import Gender


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AccountStatus(str, Enum):
    """Account lifecycle status."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class SportType(str, Enum):
    """High-level sport/activity categories for UI onboarding."""

    GYM = "gym"
    RUNNING = "running"
    CYCLING = "cycling"
    SWIMMING = "swimming"
    TEAM_SPORT = "team_sport"
    MARTIAL_ARTS = "martial_arts"
    YOGA_PILATES = "yoga_pilates"
    CROSSFIT = "crossfit"
    CALISTHENICS = "calisthenics"
    OTHER = "other"


class TrainingExperience(str, Enum):
    """Self-reported training experience level."""

    BEGINNER = "beginner"          # < 1 year
    INTERMEDIATE = "intermediate"  # 1-4 years
    ADVANCED = "advanced"          # 4-8 years
    ELITE = "elite"                # 8+ years


class VoiceFingerprint(BaseModel):
    """One enrolled voice fingerprint, scoped to a specific audio device.

    A user can have many — one per (earbuds / wired headphones / phone
    speaker / etc.). The session factory picks the matching fingerprint
    by ``device_key`` at session start; if no match it falls back to
    ``User.default_fingerprint_id``.

    ``embeddings`` is the same shape as the legacy single-fingerprint
    ``voice_embeddings`` field — a list of 192-dim L2-normalized vectors
    (top-K from one enrollment session). The gate scores
    ``max(cos(query, e_i))`` across the list.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: str  # uuid4 hex, generated server-side
    device_key: str  # opaque slug from client (e.g. "airpods-pro"); normalized lower+trim
    device_label: str  # human-readable, for settings UI ("AirPods Pro")
    embeddings: list[list[float]] = Field(default_factory=list)
    threshold: float = 0.3
    enrolled_at: datetime = Field(default_factory=_utcnow)


class User(BaseModel):
    """User account document.

    Contains both account-level data (email, timezone, status) and the
    UI onboarding profile fields (name, age, gender, sport, experience,
    frequency, sleep). The UI onboarding writes these during the signup
    flow so every user has them before reaching the home screen.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
    )

    id: Optional[str] = Field(None, alias="_id")
    user_id: str  # Firebase uid — primary key
    email: Optional[str] = None
    display_name: Optional[str] = None
    timezone: Optional[str] = None  # IANA format e.g. "Asia/Kolkata"
    fcm_tokens: list[str] = Field(default_factory=list)
    last_sleep_reminder_date: Optional[str] = None

    # ----- UI onboarding profile fields -----
    # Written by POST /v2/users/me/onboarding/profile during the signup
    # flow. All optional on the model so existing users aren't broken,
    # but the onboarding endpoint validates that required ones are present.
    preferred_name: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[Gender] = None
    sport_types: list[SportType] = Field(default_factory=list)
    sport_other: Optional[str] = None  # free text when SportType.OTHER selected
    training_experience: Optional[TrainingExperience] = None
    training_frequency_days: Optional[int] = None  # days per week (1-7)
    sleep_hours: Optional[float] = None  # typical hours per night
    upcoming_event_name: Optional[str] = None
    upcoming_event_date: Optional[str] = None  # YYYY-MM-DD

    # Cycle onboarding (female users only — filled during UI onboarding)
    tracks_menstrual_cycle: Optional[bool] = None
    last_period_date: Optional[str] = None  # YYYY-MM-DD
    avg_cycle_length: Optional[int] = None  # days (default 28)
    avg_period_duration: Optional[int] = None  # days (default 5)

    # Onboarding completion flags
    ui_onboarding_complete: bool = False
    voice_onboarding_complete: bool = False

    # ----- Voice biometric (speaker-ID gate) -----
    #
    # `voice_fingerprints` is the per-device top-K enrollment store. Flutter
    # tags each session with a `device_key` (a slug of the audio device
    # product name, e.g. "airpods-pro", "realme-buds-t2") and the speaker
    # gate loads embeddings from the matching fingerprint — same voice
    # across different acoustic environments without re-enrolling globally.
    #
    # `default_fingerprint_id` is the fallback used when the session arrives
    # with an unknown / missing device_key (first call from a new device).
    #
    # Legacy fields (`voice_embedding`, `voice_embedding_threshold`,
    # `voice_enrolled_at`) are kept transiently for the migration window —
    # the migration script in scripts/migrate_voice_fingerprints.py copies
    # them into a single fingerprint entry with device_key="default". Reads
    # never go through the legacy fields once a user has fingerprints.
    voice_fingerprints: list[VoiceFingerprint] = Field(default_factory=list)
    default_fingerprint_id: Optional[str] = None

    # Legacy — see comment above.
    voice_embedding: Optional[list[float]] = None
    voice_embedding_threshold: Optional[float] = None
    voice_enrolled_at: Optional[datetime] = None

    status: AccountStatus = AccountStatus.ACTIVE
    is_deleted: bool = False
    deleted_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)

    def to_mongo(self) -> dict[str, Any]:
        """Convert to MongoDB document."""
        doc: dict[str, Any] = {}
        for key, value in self.model_dump(by_alias=False, exclude={"id"}).items():
            if isinstance(value, Enum):
                doc[key] = value.value
            elif isinstance(value, list):
                # Convert list of enums to their values
                doc[key] = [
                    v.value if isinstance(v, Enum) else v for v in value
                ]
            elif isinstance(value, datetime):
                doc[key] = value
            else:
                doc[key] = value
        return doc

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> Self:
        """Create User from MongoDB document."""
        if "_id" in doc:
            doc["_id"] = str(doc["_id"])
        if "status" in doc and isinstance(doc["status"], str):
            doc["status"] = AccountStatus(doc["status"])
        return cls(**doc)
