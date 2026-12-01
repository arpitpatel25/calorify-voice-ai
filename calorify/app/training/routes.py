"""
Training API routes — workout detail view endpoints.

The auto-CRUD router_factory covers POST /v2/modules/training/events etc.
These custom routes add the BFF (Backend-for-Frontend) endpoints needed
by the Flutter workout detail + history screens:

- GET /v2/workouts/{conversation_id} — assembled workout detail view
  with performance summary, per-exercise breakdown, muscle spider chart,
  session stats, recovery context, similar-session comparison, and user
  comments. All 7 sections from shared-docs/ui/WORKOUT_VIEW_UI.md.

- GET /v2/workouts?date=YYYY-MM-DD — lightweight list of workouts on a
  specific day, used by the date picker when multiple workouts exist
  and the user needs to pick one to view.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.database import Database

from calorify.api.dependencies import get_current_user, get_db
from calorify.api.response_models import (
    WorkoutDetailResponse,
    WorkoutExerciseDetail,
    WorkoutExerciseHistoryEntry,
    WorkoutExercisePRInfo,
    WorkoutExerciseSet,
    WorkoutListItem,
    WorkoutListResponse,
    WorkoutMuscleDistribution,
    WorkoutPerformanceSummary,
    WorkoutRecoveryContext,
    WorkoutSessionMeta,
    WorkoutSessionStats,
    WorkoutSimilarSession,
    WorkoutSorenessArea,
)
from calorify.api.utils.analytics_helpers import (
    exercise_list,
    muscle_group_balance,
    pr_board,
    progressive_overload,
    resolve_period_days,
    session_quality_trend,
    training_frequency,
    weekly_volume_trend,
)
from calorify.api.utils.workout_helpers import (
    compute_muscle_distribution,
    detect_prs_for_event,
    extract_user_comments,
    get_exercise_history,
    get_recovery_context_for_date,
    get_similar_sessions,
)
from calorify.core.utils import user_local_day_bounds_from_date_str

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v2/workouts", tags=["workouts"])

# Separate router for /v2/training/analytics endpoints — mounted on the
# same FastAPI app but under a different prefix since these aren't
# "workout detail" routes.
analytics_router = APIRouter(prefix="/v2/training", tags=["training-analytics"])


# ---------------------------------------------------------------------------
# GET /v2/workouts?date=YYYY-MM-DD  — list workouts on a date
# ---------------------------------------------------------------------------


@router.get("", response_model=WorkoutListResponse)
def list_workouts_on_date(
    date: str = Query(
        ...,
        description=(
            "User-local calendar day as YYYY-MM-DD. Server resolves the "
            "range using User.timezone."
        ),
    ),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> WorkoutListResponse:
    """List all workouts for a user on a given local date.

    Used when the date picker lands on a day with 2+ workouts — Flutter
    shows a picker, each item leads to the detail view.
    """
    user_id: str = user["uid"]

    try:
        day_start, day_end = user_local_day_bounds_from_date_str(
            user_id, db, date,
        )
    except Exception as exc:
        logger.warning("[WORKOUTS-LIST] bad date=%r: %s", date, exc)
        raise HTTPException(400, "Invalid date format. Use YYYY-MM-DD.")

    conversations = list(
        db["Conversation"].find(
            {
                "user_id": user_id,
                "mode": "workout",
                "started_at": {"$gte": day_start, "$lt": day_end},
            },
            {
                "_id": 1,
                "started_at": 1,
                "duration_minutes": 1,
                "performance_summary.session_quality": 1,
            },
            sort=[("started_at", -1)],
        )
    )

    workouts: list[WorkoutListItem] = []
    for conv in conversations:
        conv_id = str(conv["_id"])
        training_doc = db["TrainingEvent"].find_one(
            {"conversation_id": conv_id, "user_id": user_id},
            {
                "_id": 1,
                "training_type": 1,
                "training_name": 1,
                "strength_data.exercises.exercise_name": 1,
                "strength_data.total_volume_kg": 1,
                "cardio_data.total_distance_km": 1,
            },
        )

        strength = (training_doc or {}).get("strength_data") or {}
        exercises_list = strength.get("exercises") or []
        workouts.append(WorkoutListItem(
            conversation_id=conv_id,
            training_event_id=(
                str(training_doc["_id"]) if training_doc else None
            ),
            name=(training_doc or {}).get("training_name"),
            started_at=conv.get("started_at"),
            duration_minutes=conv.get("duration_minutes"),
            training_type=(training_doc or {}).get("training_type"),
            total_volume_kg=strength.get("total_volume_kg"),
            total_distance_km=(
                (training_doc or {}).get("cardio_data", {}).get("total_distance_km")
                if training_doc else None
            ),
            session_quality=(
                (conv.get("performance_summary") or {}).get("session_quality")
            ),
            exercise_count=(len(exercises_list) if training_doc else None),
        ))

    return WorkoutListResponse(
        date=date,
        workouts=workouts,
        count=len(workouts),
    )


# ---------------------------------------------------------------------------
# GET /v2/workouts/{conversation_id}  — full detail view
# ---------------------------------------------------------------------------


@router.get("/{conversation_id}", response_model=WorkoutDetailResponse)
def get_workout_detail(
    conversation_id: str,
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> WorkoutDetailResponse:
    """Assemble the full workout detail view from multiple collections.

    Single BFF endpoint returning all 7 sections:
    1. Session meta (name, date, duration, quality, PR count)
    2. Performance summary (LLM-generated, pre-stored on Conversation)
    3. Exercise breakdown with history + PR detection per exercise
    4. Muscle distribution (6-axis spider chart values)
    5. Session stats (volume, sets, reps, avg RPE, distance, pace)
    6. Recovery context (bank score, sleep, energy, soreness)
    7. Similar sessions comparison + user comments from transcript
    """
    user_id: str = user["uid"]

    # --- Fetch the Conversation (ownership gate) ---
    try:
        oid = ObjectId(conversation_id) if ObjectId.is_valid(conversation_id) else conversation_id
        conversation = db["Conversation"].find_one({"_id": oid})
    except Exception:
        raise HTTPException(400, "Invalid conversation_id format")

    if not conversation:
        raise HTTPException(404, "Workout not found")
    if conversation.get("user_id") != user_id:
        raise HTTPException(403, "Not your workout")
    if conversation.get("mode") != "workout":
        raise HTTPException(400, "Conversation is not a workout")

    # --- Fetch the TrainingEvent linked to this conversation ---
    training_event = db["TrainingEvent"].find_one(
        {"conversation_id": str(oid), "user_id": user_id},
    )

    # --- Build each section (all reads now sourced from TrainingEvent) ---
    session_meta = _build_session_meta(conversation, training_event)
    performance_summary = _build_performance_summary(conversation)
    exercises = _build_exercises(
        db, user_id, training_event, str(oid),
    )
    muscle_distribution = _build_muscle_distribution(training_event)
    session_stats = _build_session_stats(
        conversation, training_event, exercises,
    )
    recovery_context = _build_recovery_context(
        db, user_id, conversation.get("started_at"),
    )
    similar_sessions = _build_similar_sessions(
        db, user_id, training_event, str(oid),
    )
    user_comments = extract_user_comments(conversation)

    # Update pr_count on session_meta after exercise PR detection
    session_meta.pr_count = sum(
        1 for ex in exercises if ex.pr and ex.pr.is_pr
    )
    session_stats.prs_hit = session_meta.pr_count

    return WorkoutDetailResponse(
        conversation_id=str(oid),
        session_meta=session_meta,
        performance_summary=performance_summary,
        exercises=exercises,
        muscle_distribution=muscle_distribution,
        session_stats=session_stats,
        recovery_context=recovery_context,
        similar_sessions=similar_sessions,
        user_comments=user_comments,
    )


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------


def _flatten_training_exercises(
    training_event: Optional[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Normalize ``TrainingEvent.strength_data.exercises`` into the
    ``{name, entries}`` shape the rest of this module (and the helpers
    in ``api/utils/workout_helpers.py``) expect.

    This is the single translation point between the canonical persistence
    shape (TrainingEvent) and the BFF/helper dict shape. Touch this instead
    of scattering ``.get("strength_data")`` walks across every builder.
    """
    if not training_event:
        return []
    exercises = (
        (training_event.get("strength_data") or {}).get("exercises") or []
    )
    out: list[dict[str, Any]] = []
    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        sets_raw = ex.get("sets") or []
        entries: list[dict[str, Any]] = []
        for s in sets_raw:
            if not isinstance(s, dict):
                continue
            entries.append({
                "reps": s.get("reps"),
                "weight": s.get("weight_kg"),    # helpers accept number or string
                "weight_kg": s.get("weight_kg"),
                "duration_seconds": s.get("duration_seconds"),
                "rpe": s.get("rpe"),
                "set_type": (
                    s.get("set_type").value
                    if hasattr(s.get("set_type"), "value")
                    else s.get("set_type")
                ),
                "timestamp": None,  # TrainingEvent doesn't track per-set timestamp
            })
        out.append({
            "name": ex.get("exercise_name") or "",
            "exercise_name": ex.get("exercise_name") or "",
            "entries": entries,
            "notes": ex.get("notes"),
            "status": None,  # no per-exercise status in TrainingEvent
        })
    return out


