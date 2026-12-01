"""
User account API routes.

- POST   /v2/users             — create or return existing account (idempotent)
- GET    /v2/users/me           — get current user profile
- PUT    /v2/users/me           — update profile (timezone, display_name)
- DELETE /v2/users/me           — soft-delete account
- GET    /v2/users/me/onboarding — onboarding completion status
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, Field
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    OnboardingStatusResponse,
    UserCreateResponse,
    UserOnboardingProfileResponse,
    UserResponse,
)
from calorify.app.user.repository import UserRepository
from calorify.core.exceptions import NotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/users", tags=["users"])


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class UserCreateRequest(BaseModel):
    """Body for POST /v2/users. All fields optional — Firebase token is primary."""

    timezone: Optional[str] = None
    display_name: Optional[str] = None


class UserUpdateRequest(BaseModel):
    """Body for PUT /v2/users/me."""

    timezone: Optional[str] = None
    display_name: Optional[str] = None


class UIOnboardingProfileRequest(BaseModel):
    """Body for POST /v2/users/me/onboarding/profile.

    Submitted by the Flutter UI onboarding form right after signup.
    Contains the simple profile fields that don't need voice conversation.
    The deeper voice-only topics (training_intensity, recovery_speed,
    current_injuries, training_phase, menstrual_cycle details) come
    later through the voice onboarding flow.
    """

    # Required for all users
    preferred_name: str
    age: int
    gender: str  # "male" / "female" / "non_binary" / "prefer_not_to_say"

    # Training context
    sport_types: list[str] = Field(default_factory=list)  # SportType values
    sport_other: Optional[str] = None
    training_experience: Optional[str] = None  # TrainingExperience value
    training_frequency_days: Optional[int] = Field(default=None, ge=1, le=7)
    sleep_hours: Optional[float] = Field(default=None, ge=0, le=24)

    # Optional event
    upcoming_event_name: Optional[str] = None
    upcoming_event_date: Optional[str] = None  # YYYY-MM-DD

    # Menstrual cycle (female only)
    tracks_menstrual_cycle: Optional[bool] = None
    last_period_date: Optional[str] = None  # YYYY-MM-DD
    avg_cycle_length: Optional[int] = Field(default=None, ge=14, le=45)
    avg_period_duration: Optional[int] = Field(default=None, ge=1, le=14)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("", response_model=UserCreateResponse, status_code=200)
def create_user(
    body: UserCreateRequest,
    background_tasks: BackgroundTasks,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Create user account on first sign-in. Idempotent — returns existing if present."""
    user_id: str = user["uid"]
    email: Optional[str] = user.get("email")

    # Validate timezone format. Forgiving during rollout: we accept
    # anything the client sends but log a warning if it isn't a valid
    # IANA zone name, so downstream zoneinfo.ZoneInfo() calls won't
    # silently fall back to UTC without us knowing. Once all clients
    # are on the flutter_timezone-based build, we can flip this to
    # strict rejection.
    if body.timezone:
        _validate_timezone_or_warn(body.timezone, user_id)

    repo = UserRepository(db)
    user_doc, created = repo.get_or_create(
        user_id=user_id,
        email=email,
        timezone_str=body.timezone,
        display_name=body.display_name,
    )

    # If existing user and timezone was provided, update it
    if not created and body.timezone and body.timezone != user_doc.timezone:
        repo.update(user_id, {"timezone": body.timezone})
        user_doc.timezone = body.timezone

    # Sync timezone to VoiceAIMemory if available
    if body.timezone:
        _sync_timezone_to_memory(db, user_id, body.timezone)

    logger.info("POST /v2/users — user_id=%s, created=%s, tz=%s", user_id, created, body.timezone)

    # Trigger an async precompute of the user's voice-session context so
    # the next check-in starts fast. Scheduled as a FastAPI background
    # task so it runs AFTER the HTTP response is sent — the client never
    # waits on the Mongo read + SQS send that the orchestrator performs.
    background_tasks.add_task(
        _trigger_check_in_context_recompute, user_id,
    )

    return {
        "user_id": user_id,
        "created": created,
        "timezone": user_doc.timezone,
    }


