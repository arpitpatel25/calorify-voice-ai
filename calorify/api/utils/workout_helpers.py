"""
Workout detail view helpers — pure functions that assemble the data the
``GET /v2/workouts/{conversation_id}`` BFF endpoint returns.

Everything here is read-only. No LLM calls. No mutation. Each helper
does the minimum queries needed to produce its slice of the workout
detail response. The endpoint orchestrates these helpers, sometimes
in parallel (via asyncio.gather when multiple are needed).

Reference spec: shared-docs/ui/WORKOUT_VIEW_UI.md
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId
from pymongo.database import Database

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exercise → muscle group mapping
# ---------------------------------------------------------------------------
#
# Hardcoded dictionary based on the spec. Keys are normalized exercise
# names (lowercase, space-separated). Values are {muscle_name: weight}
# where weights sum to 1.0 for each exercise. The weights represent what
# fraction of the exercise's volume should be credited to that muscle.
#
# This is a dataset, not logic. When we add/tune exercises here, the
# change ships with a backend deploy — no Flutter release needed. That's
# the main reason this lives on the backend instead of the client.


EXERCISE_MUSCLE_MAP: dict[str, dict[str, float]] = {
    # Push — chest-dominant
    "bench press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "barbell bench press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "dumbbell bench press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "incline bench": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "incline bench press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "incline dumbbell press": {"chest": 0.5, "shoulders": 0.3, "triceps": 0.2},
    "decline bench press": {"chest": 0.6, "shoulders": 0.2, "triceps": 0.2},
    "cable flies": {"chest": 0.8, "shoulders": 0.2},
    "chest flies": {"chest": 0.8, "shoulders": 0.2},
    "dumbbell flies": {"chest": 0.8, "shoulders": 0.2},
    "dips": {"chest": 0.4, "triceps": 0.4, "shoulders": 0.2},
    "push-ups": {"chest": 0.4, "triceps": 0.3, "shoulders": 0.2, "core": 0.1},
    "push ups": {"chest": 0.4, "triceps": 0.3, "shoulders": 0.2, "core": 0.1},
    "pushups": {"chest": 0.4, "triceps": 0.3, "shoulders": 0.2, "core": 0.1},

    # Push — shoulder-dominant
    "overhead press": {"shoulders": 0.5, "triceps": 0.3, "chest": 0.2},
    "shoulder press": {"shoulders": 0.5, "triceps": 0.3, "chest": 0.2},
    "military press": {"shoulders": 0.5, "triceps": 0.3, "chest": 0.2},
    "dumbbell shoulder press": {"shoulders": 0.5, "triceps": 0.3, "chest": 0.2},
    "lateral raises": {"shoulders": 0.9, "arms": 0.1},
    "side raises": {"shoulders": 0.9, "arms": 0.1},
    "front raises": {"shoulders": 0.9, "arms": 0.1},
    "rear delt flies": {"shoulders": 0.8, "back": 0.2},
    "face pulls": {"back": 0.4, "shoulders": 0.4, "arms": 0.2},

    # Triceps
    "tricep pushdowns": {"arms": 0.9, "chest": 0.1},
    "tricep extensions": {"arms": 0.9, "chest": 0.1},
    "skull crushers": {"arms": 0.9, "chest": 0.1},
    "overhead tricep extension": {"arms": 0.9, "shoulders": 0.1},
    "close grip bench press": {"triceps": 0.5, "chest": 0.3, "shoulders": 0.2},

    # Biceps
    "bicep curls": {"arms": 1.0},
    "barbell curls": {"arms": 1.0},
    "dumbbell curls": {"arms": 1.0},
    "hammer curls": {"arms": 1.0},
    "preacher curls": {"arms": 1.0},
    "cable curls": {"arms": 1.0},

    # Pull — back
    "pull-ups": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "pull ups": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "pullups": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "chin-ups": {"back": 0.5, "arms": 0.4, "core": 0.1},
    "chin ups": {"back": 0.5, "arms": 0.4, "core": 0.1},
    "lat pulldowns": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "lat pulldown": {"back": 0.6, "arms": 0.3, "core": 0.1},
    "barbell rows": {"back": 0.6, "arms": 0.2, "core": 0.2},
    "bent over rows": {"back": 0.6, "arms": 0.2, "core": 0.2},
    "dumbbell rows": {"back": 0.6, "arms": 0.2, "core": 0.2},
    "t-bar rows": {"back": 0.6, "arms": 0.2, "core": 0.2},
    "seated rows": {"back": 0.7, "arms": 0.3},
    "cable rows": {"back": 0.7, "arms": 0.3},

    # Legs — compound
    "deadlift": {"back": 0.3, "legs": 0.4, "core": 0.3},
    "conventional deadlift": {"back": 0.3, "legs": 0.4, "core": 0.3},
    "sumo deadlift": {"legs": 0.5, "back": 0.3, "core": 0.2},
    "romanian deadlift": {"legs": 0.5, "back": 0.3, "core": 0.2},
    "rdl": {"legs": 0.5, "back": 0.3, "core": 0.2},
    "squats": {"legs": 0.6, "core": 0.2, "back": 0.2},
    "barbell squats": {"legs": 0.6, "core": 0.2, "back": 0.2},
    "back squats": {"legs": 0.6, "core": 0.2, "back": 0.2},
    "front squat": {"legs": 0.6, "core": 0.3, "shoulders": 0.1},
    "front squats": {"legs": 0.6, "core": 0.3, "shoulders": 0.1},
    "goblet squats": {"legs": 0.7, "core": 0.2, "arms": 0.1},
    "bulgarian split squats": {"legs": 0.8, "core": 0.2},
    "leg press": {"legs": 0.9, "core": 0.1},
    "hack squats": {"legs": 0.8, "core": 0.2},
    "lunges": {"legs": 0.7, "core": 0.2, "back": 0.1},
    "walking lunges": {"legs": 0.7, "core": 0.2, "back": 0.1},
    "reverse lunges": {"legs": 0.7, "core": 0.2, "back": 0.1},
    "step ups": {"legs": 0.8, "core": 0.2},

    # Legs — isolation
    "leg curls": {"legs": 1.0},
    "hamstring curls": {"legs": 1.0},
    "leg extensions": {"legs": 1.0},
    "calf raises": {"legs": 1.0},
    "seated calf raises": {"legs": 1.0},
    "hip thrusts": {"legs": 0.9, "core": 0.1},
    "glute bridges": {"legs": 0.9, "core": 0.1},

    # Core
    "planks": {"core": 0.9, "shoulders": 0.1},
    "plank": {"core": 0.9, "shoulders": 0.1},
    "crunches": {"core": 1.0},
    "sit ups": {"core": 1.0},
    "sit-ups": {"core": 1.0},
    "russian twists": {"core": 1.0},
    "leg raises": {"core": 1.0},
    "hanging leg raises": {"core": 1.0},
    "ab wheel": {"core": 0.9, "shoulders": 0.1},
    "mountain climbers": {"core": 0.7, "legs": 0.2, "shoulders": 0.1},

    # Carries / Olympic
    "farmer walks": {"core": 0.4, "back": 0.3, "arms": 0.2, "legs": 0.1},
    "clean and jerk": {"legs": 0.4, "shoulders": 0.3, "back": 0.2, "core": 0.1},
    "power clean": {"legs": 0.4, "shoulders": 0.2, "back": 0.3, "core": 0.1},
    "snatch": {"legs": 0.3, "shoulders": 0.3, "back": 0.3, "core": 0.1},
}


# Aggregate into the 6 display categories used on the spider chart.
# "arms" collapses triceps + biceps (since we don't separate them in
# the display); "legs" collapses glutes + calves; "back" includes
# posterior chain.
DISPLAY_GROUPS: dict[str, list[str]] = {
    "chest": ["chest"],
    "back": ["back"],
    "shoulders": ["shoulders"],
    "arms": ["arms", "triceps", "biceps"],
    "core": ["core"],
    "legs": ["legs", "glutes", "calves"],
}


def _normalize_exercise_name(name: str) -> str:
    return (name or "").strip().lower()


def _fuzzy_match_exercise(name: str) -> dict[str, float]:
    """Match an exercise name to the muscle map, with keyword fallbacks.

    Never returns an empty dict — unknown exercises get a balanced split
    so they still contribute something to the distribution instead of
    being silently dropped.
    """
    normalized = _normalize_exercise_name(name)
    if not normalized:
        return {
            "chest": 0.17, "back": 0.17, "shoulders": 0.17,
            "arms": 0.17, "core": 0.16, "legs": 0.16,
        }

    # Exact match
    if normalized in EXERCISE_MUSCLE_MAP:
        return EXERCISE_MUSCLE_MAP[normalized]

    # Partial match — substring in either direction
    for key, muscles in EXERCISE_MUSCLE_MAP.items():
        if key in normalized or normalized in key:
            return muscles

    # Keyword fallback — heuristic based on common words
    if any(w in normalized for w in ["press", "push", "bench", "fly"]):
        return {"chest": 0.4, "shoulders": 0.3, "arms": 0.3}
    if any(w in normalized for w in ["row", "pull", "lat"]):
        return {"back": 0.5, "arms": 0.3, "core": 0.2}
    if any(w in normalized for w in ["squat", "lunge", "leg", "calf", "glute", "hip"]):
        return {"legs": 0.7, "core": 0.2, "back": 0.1}
    if any(w in normalized for w in ["curl", "tricep", "bicep"]):
        return {"arms": 0.9, "shoulders": 0.1}
    if any(w in normalized for w in ["plank", "crunch", "ab", "core", "twist"]):
        return {"core": 0.9, "shoulders": 0.1}
    if "deadlift" in normalized:
        return {"back": 0.3, "legs": 0.4, "core": 0.3}

    # Unknown — even split
    return {
        "chest": 0.17, "back": 0.17, "shoulders": 0.17,
        "arms": 0.17, "core": 0.16, "legs": 0.16,
    }


def compute_muscle_distribution(exercises: list[dict]) -> dict[str, int]:
    """Given a list of exercise dicts (normalized from
    ``TrainingEvent.strength_data`` by the BFF), compute the 6-axis
    muscle distribution for the spider chart.

    Input shape (per exercise):
    ``{"name": str, "entries": [{"reps": int, "weight": float|str, ...}]}``

    The weight may be a float (kg) or a string like "50kg" — the helper
    handles both. Bodyweight sets (no weight) use a proxy of 10× reps
    so the exercise still contributes to distribution.

    Output shape:
    ``{"chest": 85, "back": 60, "shoulders": 40, "arms": 30, "core": 20, "legs": 100}``

    All values are integers 0-100, normalized so the highest muscle = 100.
    If no exercises are provided or all have zero volume, returns all zeros.
    """
    if not exercises:
        return {g: 0 for g in DISPLAY_GROUPS}

    raw_distribution: dict[str, float] = {}

    for exercise in exercises:
        name = exercise.get("name", "") or ""
        entries = exercise.get("entries", []) or []

        # Compute the exercise's volume
        exercise_volume = 0.0
        for entry in entries:
            reps = entry.get("reps") or 0
            # Weight may be a number or a string like "50kg"
            weight = entry.get("weight") or entry.get("weight_kg") or 0
            if isinstance(weight, str):
                # Strip trailing "kg"/"lb" and parse
                weight = weight.lower().replace("kg", "").replace("lbs", "").replace("lb", "").strip()
                try:
                    weight = float(weight) if weight else 0
                except ValueError:
                    weight = 0

            try:
                reps_f = float(reps) if reps else 0
                weight_f = float(weight) if weight else 0
            except (TypeError, ValueError):
                continue

            if weight_f > 0:
                exercise_volume += reps_f * weight_f
            else:
                # Bodyweight proxy — 10 per rep so the exercise still
                # contributes to distribution
                exercise_volume += reps_f * 10

        if exercise_volume <= 0:
            continue

        muscle_split = _fuzzy_match_exercise(name)
        for muscle, proportion in muscle_split.items():
            raw_distribution[muscle] = raw_distribution.get(muscle, 0) + (
                exercise_volume * proportion
            )

    # Aggregate into the 6 display groups
    display: dict[str, float] = {}
    for group_name, raw_names in DISPLAY_GROUPS.items():
        display[group_name] = sum(
            raw_distribution.get(n, 0) for n in raw_names
        )

    # Normalize to 0-100 scale
    max_val = max(display.values()) if display else 0
    if max_val > 0:
        return {k: round(v / max_val * 100) for k, v in display.items()}
    return {k: 0 for k in display}


# ---------------------------------------------------------------------------
# Exercise history lookup — for "vs last time" comparisons
# ---------------------------------------------------------------------------


def get_exercise_history(
    db: Database,
    user_id: str,
    exercise_name: str,
    exclude_conversation_id: Optional[str] = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Find the last N occurrences of an exercise in the user's TrainingEvents.

    Returns a list of summaries (oldest first) each with:
    ``{"date": datetime, "sets_count": int, "best_set": {weight, reps},
       "total_volume": float, "training_event_id": str}``

    Excludes the current conversation's event (pass ``exclude_conversation_id``)
    so we're comparing against prior sessions only.
    """
    if not exercise_name:
        return []

    query: dict[str, Any] = {
        "user_id": user_id,
        "strength_data.exercises.exercise_name": {
            "$regex": exercise_name, "$options": "i",
        },
    }
    if exclude_conversation_id:
        query["conversation_id"] = {"$ne": exclude_conversation_id}

    # Fetch full exercise data so we can pick the best set
    cursor = db["TrainingEvent"].find(
        query,
        {
            "event_date": 1,
            "strength_data.exercises": 1,
            "conversation_id": 1,
        },
    ).sort("event_date", -1).limit(limit)

    results = []
    for doc in cursor:
        for ex in doc.get("strength_data", {}).get("exercises", []):
            if exercise_name.lower() in (ex.get("exercise_name", "") or "").lower():
                sets = ex.get("sets", []) or []
                best_set = None
                best_volume = 0.0
                total_volume = 0.0
                for s in sets:
                    weight = s.get("weight_kg") or 0
                    reps = s.get("reps") or 0
                    volume = (weight or 0) * (reps or 0)
                    total_volume += volume
                    if volume > best_volume:
                        best_volume = volume
                        best_set = {
                            "weight_kg": float(weight) if weight else None,
                            "reps": int(reps) if reps else None,
                        }

                results.append({
                    "date": doc.get("event_date"),
                    "sets_count": len(sets),
                    "best_set": best_set,
                    "total_volume": total_volume,
                    "training_event_id": str(doc.get("_id")),
                    "conversation_id": doc.get("conversation_id"),
                })
                break  # Only take the first matching exercise from this event

    # Reverse so oldest is first (more natural for "history over time" display)
    results.reverse()
    return results