def _build_session_meta(
    conversation: dict[str, Any],
    training_event: Optional[dict[str, Any]],
) -> WorkoutSessionMeta:
    strength = (training_event or {}).get("strength_data") or {}
    cardio = (training_event or {}).get("cardio_data") or {}
    perf = conversation.get("performance_summary") or {}
    strength_exercises = strength.get("exercises") or []
    cardio_segments = cardio.get("segments") or []
    total_exercises = (
        (len(strength_exercises) + len(cardio_segments)) or None
    )

    return WorkoutSessionMeta(
        name=(training_event or {}).get("training_name"),
        date=conversation.get("started_at"),
        duration_minutes=conversation.get("duration_minutes"),
        total_volume_kg=strength.get("total_volume_kg"),
        total_distance_km=cardio.get("total_distance_km"),
        exercise_count=total_exercises,
        set_count=strength.get("total_sets"),
        session_quality=perf.get("session_quality"),
        pr_count=0,  # filled in after _build_exercises
        training_type=(training_event or {}).get("training_type"),
        training_name=(training_event or {}).get("training_name"),
        routine_id=(training_event or {}).get("routine_id"),
        routine_name=(training_event or {}).get("routine_name"),
    )


def _build_performance_summary(
    conversation: dict[str, Any],
) -> Optional[WorkoutPerformanceSummary]:
    perf = conversation.get("performance_summary") or {}
    if not perf:
        return None
    return WorkoutPerformanceSummary(
        key_observation=perf.get("key_observation"),
        summary=perf.get("summary"),
        volume_vs_baseline=perf.get("volume_vs_baseline"),
        session_quality=perf.get("session_quality"),
        limiting_factors=perf.get("limiting_factors") or [],
        was_intentional_light=perf.get("was_intentional_light") or False,
    )