@router.get("/me", response_model=UserResponse)
def get_me(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Get current user's account info including onboarding profile fields."""
    user_id: str = user["uid"]
    repo = UserRepository(db)
    user_doc = repo.get_by_user_id(user_id)

    if user_doc is None:
        raise NotFoundError(entity="User", entity_id=user_id)

    return {
        "user_id": user_doc.user_id,
        "email": user_doc.email,
        "display_name": user_doc.display_name,
        "timezone": user_doc.timezone,
        "status": user_doc.status.value if hasattr(user_doc.status, "value") else user_doc.status,
        "created_at": user_doc.created_at.isoformat() if user_doc.created_at else None,
        # Onboarding profile
        "preferred_name": user_doc.preferred_name,
        "age": user_doc.age,
        "gender": user_doc.gender.value if user_doc.gender and hasattr(user_doc.gender, "value") else user_doc.gender,
        "sport_types": [
            s.value if hasattr(s, "value") else s
            for s in (user_doc.sport_types or [])
        ],
        "training_experience": (
            user_doc.training_experience.value
            if user_doc.training_experience and hasattr(user_doc.training_experience, "value")
            else user_doc.training_experience
        ),
        "training_frequency_days": user_doc.training_frequency_days,
        "sleep_hours": user_doc.sleep_hours,
        "tracks_menstrual_cycle": user_doc.tracks_menstrual_cycle,
        "ui_onboarding_complete": user_doc.ui_onboarding_complete,
        "voice_onboarding_complete": user_doc.voice_onboarding_complete,
    }


@router.put("/me", response_model=UserResponse)
def update_me(
    body: UserUpdateRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Update current user's profile."""
    user_id: str = user["uid"]
    repo = UserRepository(db)

    updates: dict[str, Any] = {}
    if body.timezone is not None:
        updates["timezone"] = body.timezone
    if body.display_name is not None:
        updates["display_name"] = body.display_name

    if updates:
        if body.timezone:
            _validate_timezone_or_warn(body.timezone, user_id)
        repo.update(user_id, updates)

        # Sync timezone to VoiceAIMemory
        if body.timezone:
            _sync_timezone_to_memory(db, user_id, body.timezone)

    # Return updated user
    user_doc = repo.get_by_user_id(user_id)
    if user_doc is None:
        raise NotFoundError(entity="User", entity_id=user_id)

    return {
        "user_id": user_doc.user_id,
        "email": user_doc.email,
        "display_name": user_doc.display_name,
        "timezone": user_doc.timezone,
        "status": user_doc.status.value if hasattr(user_doc.status, "value") else user_doc.status,
        "created_at": user_doc.created_at.isoformat() if user_doc.created_at else None,
    }


@router.delete("/me")
def delete_me(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    """Soft-delete current user's account."""
    user_id: str = user["uid"]
    repo = UserRepository(db)
    deleted = repo.soft_delete(user_id)
    if not deleted:
        raise NotFoundError(entity="User", entity_id=user_id)
    logger.info("DELETE /v2/users/me — user_id=%s soft-deleted", user_id)
    return {"status": "deleted", "user_id": user_id}


@router.get("/me/onboarding", response_model=OnboardingStatusResponse)
def get_onboarding_status(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Get current user's onboarding completion status.

    Returns both the UI onboarding state (from User document) and the
    voice onboarding state (from OnboardingState document). Flutter uses
    this to decide whether to show the UI onboarding form, the voice
    onboarding prompt, or the full home screen.
    """
    user_id: str = user["uid"]

    # UI onboarding state from User doc
    user_repo = UserRepository(db)
    user_doc = user_repo.get_by_user_id(user_id)
    ui_complete = user_doc.ui_onboarding_complete if user_doc else False

    # Voice onboarding state from OnboardingState doc
    from calorify.app.onboarding.repository import OnboardingStateRepository

    repo = OnboardingStateRepository(db)
    state = repo.get_or_create(user_id)

    pending = [
        t.topic_id for t in state.topics
        if t.status == "pending"
    ]

    # Voice-only pending = topics that need voice AND aren't complete
    from calorify.app.onboarding.topics import VOICE_ONBOARDING_TOPICS

    voice_pending = [t for t in pending if t in VOICE_ONBOARDING_TOPICS]

    completed_count = sum(
        1 for t in state.topics
        if t.status in ("completed", "inferred")
    )

    return {
        "ui_onboarding_complete": ui_complete,
        "voice_onboarding_complete": (
            user_doc.voice_onboarding_complete if user_doc else False
        ),
        "onboarding_mode_completed": state.onboarding_mode_completed,
        "general_complete": state.general_complete,
        "recovery_complete": state.recovery_complete,
        "all_complete": state.all_complete,
        "topics_completed": completed_count,
        "topics_total": len(state.topics),
        "pending_topics": pending,
        "voice_pending_topics": voice_pending,
    }


# ---------------------------------------------------------------------------
# UI Onboarding Profile
# ---------------------------------------------------------------------------


@router.post("/me/onboarding/profile", response_model=UserOnboardingProfileResponse)
def submit_ui_onboarding_profile(
    body: UIOnboardingProfileRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Submit the UI onboarding form answers.

    Called once during the signup flow. Stores profile fields on the User
    document, marks ``ui_onboarding_complete=True``, and optionally
    bootstraps the menstrual cycle for female users who provide their
    last period date.

    Idempotent — calling again overwrites the previous answers.
    """
    from fastapi import HTTPException

    user_id: str = user["uid"]
    repo = UserRepository(db)

    # Validate gender enum
    from calorify.core.enums import Gender

    try:
        gender = Gender(body.gender)
    except ValueError:
        raise HTTPException(400, f"Invalid gender: {body.gender}")

    # Validate sport_types
    from calorify.app.user.schema import SportType, TrainingExperience

    sport_types = []
    for s in body.sport_types:
        try:
            sport_types.append(SportType(s).value)
        except ValueError:
            logger.warning("[UI-ONBOARDING] Unknown sport_type: %s, skipping", s)

    training_exp = None
    if body.training_experience:
        try:
            training_exp = TrainingExperience(body.training_experience).value
        except ValueError:
            logger.warning(
                "[UI-ONBOARDING] Unknown training_experience: %s",
                body.training_experience,
            )

    # Build the update dict
    updates: dict[str, Any] = {
        "preferred_name": body.preferred_name,
        "age": body.age,
        "gender": gender.value,
        "sport_types": sport_types,
        "sport_other": body.sport_other,
        "training_experience": training_exp,
        "training_frequency_days": body.training_frequency_days,
        "sleep_hours": body.sleep_hours,
        "upcoming_event_name": body.upcoming_event_name,
        "upcoming_event_date": body.upcoming_event_date,
        "tracks_menstrual_cycle": body.tracks_menstrual_cycle,
        "ui_onboarding_complete": True,
    }

    # Menstrual cycle data (female only)
    cycle_bootstrapped = False
    cycle_state = None
    if gender == Gender.FEMALE and body.tracks_menstrual_cycle:
        updates["last_period_date"] = body.last_period_date
        updates["avg_cycle_length"] = body.avg_cycle_length or 28
        updates["avg_period_duration"] = body.avg_period_duration or 5

        # Bootstrap the cycle if last_period_date is provided
        if body.last_period_date:
            cycle_state = _bootstrap_menstrual_cycle(
                user_id=user_id,
                db=db,
                last_period_date=body.last_period_date,
                avg_cycle_length=body.avg_cycle_length or 28,
                avg_period_duration=body.avg_period_duration or 5,
            )
            cycle_bootstrapped = cycle_state is not None

    repo.update(user_id, updates)

    # Sync profile data to VoiceAIMemory so the voice AI has context
    _sync_onboarding_to_voice_memory(db, user_id, body, gender)

    # Also mark the general topics as complete in OnboardingState so the
    # voice onboarding doesn't re-ask name/age/gender.
    _mark_ui_topics_complete(db, user_id, body)

    logger.info(
        "[UI-ONBOARDING] Complete for user %s: gender=%s, sport=%s, "
        "cycle_bootstrapped=%s",
        user_id, gender.value, sport_types, cycle_bootstrapped,
    )

    return {
        "status": "completed",
        "ui_onboarding_complete": True,
        "cycle_bootstrapped": cycle_bootstrapped,
        "cycle_state": cycle_state,
    }


def _bootstrap_menstrual_cycle(
    user_id: str,
    db: Database,
    last_period_date: str,
    avg_cycle_length: int,
    avg_period_duration: int,
) -> Optional[dict[str, Any]]:
    """Create the first period_start event and bootstrap cycle state.

    Called from UI onboarding when a female user provides her last period
    date. This gives the cycle system a starting point — current_day,
    phase, prediction, and a cycle_id — before the user ever makes a
    voice call.
    """
    from datetime import datetime as dt

    try:
        event_date = dt.fromisoformat(last_period_date)
        if event_date.tzinfo is None:
            from datetime import timezone as tz
            event_date = event_date.replace(tzinfo=tz.utc)
    except ValueError:
        logger.warning("[UI-ONBOARDING] Invalid last_period_date: %s", last_period_date)
        return None

    try:
        # Store baselines first so on_period_start uses them
        db["MenstrualCycleMemory"].update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "baselines.average_cycle_length": avg_cycle_length,
                    "baselines.average_period_duration": avg_period_duration,
                    "module": "menstrual_cycle",
                },
                "$setOnInsert": {
                    "user_id": user_id,
                    "created_at": dt.now(timezone.utc),
                },
            },
            upsert=True,
        )

        # Create the period_start event
        from calorify.app.menstrual_cycle.schema import (
            CycleEventType,
            MenstrualCycleEvent,
        )
        from calorify.app.menstrual_cycle.repository import MenstrualCycleRepository
        from calorify.core.enums import EventSource

        event = MenstrualCycleEvent(
            user_id=user_id,
            event_date=event_date,
            logged_via=EventSource.MANUAL,
            event_type=CycleEventType.PERIOD_START,
        )
        repo = MenstrualCycleRepository(db)
        event_id = repo.create(event)

        # Run on_period_start to generate cycle_id and set up state
        from calorify.pipeline.menstrual_cycle_state import on_period_start

        cycle_result = on_period_start(user_id, db, event_date)

        # Stamp cycle_id on the period_start event we just created
        if cycle_result and cycle_result.get("cycle_id"):
            from bson import ObjectId
            db["MenstrualCycleEvent"].update_one(
                {"_id": ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id},
                {"$set": {"cycle_id": cycle_result["cycle_id"]}},
            )

        logger.info(
            "[UI-ONBOARDING] Cycle bootstrapped for user %s: event=%s, %s",
            user_id, event_id, cycle_result,
        )
        return cycle_result

    except Exception:
        logger.exception("[UI-ONBOARDING] Cycle bootstrap failed for user %s", user_id)
        return None


def _sync_onboarding_to_voice_memory(
    db: Database,
    user_id: str,
    body: UIOnboardingProfileRequest,
    gender: Any,
) -> None:
    """Write UI onboarding profile fields to VoiceAIMemory so the voice
    AI and all downstream engines (recovery, pattern detection, question
    engine) have the user's profile from the first conversation.

    Field mapping:
      User.preferred_name       → user_profile.preferred_name
      User.age                  → user_profile.age
      User.gender               → user_profile.gender
      User.sport_types          → preferences.training.training_style (str)
                                  + preferences.training.training_modality (list)
      User.training_experience  → user_profile.training_experience_years (str)
      User.training_frequency   → preferences.training.sessions_per_week (int)
      User.sleep_hours          → preferences.sleep.typical_hours (float)
    """
    try:
        updates: dict[str, object] = {
            "user_profile.preferred_name": body.preferred_name,
            "preferences.communication.preferred_name": body.preferred_name,
            "user_profile.age": body.age,
            "user_profile.gender": gender.value if hasattr(gender, "value") else str(gender),
        }

        # Sport types → training_style (string the recovery engine reads)
        # and training_modality (list the memory schema expects).
        if body.sport_types:
            sport_labels = {
                "gym": "Gym / Weight Training",
                "running": "Running",
                "cycling": "Cycling",
                "swimming": "Swimming",
                "team_sport": "Team Sport",
                "crossfit": "CrossFit",
                "yoga_pilates": "Yoga / Pilates",
                "martial_arts": "Martial Arts",
                "calisthenics": "Calisthenics",
                "other": "Other",
            }
            raw = [s.value if hasattr(s, "value") else str(s) for s in body.sport_types]
            readable = [sport_labels.get(s, s) for s in raw]
            updates["preferences.training.training_style"] = ", ".join(readable)
            updates["preferences.training.training_modality"] = readable

        # Training experience → human-readable description.
        if body.training_experience:
            exp_map = {
                "beginner": "Less than 1 year",
                "intermediate": "1-4 years",
                "advanced": "4-8 years",
                "elite": "8+ years",
            }
            exp_val = body.training_experience.value if hasattr(body.training_experience, "value") else str(body.training_experience)
            updates["user_profile.training_experience_years"] = exp_map.get(exp_val, exp_val)

        # Training frequency (already synced, kept for completeness).
        if body.training_frequency_days:
            updates["preferences.training.sessions_per_week"] = body.training_frequency_days

        # Sleep hours → preferences so recovery engine and pattern
        # detection have a baseline to detect deviations from.
        if body.sleep_hours:
            updates["preferences.sleep.typical_hours"] = body.sleep_hours

        db["VoiceAIMemory"].update_one(
            {"user_id": user_id},
            {"$set": updates},
            upsert=True,
        )
        logger.info(
            "[UI-ONBOARDING] Synced profile to VoiceAIMemory for %s "
            "(fields: %s)",
            user_id, ", ".join(updates.keys()),
        )
    except Exception:
        logger.warning(
            "[UI-ONBOARDING] Failed to sync to VoiceAIMemory for %s",
            user_id, exc_info=True,
        )


def _mark_ui_topics_complete(
    db: Database, user_id: str, body: UIOnboardingProfileRequest,
) -> None:
    """Mark the UI-handled onboarding topics as complete in OnboardingState
    so the voice onboarding doesn't re-ask them.
    """
    try:
        from calorify.app.onboarding.repository import OnboardingStateRepository

        repo = OnboardingStateRepository(db)
        state = repo.get_or_create(user_id)

        # Topics covered by UI onboarding — values as dicts for
        # captured_value (repo.update_topic expects Optional[dict]).
        ui_topics = {
            "name": {"preferred_name": body.preferred_name},
            "age": {"age": body.age},
            "gender": {"gender": body.gender},
        }
        if body.sport_types:
            ui_topics["sport_type"] = {"sport_types": body.sport_types}
        if body.training_experience:
            ui_topics["training_experience"] = {
                "training_experience": body.training_experience,
            }
        if body.training_frequency_days:
            ui_topics["training_frequency"] = {
                "days_per_week": body.training_frequency_days,
            }
        if body.sleep_hours:
            ui_topics["sleep_habits"] = {
                "typical_hours": body.sleep_hours,
            }
        if body.upcoming_event_name:
            ui_topics["upcoming_events"] = {
                "event_name": body.upcoming_event_name,
                "event_date": body.upcoming_event_date,
            }

        for topic_id, value in ui_topics.items():
            repo.update_topic(
                user_id=user_id,
                topic_id=topic_id,
                status="completed",
                captured_value=value,
                confidence="high",
            )

        # Recompute completion flags. check_completion() returns a dict
        # with the recomputed booleans — it does NOT mutate the model,
        # so we read from the returned dict, not from state.* attributes.
        state = repo.get_or_create(user_id)
        flags = state.check_completion()
        repo.update_completion_flags(
            user_id=user_id,
            general_complete=flags["general_complete"],
            recovery_complete=flags["recovery_complete"],
            all_complete=flags["all_complete"],
        )

        logger.info("[UI-ONBOARDING] Marked UI topics complete for %s", user_id)
    except Exception:
        logger.warning(
            "[UI-ONBOARDING] Failed to update onboarding state for %s",
            user_id, exc_info=True,
        )


# ---------------------------------------------------------------------------
# FCM Token Management
# ---------------------------------------------------------------------------


class FCMTokenRequest(BaseModel):
    """Body for POST/DELETE /v2/users/me/fcm-token."""

    token: str


@router.post("/me/fcm-token")
def register_fcm_token(
    body: FCMTokenRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    """Register or update an FCM device token for push notifications."""
    user_id: str = user["uid"]
    repo = UserRepository(db)
    user_doc = repo.get_by_user_id(user_id)
    if user_doc is None:
        raise NotFoundError(entity="User", entity_id=user_id)

    # Replace existing tokens (one device per user for now)
    repo.update(user_id, {"fcm_tokens": [body.token]})
    logger.info("Registered FCM token for user %s", user_id)
    return {"status": "registered"}


@router.delete("/me/fcm-token")
def remove_fcm_token(
    body: FCMTokenRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, str]:
    """Remove an FCM device token."""
    user_id: str = user["uid"]
    repo = UserRepository(db)
    user_doc = repo.get_by_user_id(user_id)
    if user_doc is None:
        raise NotFoundError(entity="User", entity_id=user_id)

    # Remove the specific token
    current_tokens = user_doc.fcm_tokens or []
    updated_tokens = [t for t in current_tokens if t != body.token]
    repo.update(user_id, {"fcm_tokens": updated_tokens})
    logger.info("Removed FCM token for user %s", user_id)
    return {"status": "removed"}


# ---------------------------------------------------------------------------
# Voice fingerprints (per-device speaker-ID enrollments)
# ---------------------------------------------------------------------------


class VoiceFingerprintResponse(BaseModel):
    """One enrolled voice fingerprint, scoped to a specific audio device."""

    id: str
    device_key: str
    device_label: str
    threshold: float
    enrolled_at: Optional[datetime]
    is_default: bool


class VoiceFingerprintListResponse(BaseModel):
    fingerprints: list[VoiceFingerprintResponse]
    default_fingerprint_id: Optional[str]


class VoiceFingerprintPatchRequest(BaseModel):
    """At least one field must be set. ``label`` renames the fingerprint;
    ``is_default=True`` makes it the user's default for sessions arriving
    without (or with an unrecognised) device_key."""

    label: Optional[str] = None
    is_default: Optional[bool] = None


@router.get("/me/voice-fingerprints", response_model=VoiceFingerprintListResponse)
def list_voice_fingerprints(
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """List the user's enrolled voice fingerprints (no embeddings)."""
    user_id: str = user["uid"]
    repo = UserRepository(db)
    fingerprints = repo.list_voice_fingerprints(user_id)
    user_doc = repo.get_by_user_id(user_id)
    return {
        "fingerprints": fingerprints,
        "default_fingerprint_id": (
            user_doc.default_fingerprint_id if user_doc else None
        ),
    }


@router.patch("/me/voice-fingerprints/{fingerprint_id}", response_model=VoiceFingerprintListResponse)
def update_voice_fingerprint(
    fingerprint_id: str,
    body: VoiceFingerprintPatchRequest,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Rename a fingerprint and/or mark it as the default.

    Both changes can happen in one PATCH. ``is_default=False`` is a
    no-op — to switch defaults, PATCH the new target with ``is_default=
    True`` (the previous default is implicitly unset since there is
    exactly one ``default_fingerprint_id`` per user).
    """
    from fastapi import HTTPException

    user_id: str = user["uid"]
    repo = UserRepository(db)

    if body.label is None and body.is_default is None:
        raise HTTPException(400, "Provide at least one of label, is_default")

    if body.label is not None:
        if not repo.rename_voice_fingerprint(user_id, fingerprint_id, body.label):
            raise NotFoundError(entity="VoiceFingerprint", entity_id=fingerprint_id)

    if body.is_default is True:
        if not repo.set_default_fingerprint(user_id, fingerprint_id):
            raise NotFoundError(entity="VoiceFingerprint", entity_id=fingerprint_id)

    fingerprints = repo.list_voice_fingerprints(user_id)
    user_doc = repo.get_by_user_id(user_id)
    return {
        "fingerprints": fingerprints,
        "default_fingerprint_id": (
            user_doc.default_fingerprint_id if user_doc else None
        ),
    }


@router.delete("/me/voice-fingerprints/{fingerprint_id}", response_model=VoiceFingerprintListResponse)
def delete_voice_fingerprint(
    fingerprint_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Delete a fingerprint.

    Refuses to delete the current default while other fingerprints
    exist — the client must PATCH a new default first. Deleting the
    last fingerprint also clears ``default_fingerprint_id`` and the
    legacy mirror fields, returning the user to the unenrolled state.
    """
    from fastapi import HTTPException

    user_id: str = user["uid"]
    repo = UserRepository(db)
    try:
        ok = repo.delete_voice_fingerprint(user_id, fingerprint_id)
    except ValueError as e:
        raise HTTPException(409, str(e))
    if not ok:
        raise NotFoundError(entity="VoiceFingerprint", entity_id=fingerprint_id)

    fingerprints = repo.list_voice_fingerprints(user_id)
    user_doc = repo.get_by_user_id(user_id)
    return {
        "fingerprints": fingerprints,
        "default_fingerprint_id": (
            user_doc.default_fingerprint_id if user_doc else None
        ),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _trigger_check_in_context_recompute(user_id: str) -> None:
    """Background-task helper: ask the orchestrator to recompute context.

    Runs after the HTTP response is sent (via ``BackgroundTasks``), so
    its ~100ms of Mongo + SQS work never blocks the login call. Any
    failure is logged but swallowed — this is strictly a warm-up and
    must never fail the user-facing request.
    """
    try:
        from calorify.app.check_in_context import CheckInContextOrchestrator

        CheckInContextOrchestrator().request_recompute(
            user_id=user_id, reason="login",
        )
    except Exception:
        logger.warning(
            "[CHECK-IN-CTX] Failed to trigger recompute on login for %s",
            user_id, exc_info=True,
        )


def _sync_timezone_to_memory(db: Database, user_id: str, tz: str) -> None:
    """Persist timezone to VoiceAIMemory.user_profile.timezone if doc exists.

    The previous implementation called `mem_repo.get_by_user(user_id)` first
    to check existence — but that read path runs `from_mongo()` which
    raised on users whose VoiceAIMemory had corrupted fields from the
    Flow-4 pipeline bug. We now skip the read entirely and use a raw
    Mongo `update_one` keyed on user_id, so the sync can never be
    blocked by schema validation issues on unrelated fields.
    """
    try:
        result = db["VoiceAIMemory"].update_one(
            {"user_id": user_id},
            {"$set": {"user_profile.timezone": tz}},
        )
        if result.matched_count > 0:
            logger.info("Synced timezone '%s' to VoiceAIMemory for %s", tz, user_id)
        else:
            logger.debug("No VoiceAIMemory doc to sync timezone for %s", user_id)
    except Exception:
        logger.warning(
            "Failed to sync timezone to VoiceAIMemory for %s", user_id, exc_info=True,
        )


def _validate_timezone_or_warn(tz: str, user_id: str) -> None:
    """Verify the timezone parses as IANA. Log a warning if not.

    Forgiving: does NOT reject the request. The point is to surface
    non-IANA values (e.g. "IST" abbreviations from old Flutter builds)
    in logs so we can track rollout progress without locking users out.
    Once all clients send IANA values we can switch this to a hard 400.
    """
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(tz)
    except Exception:
        logger.warning(
            "[TIMEZONE] user=%s sent non-IANA timezone value: '%s' "
            "(downstream ZoneInfo() calls will fall back to UTC or skip features). "
            "Expected format: 'Asia/Kolkata', 'America/Los_Angeles', etc.",
            user_id, tz,
        )