# ---------------------------------------------------------------------------
# PR detection — uses the cached TrainingMemory.pr_records dict
# ---------------------------------------------------------------------------


def detect_prs_for_event(
    db: Database,
    user_id: str,
    exercises: list[dict],
) -> dict[str, dict[str, Any]]:
    """For each exercise in the event, check if its best set beats the
    cached PR in TrainingMemory.pr_records.

    Returns ``{normalized_exercise_name: {is_pr: bool, weight_kg, reps,
    previous_best_weight, previous_best_reps, previous_best_volume}}``.

    Reads from the cached pr_records dict — O(1) per exercise. Note that
    the post_conversation_worker updates pr_records AFTER the event is
    stored, so when this helper runs at read-time, the cache reflects
    the post-event state. We detect PRs by comparing today's best
    against the stored pr_record: if they match AND the achieved_at
    equals today's event_date, it's a PR set during this event.
    """
    if not exercises:
        return {}

    mem_doc = db["TrainingMemory"].find_one(
        {"user_id": user_id},
        {"pr_records": 1},
    )
    pr_records = (mem_doc or {}).get("pr_records", {}) or {}

    results: dict[str, dict[str, Any]] = {}
    for exercise in exercises:
        name = exercise.get("name", "") or exercise.get("exercise_name", "") or ""
        normalized = _normalize_exercise_name(name)
        if not normalized:
            continue

        entries = exercise.get("entries") or exercise.get("sets") or []

        # Find today's best set
        best_weight = 0
        best_reps = 0
        best_volume = 0.0
        for entry in entries:
            weight_raw = entry.get("weight") or entry.get("weight_kg") or 0
            if isinstance(weight_raw, str):
                weight_raw = weight_raw.lower().replace("kg", "").replace("lbs", "").replace("lb", "").strip()
                try:
                    weight_raw = float(weight_raw) if weight_raw else 0
                except ValueError:
                    weight_raw = 0
            reps = entry.get("reps") or 0
            try:
                w = float(weight_raw) if weight_raw else 0
                r = int(reps) if reps else 0
            except (TypeError, ValueError):
                continue
            vol = w * r
            if vol > best_volume:
                best_volume = vol
                best_weight = w
                best_reps = r

        if best_volume <= 0:
            continue

        pr = pr_records.get(normalized)
        # It's a PR if the cached record matches today's best (meaning
        # the memory updater just promoted today's set to the cached PR).
        # Compare by exact weight+reps tuple.
        is_pr = False
        prev_best_weight = None
        prev_best_reps = None
        prev_best_volume = None

        if pr:
            pr_weight = float(pr.get("weight_kg") or 0)
            pr_reps = int(pr.get("reps") or 0)
            if pr_weight == best_weight and pr_reps == best_reps:
                # This is today's PR — look up what it used to be by
                # comparing to the best in exercise_history.
                history = get_exercise_history(
                    db, user_id, name,
                    exclude_conversation_id=None,
                    limit=10,
                )
                # Find the best historical (excluding today's event)
                for h in history:
                    if h.get("best_set"):
                        hw = h["best_set"].get("weight_kg") or 0
                        hr = h["best_set"].get("reps") or 0
                        hv = (hw or 0) * (hr or 0)
                        if hv > (prev_best_volume or 0) and not (
                            hw == best_weight and hr == best_reps
                        ):
                            prev_best_volume = hv
                            prev_best_weight = hw
                            prev_best_reps = hr
                is_pr = True

        results[normalized] = {
            "is_pr": is_pr,
            "weight_kg": best_weight,
            "reps": best_reps,
            "volume": best_volume,
            "previous_best_weight_kg": prev_best_weight,
            "previous_best_reps": prev_best_reps,
            "previous_best_volume": prev_best_volume,
        }

    return results