def _build_exercises(
    db: Database,
    user_id: str,
    training_event: Optional[dict[str, Any]],
    conversation_id: str,
) -> list[WorkoutExerciseDetail]:
    # Single source of truth for exercises: TrainingEvent.strength_data.
    # Normalized into the {name, entries} dict shape the PR / muscle
    # helpers accept unchanged.
    raw_exercises = _flatten_training_exercises(training_event)

    # PR detection for all exercises at once (single TrainingMemory read)
    pr_by_name = detect_prs_for_event(db, user_id, raw_exercises)

    out: list[WorkoutExerciseDetail] = []
    for ex in raw_exercises:
        name = ex.get("name") or ""
        normalized = name.strip().lower()
        entries_raw = ex.get("entries") or []
        entries: list[WorkoutExerciseSet] = []
        for e in entries_raw:
            if not isinstance(e, dict):
                continue
            weight_raw = e.get("weight")
            weight_kg: Optional[float] = None
            if isinstance(weight_raw, (int, float)):
                weight_kg = float(weight_raw)
            elif isinstance(weight_raw, str):
                cleaned = weight_raw.lower().replace("kg", "").replace("lbs", "").replace("lb", "").strip()
                try:
                    weight_kg = float(cleaned) if cleaned else None
                except ValueError:
                    weight_kg = None
            entries.append(WorkoutExerciseSet(
                reps=e.get("reps"),
                weight_kg=weight_kg,
                duration_seconds=e.get("duration_seconds"),
                rpe=e.get("rpe"),
                set_type=e.get("set_type"),
                timestamp=e.get("timestamp"),
            ))

        # History for this exercise (last 3 occurrences)
        history_raw = get_exercise_history(
            db, user_id, name, exclude_conversation_id=conversation_id, limit=3,
        )
        history = [
            WorkoutExerciseHistoryEntry(
                date=h.get("date"),
                sets_count=h.get("sets_count") or 0,
                best_set_weight_kg=(h.get("best_set") or {}).get("weight_kg"),
                best_set_reps=(h.get("best_set") or {}).get("reps"),
                total_volume=h.get("total_volume"),
                conversation_id=h.get("conversation_id"),
            )
            for h in history_raw
        ]

        pr_info = pr_by_name.get(normalized)
        pr_model = WorkoutExercisePRInfo(**pr_info) if pr_info else None

        out.append(WorkoutExerciseDetail(
            name=name,
            status=ex.get("status"),
            entries=entries,
            notes=ex.get("notes"),
            history=history,
            pr=pr_model,
            is_new_exercise=(len(history) == 0),
        ))

    return out


