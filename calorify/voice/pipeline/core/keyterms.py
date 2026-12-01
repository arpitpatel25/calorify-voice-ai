"""Per-session STT keyterm bias computation.

Replaces the global `DEFAULT_BATCH_KEYTERMS` list with a tight, context-aware
list per session. The default list (`config.DEFAULT_BATCH_KEYTERMS`) is the
floor — universally useful terms that appear in nearly every voice utterance
about food or workouts. Per-session additions come from:

  - Workout assist mode: the exercises in the user's selected routine.
  - Workout (any mode): the user's most-frequent exercises from the past
    30 days of training events (capped at 10 to avoid bloating the bias list).
  - Nutrition mode: a small list of common food-tracking terms that used to
    live in the global default.

This narrows STT's bias toward terms the user actually uses, sharply reducing
false positives like "front squat" being mis-recognised mid push-ups when
"front squat" isn't even in the user's routine. See
docs/VOICE_ASSIST_FIXES.md issues #76 / #77.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from calorify.voice.pipeline.core.config import DEFAULT_BATCH_KEYTERMS

logger = logging.getLogger(__name__)


# Workout-mode disambiguation keyterms — exercise names + weight/set/time
# phrases + workout terminology. Biased on every workout session regardless
# of whether they appear in the user's routine; context-aware decoding on
# the STT side (ElevenLabs Scribe v2) means biasing a term we don't end up
# saying is essentially free — the model only applies the bias when the
# surrounding audio supports it.
#
# ElevenLabs Scribe v2 batch cap = 1000 keyterms, 50 chars each.
# https://elevenlabs.io/docs/cookbooks/speech-to-text/keyterm-prompting
#
# This list is heavy by design. PR #116 review (Arpit) settled the strategy:
# at 1000-cap headroom, aggressive coverage beats minimal-representative.
WORKOUT_DISAMBIGUATION_KEYTERMS: list[str] = [
    # ---- Pressing ----
    "Bench Press", "Incline Bench Press", "Decline Bench Press",
    "Close Grip Bench Press", "Dumbbell Bench Press", "Dumbbell Press",
    "Overhead Press", "Military Press", "Shoulder Press",
    "Arnold Press", "Landmine Press", "French Press",
    # ---- Squat family ----
    "Squat", "Squats", "Back Squat", "Front Squat", "Goblet Squat",
    "Hack Squat", "Bulgarian Split Squat", "Box Squat", "Pause Squat",
    # ---- Hinge / posterior chain ----
    "Deadlift", "Romanian Deadlift", "Sumo Deadlift", "Conventional Deadlift",
    "Stiff Leg Deadlift", "Trap Bar Deadlift",
    "Hip Thrust", "Glute Bridge", "Good Morning", "Back Extension",
    # ---- Pull ----
    "Pull Up", "Pull Ups", "Chin Up", "Chin Ups",
    "Lat Pulldown", "Pulldown", "Cable Row", "Barbell Row",
    "Bent Over Row", "Dumbbell Row", "T-Bar Row", "Seated Row", "Pendlay Row",
    "Face Pull", "Straight Arm Pulldown",
    # ---- Push (non-pressing) ----
    "Push Up", "Push Ups", "Dip", "Dips",
    "Tricep Extension", "Tricep Pushdown", "Skullcrusher",
    "Overhead Tricep Extension", "Diamond Push Up",
    # ---- Curl / biceps ----
    "Bicep Curl", "Barbell Curl", "Dumbbell Curl", "Hammer Curl",
    "Preacher Curl", "Concentration Curl", "Cable Curl",
    "Incline Curl", "Spider Curl", "21s",
    # ---- Legs (isolation + accessory) ----
    "Leg Press", "Leg Extension", "Leg Curl",
    "Lying Leg Curl", "Seated Leg Curl",
    "Standing Calf Raise", "Seated Calf Raise", "Calf Raise",
    "Lunge", "Walking Lunge", "Reverse Lunge", "Step Up",
    # ---- Core ----
    "Plank", "Side Plank", "Russian Twist", "Hanging Leg Raise",
    "Crunches", "Sit Ups", "Ab Wheel", "Hollow Hold",
    "Dead Bug", "Bird Dog", "V-Up",
    # ---- Cardio / conditioning ----
    "Treadmill", "Treadmill Walk", "Treadmill Run",
    "Stationary Bike", "Assault Bike", "Rowing Machine",
    "Elliptical", "Stair Climber", "Jump Rope",
    "Burpees", "Mountain Climbers", "Jumping Jacks",
    # ---- Weight phrases (kg) ----
    "5 kg", "10 kg", "15 kg", "20 kg", "25 kg", "30 kg", "35 kg",
    "40 kg", "45 kg", "50 kg", "55 kg", "60 kg", "65 kg", "70 kg",
    "75 kg", "80 kg", "85 kg", "90 kg", "95 kg", "100 kg",
    "110 kg", "120 kg", "130 kg", "140 kg", "150 kg",
    "160 kg", "170 kg", "180 kg", "200 kg",
    # ---- Weight phrases (lbs) ----
    "10 lbs", "15 lbs", "20 lbs", "25 lbs", "30 lbs", "35 lbs", "40 lbs",
    "45 lbs", "50 lbs", "55 lbs", "60 lbs", "65 lbs", "70 lbs", "75 lbs",
    "80 lbs", "85 lbs", "90 lbs", "95 lbs", "100 lbs",
    "110 lbs", "125 lbs", "135 lbs", "150 lbs", "175 lbs",
    "200 lbs", "225 lbs", "250 lbs", "275 lbs", "300 lbs",
    # ---- Set phrases ----
    "1 set", "2 sets", "3 sets", "4 sets", "5 sets",
    "6 sets", "7 sets", "8 sets", "9 sets", "10 sets",
    # ---- Time phrases ----
    "30 seconds", "45 seconds", "60 seconds", "90 seconds", "120 seconds",
    "1 minute", "2 minutes", "3 minutes", "4 minutes", "5 minutes",
    "6 minutes", "7 minutes", "8 minutes", "9 minutes", "10 minutes",
    # ---- RPE phrases ----
    "RPE 6", "RPE 7", "RPE 7.5", "RPE 8", "RPE 8.5", "RPE 9", "RPE 9.5", "RPE 10",
    # ---- Workout terminology ----
    "warmup", "warm-up", "working set", "drop set", "super set", "superset",
    "rest pause", "rest-pause", "AMRAP", "EMOM",
    "tempo", "eccentric", "concentric", "isometric",
    "RIR", "RPE", "1RM", "PR", "personal record",
    "failure", "to failure", "near failure",
    "routine", "workout", "session", "training",
]


# Common food / nutrition terms that STT routinely misrecognises. Used only
# in nutrition mode (not workout) to keep the workout-mode bias focused on
# exercise vocabulary.
NUTRITION_KEYTERMS: list[str] = [
    "oatmeal", "quinoa", "kimchi", "tempeh", "edamame",
    "avocado", "broccoli", "spinach", "salmon", "paneer",
    "chapati", "roti", "dal", "rajma", "chole", "biryani",
    "pasta", "burrito", "hummus", "falafel", "tofu",
    "whey protein", "creatine", "BCAA",
    "macros", "kcal", "calories", "carbs", "protein", "fats",
    "tablespoon", "teaspoon", "serving",
]


def compute_keyterms_for_session(
    *,
    user_id: str,
    mode_value: str,
    routine,
    db,
    user_history_limit: int = 10,
    user_history_days: int = 30,
) -> list[str]:
    """Build the per-session STT keyterm bias list.

    Args:
        user_id: The user owning the session.
        mode_value: Conversation mode string ("workout", "nutrition", etc.).
        routine: Optional routine object with `.blocks[].steps[].exercise_name`.
                 Pass None for freestyle / non-assist sessions.
        db: MongoDB connection (for user-history lookup).
        user_history_limit: Cap on user-history-derived exercise names.
        user_history_days: How far back to look for user's recent exercises.

    Returns:
        De-duplicated list of keyterms, floor first, then session-specific
        additions. Order is stable enough for log diffing across sessions.
    """
    keyterms: list[str] = list(DEFAULT_BATCH_KEYTERMS)

    if mode_value == "workout":
        # Disambiguation list — exercises STT commonly mangles, biased every
        # workout session regardless of routine.
        keyterms.extend(WORKOUT_DISAMBIGUATION_KEYTERMS)

        # Routine-derived exercise names (assist mode).
        if routine is not None:
            for block in getattr(routine, "blocks", []) or []:
                for step in getattr(block, "steps", []) or []:
                    name = getattr(step, "exercise_name", None)
                    if name:
                        keyterms.append(name)

        # User-history-derived exercise names (any workout mode).
        try:
            keyterms.extend(_top_exercises_for_user(
                user_id, db,
                limit=user_history_limit,
                days=user_history_days,
            ))
        except Exception:
            logger.warning(
                "[KEYTERMS] Failed to fetch user history for %s; "
                "falling back to floor + routine only",
                user_id, exc_info=True,
            )
    elif mode_value == "nutrition":
        keyterms.extend(NUTRITION_KEYTERMS)
    # Other modes (onboarding, recovery, etc.) just get the floor.

    # De-dupe preserving first-occurrence order.
    seen: set[str] = set()
    deduped: list[str] = []
    for k in keyterms:
        key = k.lower().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(k)

    logger.info(
        "[KEYTERMS] Computed %d keyterms for user=%s mode=%s routine=%s",
        len(deduped),
        user_id,
        mode_value,
        getattr(routine, "name", None) if routine else None,
    )
    return deduped


def _top_exercises_for_user(
    user_id: str,
    db,
    *,
    limit: int,
    days: int,
) -> list[str]:
    """Return the user's most-frequent exercise names from recent training events.

    Reads from the ``TrainingEvent`` collection. Counts occurrences across
    all strength exercises in events from the past ``days`` days. Returns
    up to ``limit`` distinct names, ordered by frequency (descending).

    Returns an empty list if the user has no training history or the
    collection isn't accessible. Errors are swallowed by the caller.
    """
    if db is None or limit <= 0:
        return []

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    counts: dict[str, int] = {}
    cursor = db.TrainingEvent.find(
        {
            "user_id": user_id,
            "event_at": {"$gte": cutoff},
        },
        # Project only what we need.
        {"strength.exercises.exercise_name": 1, "_id": 0},
    )
    for doc in cursor:
        strength = doc.get("strength") or {}
        for ex in strength.get("exercises") or []:
            name = (ex.get("exercise_name") or "").strip()
            if name:
                counts[name] = counts.get(name, 0) + 1

    # Sort by count desc, then alphabetically for stable order.
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [name for name, _ in ranked[:limit]]