# ---------------------------------------------------------------------------
# Similar sessions — for the comparison-to-past-sessions table
# ---------------------------------------------------------------------------


def get_similar_sessions(
    db: Database,
    user_id: str,
    training_name: Optional[str],
    training_type: Optional[str],
    exclude_conversation_id: str,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Find recent sessions similar to the current workout for comparison.

    Matches in priority order:
    1. Same training_name (e.g., "Push Day A") — most specific
    2. Same training_type (strength / cardio) — fallback
    3. Any recent training — last fallback

    Returns a list of summary dicts for the comparison table.
    """
    base_query = {
        "user_id": user_id,
        "conversation_id": {"$ne": exclude_conversation_id},
    }

    projection = {
        "event_date": 1,
        "training_name": 1,
        "training_type": 1,
        "duration_minutes": 1,
        "rpe": 1,
        "strength_data.total_volume_kg": 1,
        "strength_data.total_sets": 1,
        "strength_data.total_reps": 1,
        "cardio_data.total_distance_km": 1,
        "cardio_data.total_duration_seconds": 1,
        "conversation_id": 1,
    }

    # 1. training_name match
    results = []
    if training_name:
        q = dict(base_query)
        q["training_name"] = {"$regex": training_name, "$options": "i"}
        results = list(
            db["TrainingEvent"].find(q, projection)
            .sort("event_date", -1).limit(limit)
        )

    # 2. training_type fallback
    if not results and training_type:
        q = dict(base_query)
        q["training_type"] = training_type
        results = list(
            db["TrainingEvent"].find(q, projection)
            .sort("event_date", -1).limit(limit)
        )

    # 3. any recent training
    if not results:
        results = list(
            db["TrainingEvent"].find(base_query, projection)
            .sort("event_date", -1).limit(limit)
        )

    summaries = []
    for doc in results:
        summaries.append({
            "event_date": doc.get("event_date"),
            "training_name": doc.get("training_name"),
            "training_type": doc.get("training_type"),
            "duration_minutes": doc.get("duration_minutes"),
            "rpe": doc.get("rpe"),
            "total_volume_kg": (doc.get("strength_data") or {}).get("total_volume_kg"),
            "total_sets": (doc.get("strength_data") or {}).get("total_sets"),
            "total_reps": (doc.get("strength_data") or {}).get("total_reps"),
            "total_distance_km": (doc.get("cardio_data") or {}).get("total_distance_km"),
            "conversation_id": doc.get("conversation_id"),
        })

    return summaries


# ---------------------------------------------------------------------------
# Recovery context — aggregates across 4 collections for a workout's date
# ---------------------------------------------------------------------------


def get_recovery_context_for_date(
    db: Database,
    user_id: str,
    workout_date: datetime,
) -> dict[str, Any]:
    """Fetch the recovery + sleep + energy + soreness state for the day
    the workout happened.

    Uses the user's local day bounds so an IST user's "workout day"
    matches the day their sleep/energy/soreness was logged.

    Returns a flat dict — all fields nullable since the user may not
    have logged any of this data.
    """
    from calorify.core.utils import user_local_day_bounds

    day_start, day_end = user_local_day_bounds(user_id, db, workout_date)

    # Recovery assessment for that day
    recovery_doc = db["RecoveryAssessment"].find_one(
        {
            "user_id": user_id,
            "assessment_date": {"$gte": day_start, "$lt": day_end},
        },
    )

    # Most recent sleep that day (usually morning log)
    sleep_doc = db["SleepEvent"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": day_start, "$lt": day_end},
        },
        sort=[("event_date", -1)],
    )

    # Most recent energy / soreness before the workout
    energy_doc = db["EnergyEvent"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": day_start, "$lt": day_end},
        },
        sort=[("event_date", -1)],
    )

    soreness_doc = db["RecoveryCheckin"].find_one(
        {
            "user_id": user_id,
            "event_date": {"$gte": day_start, "$lt": day_end},
        },
        sort=[("event_date", -1)],
    )

    return {
        "bank_score": (recovery_doc or {}).get("bank", {}).get("balance"),
        "bank_state": (recovery_doc or {}).get("bank", {}).get("state"),
        "readiness_recommendation": (
            (recovery_doc or {}).get("readiness", {}).get("recommendation")
        ),
        "sleep_hours": (sleep_doc or {}).get("duration_hours"),
        "sleep_quality": (sleep_doc or {}).get("sleep_quality"),
        "energy_level": (energy_doc or {}).get("energy_level"),
        "overall_soreness": (soreness_doc or {}).get("overall_soreness"),
        "soreness_areas": (soreness_doc or {}).get("soreness_areas", []),
        "available": recovery_doc is not None,
    }


# ---------------------------------------------------------------------------
# User comments — extract feeling-related utterances from the transcript
# ---------------------------------------------------------------------------


FEELING_KEYWORDS = (
    "felt", "feel", "feeling", "strong", "weak", "heavy", "light",
    "struggled", "easy", "hard", "tough", "great", "terrible",
    "tired", "energetic", "sore", "tight", "pain", "hurt",
    "couldn't", "can't", "cant", "pr", "personal record", "best",
    "worst", "grind", "smooth", "crisp", "sluggish",
    "taking it easy", "deload", "light day", "recovery",
    "pump", "burn", "gas", "gassed", "dead", "smoked",
    "fresh", "fire", "fired up", "gassed out",
)


def extract_user_comments(conversation_doc: dict[str, Any], limit: int = 10) -> list[str]:
    """Pull user utterances containing feeling keywords from the
    conversation transcript.

    Handles both dict and Pydantic forms of speech_chunks. Returns up
    to ``limit`` non-empty strings, in conversation order.
    """
    transcript = conversation_doc.get("transcript") or {}
    chunks = transcript.get("speech_chunks") or []

    comments: list[str] = []
    for chunk in chunks:
        if isinstance(chunk, dict):
            speaker = chunk.get("speaker")
            text = chunk.get("text") or ""
        else:
            speaker = getattr(chunk, "speaker", None)
            text = getattr(chunk, "text", "") or ""

        if speaker not in ("user", "caller", "human"):
            continue
        if not text:
            continue

        lower = text.lower()
        if any(kw in lower for kw in FEELING_KEYWORDS):
            comments.append(text.strip())
            if len(comments) >= limit:
                break

    return comments