def _build_muscle_distribution(
    training_event: Optional[dict[str, Any]],
) -> WorkoutMuscleDistribution:
    raw_exercises = _flatten_training_exercises(training_event)
    dist = compute_muscle_distribution(raw_exercises)
    return WorkoutMuscleDistribution(**dist)


def _build_session_stats(
    conversation: dict[str, Any],
    training_event: Optional[dict[str, Any]],
    exercises: list[WorkoutExerciseDetail],
) -> WorkoutSessionStats:
    strength = (training_event or {}).get("strength_data") or {}
    cardio = (training_event or {}).get("cardio_data") or {}

    # Compute avg RPE across all sets if set-level RPE is recorded
    all_rpes: list[int] = []
    for ex in exercises:
        for entry in ex.entries:
            if entry.rpe is not None:
                all_rpes.append(entry.rpe)
    avg_rpe = (sum(all_rpes) / len(all_rpes)) if all_rpes else (training_event or {}).get("rpe")

    avg_pace = None
    total_dist_km = cardio.get("total_distance_km")
    total_dur_s = cardio.get("total_duration_seconds")
    if total_dist_km and total_dist_km > 0 and total_dur_s:
        avg_pace = total_dur_s / total_dist_km  # seconds per km

    strength_exercises = strength.get("exercises") or []
    cardio_segments = cardio.get("segments") or []
    exercise_count = (len(strength_exercises) + len(cardio_segments)) or None

    return WorkoutSessionStats(
        total_volume_kg=strength.get("total_volume_kg"),
        total_sets=strength.get("total_sets"),
        total_reps=strength.get("total_reps"),
        duration_minutes=conversation.get("duration_minutes"),
        avg_rpe=avg_rpe if isinstance(avg_rpe, (int, float)) else None,
        prs_hit=0,  # filled in by caller after exercises are built
        exercise_count=exercise_count,
        total_distance_km=total_dist_km,
        avg_pace_per_km_seconds=avg_pace,
    )


def _build_recovery_context(
    db: Database,
    user_id: str,
    workout_date: Optional[datetime],
) -> WorkoutRecoveryContext:
    if workout_date is None:
        return WorkoutRecoveryContext(available=False)

    ctx = get_recovery_context_for_date(db, user_id, workout_date)
    soreness_areas = [
        WorkoutSorenessArea(
            body_part=(a.get("body_part") if isinstance(a, dict) else None),
            severity=(a.get("severity") if isinstance(a, dict) else None),
            type=(a.get("type") if isinstance(a, dict) else None),
        )
        for a in (ctx.get("soreness_areas") or [])
    ]

    return WorkoutRecoveryContext(
        bank_score=ctx.get("bank_score"),
        bank_state=ctx.get("bank_state"),
        readiness_recommendation=ctx.get("readiness_recommendation"),
        sleep_hours=ctx.get("sleep_hours"),
        sleep_quality=ctx.get("sleep_quality"),
        energy_level=ctx.get("energy_level"),
        overall_soreness=ctx.get("overall_soreness"),
        soreness_areas=soreness_areas,
        available=ctx.get("available") or False,
    )


def _build_similar_sessions(
    db: Database,
    user_id: str,
    training_event: Optional[dict[str, Any]],
    conversation_id: str,
) -> list[WorkoutSimilarSession]:
    if not training_event:
        return []

    raw = get_similar_sessions(
        db=db,
        user_id=user_id,
        training_name=training_event.get("training_name"),
        training_type=training_event.get("training_type"),
        exclude_conversation_id=conversation_id,
        limit=3,
    )

    return [
        WorkoutSimilarSession(
            event_date=r.get("event_date"),
            training_name=r.get("training_name"),
            training_type=r.get("training_type"),
            duration_minutes=r.get("duration_minutes"),
            rpe=r.get("rpe"),
            total_volume_kg=r.get("total_volume_kg"),
            total_sets=r.get("total_sets"),
            total_reps=r.get("total_reps"),
            total_distance_km=r.get("total_distance_km"),
            conversation_id=r.get("conversation_id"),
        )
        for r in raw
    ]


# ===========================================================================
# Training Analytics endpoints — /v2/training/analytics
# ===========================================================================


def _fetch_training_events(
    db: Database,
    user_id: str,
    period_days: int,
) -> list[dict[str, Any]]:
    """Fetch TrainingEvents for the analytics period + a safety buffer
    for previous-period comparison in muscle balance.

    Normalises ``event_date`` to a tz-aware UTC datetime on the way out
    so every downstream helper can compare against
    ``datetime.now(timezone.utc)`` cutoffs without hitting the
    "can't compare offset-naive and offset-aware datetimes" TypeError.
    Older events were written with ``datetime.utcnow()`` (naive); newer
    ones with ``datetime.now(timezone.utc)`` (aware), and pymongo also
    flips between the two depending on connection config — so both
    shapes coexist in the collection and we centralise the fix here.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days * 2)
    events = list(
        db["TrainingEvent"].find(
            {
                "user_id": user_id,
                "event_date": {"$gte": cutoff},
                "deleted": {"$ne": True},
            },
        ).sort("event_date", -1).limit(500)
    )
    for ev in events:
        ed = ev.get("event_date")
        if isinstance(ed, datetime) and ed.tzinfo is None:
            ev["event_date"] = ed.replace(tzinfo=timezone.utc)
    return events


@analytics_router.get("/analytics")
def get_training_analytics(
    period: str = Query(default="4w", description="4w / 8w / 12w / 6m"),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Assembled analytics for the Training → Analytics tab.

    Returns all 6 sections in a single response so Flutter renders the
    whole screen from one fetch:
    - weekly_volume (bar chart)
    - training_frequency (heatmap)
    - muscle_group_balance (radar with prev-period comparison)
    - pr_board (from TrainingMemory.pr_records)
    - session_quality_trend (from Conversation.performance_summary)
    """
    user_id: str = user["uid"]
    period_days = resolve_period_days(period)

    # Fetch events once — all helpers operate on this list. The 2× buffer
    # is so muscle_group_balance can compare current period vs previous.
    all_events = _fetch_training_events(db, user_id, period_days)
    # ``_fetch_training_events`` normalises every event_date to tz-aware
    # UTC, so the cutoff must be aware too. Using ``datetime.utcnow()``
    # here previously caused intermittent 500s when an event_date came
    # back from Mongo already aware (mixed-write history on the
    # collection — see the helper's docstring).
    period_cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)
    period_events = [
        ev for ev in all_events
        if isinstance(ev.get("event_date"), datetime)
        and ev["event_date"] >= period_cutoff
    ]

    # User's timezone for the frequency heatmap
    user_doc = db["User"].find_one({"user_id": user_id}, {"timezone": 1})
    user_tz = (user_doc or {}).get("timezone") or "UTC"

    # TrainingMemory for cached PRs + streak
    memory_doc = db["TrainingMemory"].find_one({"user_id": user_id})

    # Conversations with performance_summary for session_quality trend
    conversations = list(
        db["Conversation"].find(
            {
                "user_id": user_id,
                "mode": "workout",
                "started_at": {"$gte": period_cutoff},
                "performance_summary.session_quality": {"$exists": True},
            },
            {"started_at": 1, "performance_summary": 1},
        ).sort("started_at", 1).limit(200)
    )

    return {
        "period": period,
        "period_days": period_days,
        "weekly_volume": weekly_volume_trend(period_events, period_days),
        "training_frequency": training_frequency(
            period_events, period_days, user_tz,
        ),
        "muscle_group_balance": muscle_group_balance(
            period_events, period_days, all_events,
        ),
        "pr_board": pr_board(memory_doc),
        "session_quality_trend": session_quality_trend(conversations),
        "streak": (memory_doc or {}).get("streak") or {},
    }


@analytics_router.get("/analytics/exercises")
def get_analytics_exercise_list(
    period: str = Query(default="6m"),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Exercise dropdown for the Progressive Overload chart.

    Returns ``{"exercises": [{"exercise_name", "times_performed",
    "last_done"}...]}`` sorted by frequency descending.
    """
    user_id: str = user["uid"]
    period_days = resolve_period_days(period)
    events = _fetch_training_events(db, user_id, period_days)
    return {"exercises": exercise_list(events)}


@analytics_router.get("/analytics/exercise/{exercise_name}")
def get_analytics_exercise_progression(
    exercise_name: str,
    period: str = Query(default="12w"),
    db: Database = Depends(get_db),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Time series of best-set data for one exercise — powers the
    Progressive Overload line chart."""
    user_id: str = user["uid"]
    period_days = resolve_period_days(period)
    events = _fetch_training_events(db, user_id, period_days)
    return progressive_overload(events, exercise_name)
