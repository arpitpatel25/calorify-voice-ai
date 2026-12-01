"""
Seed data for Recovery Engine tests.

Four personas with realistic multi-day data:

1. Sarah — Intermediate female lifter, PPL split, 3 years, luteal phase,
   sleep debt, heavy legs yesterday. Tests: menstrual modifier, sleep debt,
   per-body-area readiness, self-report contradiction.

2. Jake — Beginner, 2 months gym, sparse data, inconsistent sleep.
   Tests: beginner handling, data sparsity, weak bank / high bleed.

3. Marcus — Advanced marathon runner, 6 years, training for Boston Marathon.
   Tests: endurance athlete, accumulation phase, peak day, cardio sub-account.

4. Emma — Recreational CrossFit, 1.5 years, declining energy, shoulder issue,
   weekend alcohol. Tests: mixed modality, injury flag, alcohol impact, deload signal.

All timestamps are fixed relative to NOW anchor.
NOW = March 25, 2026, 8:00 AM UTC (simulated morning assessment time).
Nightly job runs at NOW - 10 hours (March 24, 10:00 PM UTC).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.database import Database

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fixed timestamp anchor
# ---------------------------------------------------------------------------

# Morning assessment time
NOW = datetime(2026, 3, 25, 8, 0, 0, tzinfo=timezone.utc)

# Nightly job time (previous evening)
NIGHTLY_TIME = datetime(2026, 3, 24, 22, 0, 0, tzinfo=timezone.utc)


def _day(n: int, hour: int = 12) -> datetime:
    """Return a UTC datetime N days before NOW at given hour."""
    return NOW - timedelta(days=n, hours=NOW.hour - hour)


# ---------------------------------------------------------------------------
# User IDs
# ---------------------------------------------------------------------------

SARAH_ID = "test_recovery_sarah_001"
JAKE_ID = "test_recovery_jake_001"
MARCUS_ID = "test_recovery_marcus_001"
EMMA_ID = "test_recovery_emma_001"


# ===================================================================
# Shared Helpers
# ===================================================================


def _create_voice_ai_memory(
    db: Database,
    user_id: str,
    name: str,
    age: int,
    gender: str,
    training_style: str,
    **extra_profile: Any,
) -> None:
    """Create VoiceAIMemory for a user."""
    db["VoiceAIMemory"].insert_one({
        "user_id": user_id,
        "user_profile": {
            "name": name,
            "age": age,
            "gender": gender,
            "timezone": "America/New_York",
            **extra_profile,
        },
        "preferences": {
            "training": {"training_style": training_style},
        },
        "goals": {"specific_goals": []},
        "recent_mentions": [],
        "onboarding": {"completed": True},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=1),
    })


def _create_recovery_baseline(
    db: Database,
    user_id: str,
    fingerprint: dict[str, Any],
) -> None:
    """Create RecoveryEngineBaseline with onboarding complete."""
    db["RecoveryEngineBaseline"].insert_one({
        "user_id": user_id,
        "fingerprint": {
            **fingerprint,
            "last_updated": NOW - timedelta(days=1),
            "confidence": "established",
        },
        "pre_computed": None,  # Will be filled by nightly job
        "onboarding_complete": True,
        "onboarding_answers": {
            "training_age": fingerprint.get("training_age", "intermediate"),
            "sleep_hours": "7",
            "recovery_speed": "2-3 days",
        },
        "created_at": NOW - timedelta(days=30),
        "updated_at": NOW - timedelta(days=1),
    })


# ===================================================================
# Persona 1: Sarah — Intermediate Female Lifter
# ===================================================================


def seed_sarah(db: Database) -> dict[str, int]:
    """Seed Sarah: intermediate female lifter, PPL, 3 years, luteal phase.

    14 days of data. Currently in luteal phase (day 20).
    Last 3 nights: 5.5h, 6h, 5.5h (sleep debt building).
    Yesterday: heavy leg day (squats, RDL, leg press) RPE 9.
    Today: reports "tired but can push through", energy 4/10.
    """
    counts: dict[str, int] = {}

    _create_voice_ai_memory(
        db, SARAH_ID, "Sarah", 28, "female",
        training_style="PPL split",
        fitness_level="intermediate",
        training_experience_years=3,
    )

    _create_recovery_baseline(db, SARAH_ID, {
        "deposit_rate": "moderate",
        "debt_tolerance": "moderate",
        "recovery_curve_shape": "steady",
        "sleep_sensitivity": "sensitive",
        "systemic_bleed_rate": "moderate",
        "bank_strength": "developing",
        "training_age": "intermediate",
        "stress_sensitivity": "moderate",
        "plateau_threshold_weeks": 4,
    })

    # --- Training events (14 days, PPL Mon/Wed/Fri) ---
    training = []

    # Week 2 (8-14 days ago)
    training.append({
        "user_id": SARAH_ID, "event_date": _day(13, 7), "module": "training",
        "source": "voice_conversation", "training_type": "strength",
        "training_name": "Push Day", "duration_minutes": 55, "rpe": 7,
        "strength_data": {"exercises": [
            {"exercise_name": "Bench Press", "sets": [{"reps": 8, "weight_kg": 40}] * 4},
            {"exercise_name": "Overhead Press", "sets": [{"reps": 8, "weight_kg": 25}] * 3},
            {"exercise_name": "Tricep Pushdowns", "sets": [{"reps": 15}] * 3},
        ], "total_volume_kg": 2375},
        "created_at": _day(13, 7),
    })
    training.append({
        "user_id": SARAH_ID, "event_date": _day(11, 7), "module": "training",
        "source": "voice_conversation", "training_type": "strength",
        "training_name": "Pull Day", "duration_minutes": 60, "rpe": 7,
        "strength_data": {"exercises": [
            {"exercise_name": "Deadlift", "sets": [{"reps": 5, "weight_kg": 70}] * 3},
            {"exercise_name": "Barbell Rows", "sets": [{"reps": 8, "weight_kg": 35}] * 4},
            {"exercise_name": "Bicep Curls", "sets": [{"reps": 12, "weight_kg": 8}] * 3},
        ], "total_volume_kg": 2458},
        "created_at": _day(11, 7),
    })
    training.append({
        "user_id": SARAH_ID, "event_date": _day(9, 7), "module": "training",
        "source": "voice_conversation", "training_type": "strength",
        "training_name": "Leg Day", "duration_minutes": 65, "rpe": 8,
        "strength_data": {"exercises": [
            {"exercise_name": "Squats", "sets": [{"reps": 8, "weight_kg": 55}] * 4},
            {"exercise_name": "Romanian Deadlift", "sets": [{"reps": 10, "weight_kg": 45}] * 3},
            {"exercise_name": "Leg Press", "sets": [{"reps": 12, "weight_kg": 90}] * 3},
        ], "total_volume_kg": 5350},
        "created_at": _day(9, 7),
    })

    # Week 1 (1-7 days ago)
    training.append({
        "user_id": SARAH_ID, "event_date": _day(6, 7), "module": "training",
        "source": "voice_conversation", "training_type": "strength",
        "training_name": "Push Day", "duration_minutes": 55, "rpe": 7,
        "strength_data": {"exercises": [
            {"exercise_name": "Bench Press", "sets": [{"reps": 8, "weight_kg": 42.5}] * 4},
            {"exercise_name": "Overhead Press", "sets": [{"reps": 8, "weight_kg": 25}] * 3},
            {"exercise_name": "Lateral Raises", "sets": [{"reps": 15, "weight_kg": 6}] * 3},
        ], "total_volume_kg": 2230},
        "created_at": _day(6, 7),
    })
    training.append({
        "user_id": SARAH_ID, "event_date": _day(4, 7), "module": "training",
        "source": "voice_conversation", "training_type": "strength",
        "training_name": "Pull Day", "duration_minutes": 55, "rpe": 8,
        "strength_data": {"exercises": [
            {"exercise_name": "Deadlift", "sets": [{"reps": 5, "weight_kg": 72.5}] * 3},
            {"exercise_name": "Lat Pulldowns", "sets": [{"reps": 10, "weight_kg": 40}] * 4},
            {"exercise_name": "Face Pulls", "sets": [{"reps": 15, "weight_kg": 10}] * 3},
        ], "total_volume_kg": 2837},
        "created_at": _day(4, 7),
    })
    # Yesterday — HEAVY LEG DAY (RPE 9) — key for test
    training.append({
        "user_id": SARAH_ID, "event_date": _day(1, 7), "module": "training",
        "source": "voice_conversation", "training_type": "strength",
        "training_name": "Leg Day", "duration_minutes": 70, "rpe": 9,
        "performance_quality": "okay",
        "strength_data": {"exercises": [
            {"exercise_name": "Squats", "sets": [{"reps": 8, "weight_kg": 60}] * 4},
            {"exercise_name": "Romanian Deadlift", "sets": [{"reps": 10, "weight_kg": 50}] * 3},
            {"exercise_name": "Leg Press", "sets": [{"reps": 12, "weight_kg": 100}] * 3},
            {"exercise_name": "Walking Lunges", "sets": [{"reps": 12, "weight_kg": 16}] * 3},
        ], "total_volume_kg": 6496},
        "created_at": _day(1, 7),
    })

    db["TrainingEvent"].insert_many(training)
    counts["TrainingEvent"] = len(training)

    # --- Sleep events (14 days) ---
    sleep = []
    sleep_pattern = [
        (14, 7.0, 7), (13, 7.5, 8), (12, 7.0, 7), (11, 6.5, 6),
        (10, 7.0, 7), (9, 7.5, 8), (8, 7.0, 7), (7, 6.0, 5),
        (6, 7.0, 7), (5, 7.5, 8), (4, 7.0, 7),
        (3, 5.5, 4), (2, 6.0, 5), (1, 5.5, 4),  # Sleep debt last 3 nights
    ]
    for days_ago, duration, quality in sleep_pattern:
        sleep.append({
            "user_id": SARAH_ID, "event_date": _day(days_ago, 7),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": duration, "sleep_quality": quality,
            "bedtime": "11:00 PM", "wake_time": "6:00 AM",
            "created_at": _day(days_ago, 7),
        })
    # TODAY's sleep (the trigger)
    sleep.append({
        "user_id": SARAH_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 5.5, "sleep_quality": 3,
        "bedtime": "12:30 AM", "wake_time": "6:00 AM",
        "time_to_fall_asleep_minutes": 30,
        "created_at": NOW,
    })
    db["SleepEvent"].insert_many(sleep)
    counts["SleepEvent"] = len(sleep)

    # --- Energy events (7 days) ---
    energy = []
    energy_levels = [(7, 7), (6, 7), (5, 8), (4, 6), (3, 5), (2, 5), (1, 4)]
    for days_ago, level in energy_levels:
        energy.append({
            "user_id": SARAH_ID, "event_date": _day(days_ago, 9),
            "module": "energy", "source": "voice_conversation",
            "energy_level": level, "created_at": _day(days_ago, 9),
        })
    # Today's energy
    energy.append({
        "user_id": SARAH_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 4, "created_at": NOW,
    })
    db["EnergyEvent"].insert_many(energy)
    counts["EnergyEvent"] = len(energy)

    # --- Nutrition (7 days, consistent ~140g protein) ---
    nutrition = []
    for days_ago in range(1, 8):
        nutrition.append({
            "user_id": SARAH_ID, "event_date": _day(days_ago, 12),
            "module": "nutrition", "source": "voice_conversation",
            "meal_type": "dinner",
            "total_calories": 1900 + (days_ago % 3) * 100,
            "total_protein_g": 135 + (days_ago % 4) * 5,
            "created_at": _day(days_ago, 12),
        })
    db["CalorieEvent"].insert_many(nutrition)
    counts["CalorieEvent"] = len(nutrition)

    # --- Recovery check-in (yesterday, after leg day) ---
    db["RecoveryCheckin"].insert_one({
        "user_id": SARAH_ID, "event_date": _day(1, 18),
        "module": "recovery", "source": "voice_conversation",
        "overall_soreness": 6, "overall_fatigue": 7,
        "readiness_to_train": 5,
        "soreness_areas": [
            {"body_part": "legs", "severity": 7, "type": "doms"},
            {"body_part": "glutes", "severity": 5, "type": "doms"},
        ],
        "created_at": _day(1, 18),
    })
    counts["RecoveryCheckin"] = 1

    # --- Menstrual cycle (luteal phase, day 20) ---
    db["MenstrualCycleEvent"].insert_one({
        "user_id": SARAH_ID,
        "event_date": NOW - timedelta(days=20),
        "module": "menstrual_cycle", "source": "voice_conversation",
        "event_type": "period_start",
        "created_at": NOW - timedelta(days=20),
    })
    counts["MenstrualCycleEvent"] = 1

    # --- Mental state (work stress mentioned twice) ---
    for days_ago in [3, 5]:
        db["MentalStateEvent"].insert_one({
            "user_id": SARAH_ID, "event_date": _day(days_ago, 10),
            "module": "mental_state", "source": "voice_conversation",
            "stress_level": 7, "mood": 5, "motivation_level": 5,
            "created_at": _day(days_ago, 10),
        })
    counts["MentalStateEvent"] = 2

    total = sum(counts.values())
    logger.info("Seeded %d documents for Sarah: %s", total, counts)
    return counts


# ===================================================================
# Persona 2: Jake — Beginner
# ===================================================================


def seed_jake(db: Database) -> dict[str, int]:
    """Seed Jake: beginner, 2 months gym, sparse data.

    10 days of data with gaps. 3x/week full body. Inconsistent sleep.
    Low protein (~80g). Several days without logging.
    Today: slept 7h, energy 6/10, trained yesterday (full body RPE 7).
    """
    counts: dict[str, int] = {}

    _create_voice_ai_memory(
        db, JAKE_ID, "Jake", 24, "male",
        training_style="general fitness",
        fitness_level="beginner",
        training_experience_years=0.17,
    )

    _create_recovery_baseline(db, JAKE_ID, {
        "deposit_rate": "slow",
        "debt_tolerance": "low",
        "recovery_curve_shape": "slow_start",
        "sleep_sensitivity": "moderate",
        "systemic_bleed_rate": "high",
        "bank_strength": "weak",
        "training_age": "beginner",
        "stress_sensitivity": "moderate",
        "plateau_threshold_weeks": 4,
    })

    # --- Training (sparse — 3x/week but missed some) ---
    training = []
    # Only 4 sessions in 10 days (missed some)
    for days_ago, name in [(8, "Full Body"), (6, "Full Body"), (3, "Full Body"), (1, "Full Body")]:
        training.append({
            "user_id": JAKE_ID, "event_date": _day(days_ago, 18),
            "module": "training", "source": "voice_conversation",
            "training_type": "strength", "training_name": name,
            "duration_minutes": 45, "rpe": 7,
            "strength_data": {"exercises": [
                {"exercise_name": "Bench Press", "sets": [{"reps": 10, "weight_kg": 30}] * 3},
                {"exercise_name": "Squats", "sets": [{"reps": 10, "weight_kg": 40}] * 3},
                {"exercise_name": "Lat Pulldowns", "sets": [{"reps": 10, "weight_kg": 30}] * 3},
                {"exercise_name": "Shoulder Press", "sets": [{"reps": 10, "weight_kg": 15}] * 3},
            ], "total_volume_kg": 3450},
            "created_at": _day(days_ago, 18),
        })
    db["TrainingEvent"].insert_many(training)
    counts["TrainingEvent"] = len(training)

    # --- Sleep (inconsistent, some gaps) ---
    sleep = []
    # Only logged 6 of 10 days
    sleep_data = [(10, 5.5, 4), (8, 8.0, 8), (6, 5.0, 3), (4, 7.5, 7), (2, 6.0, 5), (1, 6.5, 6)]
    for days_ago, duration, quality in sleep_data:
        sleep.append({
            "user_id": JAKE_ID, "event_date": _day(days_ago, 7),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": duration, "sleep_quality": quality,
            "created_at": _day(days_ago, 7),
        })
    # Today's sleep
    sleep.append({
        "user_id": JAKE_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 7.0, "sleep_quality": 6,
        "created_at": NOW,
    })
    db["SleepEvent"].insert_many(sleep)
    counts["SleepEvent"] = len(sleep)

    # --- Energy (sparse) ---
    energy = []
    for days_ago, level in [(6, 5), (3, 6), (1, 5)]:
        energy.append({
            "user_id": JAKE_ID, "event_date": _day(days_ago, 9),
            "module": "energy", "source": "voice_conversation",
            "energy_level": level, "created_at": _day(days_ago, 9),
        })
    energy.append({
        "user_id": JAKE_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 6, "created_at": NOW,
    })
    db["EnergyEvent"].insert_many(energy)
    counts["EnergyEvent"] = len(energy)

    # --- Nutrition (sparse, low protein) ---
    for days_ago in [5, 3, 1]:
        db["CalorieEvent"].insert_one({
            "user_id": JAKE_ID, "event_date": _day(days_ago, 12),
            "module": "nutrition", "source": "voice_conversation",
            "total_calories": 1800, "total_protein_g": 75 + days_ago * 3,
            "created_at": _day(days_ago, 12),
        })
    counts["CalorieEvent"] = 3

    total = sum(counts.values())
    logger.info("Seeded %d documents for Jake: %s", total, counts)
    return counts


# ===================================================================
# Persona 3: Marcus — Advanced Marathon Runner
# ===================================================================


def seed_marcus(db: Database) -> dict[str, int]:
    """Seed Marcus: advanced marathon runner, 6 years, Boston Marathon in 6 weeks.

    14 days of data. 6 days/week running. Volume trending up (accumulation).
    Consistent 7.5h sleep. Well-logged nutrition.
    Yesterday: hard interval session (8x800m, RPE 9).
    Today: slept 8h, energy 7/10, legs feel "heavy but not sore."
    """
    counts: dict[str, int] = {}

    _create_voice_ai_memory(
        db, MARCUS_ID, "Marcus", 32, "male",
        training_style="marathon running",
        fitness_level="advanced",
        training_experience_years=6,
    )

    _create_recovery_baseline(db, MARCUS_ID, {
        "deposit_rate": "fast",
        "debt_tolerance": "high",
        "recovery_curve_shape": "fast_bounce",
        "sleep_sensitivity": "moderate",
        "systemic_bleed_rate": "low",
        "bank_strength": "strong",
        "training_age": "advanced",
        "stress_sensitivity": "resilient",
        "plateau_threshold_weeks": 4,
    })

    # --- Training (6 days/week, mix of easy/tempo/intervals/long) ---
    training = []
    # Week 2 schedule
    run_schedule_w2 = [
        (14, "Easy Run", 45, 5, 8.0), (13, "Tempo Run", 50, 7, 10.0),
        (12, "Easy Run", 40, 5, 7.0), (11, "Interval Session", 55, 8, 9.0),
        (10, "Easy Run", 35, 4, 6.0), (9, "Long Run", 120, 7, 22.0),
    ]
    # Week 1 schedule (volume slightly higher — accumulation)
    run_schedule_w1 = [
        (7, "Easy Run", 45, 5, 8.5), (6, "Tempo Run", 55, 8, 11.0),
        (5, "Easy Run", 40, 5, 7.5), (4, "Interval Session", 55, 8, 9.5),
        (3, "Easy Run", 40, 5, 7.0), (2, "Long Run", 130, 7, 24.0),
        # Yesterday — hard intervals
        (1, "Interval Session (8x800m)", 60, 9, 10.0),
    ]

    for schedule in [run_schedule_w2, run_schedule_w1]:
        for days_ago, name, duration, rpe, distance in schedule:
            training.append({
                "user_id": MARCUS_ID, "event_date": _day(days_ago, 6),
                "module": "training", "source": "voice_conversation",
                "training_type": "cardio", "training_name": name,
                "duration_minutes": duration, "rpe": rpe,
                "cardio_data": {
                    "segments": [{"activity": "running", "distance_km": distance}],
                    "total_distance_km": distance,
                    "total_duration_seconds": duration * 60,
                },
                "created_at": _day(days_ago, 6),
            })

    db["TrainingEvent"].insert_many(training)
    counts["TrainingEvent"] = len(training)

    # --- Sleep (consistent 7.5h) ---
    sleep = []
    for days_ago in range(1, 15):
        sleep.append({
            "user_id": MARCUS_ID, "event_date": _day(days_ago, 6),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": 7.5 if days_ago != 2 else 6.5,  # One shorter night after long run
            "sleep_quality": 8 if days_ago != 2 else 6,
            "created_at": _day(days_ago, 6),
        })
    # Today's sleep
    sleep.append({
        "user_id": MARCUS_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 8.0, "sleep_quality": 8,
        "created_at": NOW,
    })
    db["SleepEvent"].insert_many(sleep)
    counts["SleepEvent"] = len(sleep)

    # --- Energy ---
    energy = []
    for days_ago in range(1, 8):
        level = 7 if days_ago not in [2, 3] else 5  # Dip after long run
        energy.append({
            "user_id": MARCUS_ID, "event_date": _day(days_ago, 8),
            "module": "energy", "source": "voice_conversation",
            "energy_level": level, "created_at": _day(days_ago, 8),
        })
    energy.append({
        "user_id": MARCUS_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 7, "created_at": NOW,
    })
    db["EnergyEvent"].insert_many(energy)
    counts["EnergyEvent"] = len(energy)

    # --- Nutrition (well-logged, runner's diet) ---
    for days_ago in range(1, 8):
        db["CalorieEvent"].insert_one({
            "user_id": MARCUS_ID, "event_date": _day(days_ago, 12),
            "module": "nutrition", "source": "voice_conversation",
            "total_calories": 2500 + (100 if days_ago in [2, 9] else 0),
            "total_protein_g": 120,
            "created_at": _day(days_ago, 12),
        })
    counts["CalorieEvent"] = 7

    # --- Recovery check-in (legs heavy after intervals yesterday) ---
    db["RecoveryCheckin"].insert_one({
        "user_id": MARCUS_ID, "event_date": NOW,
        "module": "recovery", "source": "voice_conversation",
        "overall_soreness": 3, "overall_fatigue": 4,
        "readiness_to_train": 7,
        "soreness_areas": [
            {"body_part": "legs", "severity": 4, "type": "tightness"},
        ],
        "created_at": NOW,
    })
    counts["RecoveryCheckin"] = 1

    total = sum(counts.values())
    logger.info("Seeded %d documents for Marcus: %s", total, counts)
    return counts


# ===================================================================
# Persona 4: Emma — Recreational CrossFit
# ===================================================================


def seed_emma(db: Database) -> dict[str, int]:
    """Seed Emma: recreational CrossFit, 1.5 years, 5x/week.

    14 days of data. Declining energy over last 5 days.
    Shoulder tightness mentioned 3 times. Weekend alcohol.
    Mixed strength + metcon sessions. No recovery check-ins.
    Today: Monday morning after weekend. Slept 6.5h. Energy 5/10.
    "Feeling a bit beat up honestly."
    """
    counts: dict[str, int] = {}

    _create_voice_ai_memory(
        db, EMMA_ID, "Emma", 26, "female",
        training_style="CrossFit",
        fitness_level="intermediate",
        training_experience_years=1.5,
    )

    _create_recovery_baseline(db, EMMA_ID, {
        "deposit_rate": "moderate",
        "debt_tolerance": "moderate",
        "recovery_curve_shape": "steady",
        "sleep_sensitivity": "sensitive",
        "systemic_bleed_rate": "moderate",
        "bank_strength": "developing",
        "training_age": "intermediate",
        "stress_sensitivity": "moderate",
        "plateau_threshold_weeks": 4,
    })

    # --- Training (5x/week CrossFit — varied) ---
    training = []
    # Week 2
    cf_w2 = [
        (14, "WOD — Strength Focus", 60, 8, [
            {"exercise_name": "Back Squat", "sets": [{"reps": 5, "weight_kg": 55}] * 5},
            {"exercise_name": "Pull-ups", "sets": [{"reps": 8}] * 4},
        ]),
        (13, "WOD — Metcon", 50, 8, [
            {"exercise_name": "Thrusters", "sets": [{"reps": 15, "weight_kg": 30}] * 3},
            {"exercise_name": "Box Jumps", "sets": [{"reps": 15}] * 3},
            {"exercise_name": "Burpees", "sets": [{"reps": 10}] * 3},
        ]),
        (12, "WOD — Olympic Lifting", 55, 7, [
            {"exercise_name": "Clean and Jerk", "sets": [{"reps": 3, "weight_kg": 45}] * 5},
            {"exercise_name": "Snatch", "sets": [{"reps": 3, "weight_kg": 35}] * 5},
        ]),
        (11, "WOD — Gymnastics + Cardio", 45, 7, [
            {"exercise_name": "Handstand Push-ups", "sets": [{"reps": 5}] * 4},
            {"exercise_name": "Rowing", "sets": [{"reps": 1, "weight_kg": 0}] * 3},
        ]),
        (10, "WOD — Strength + Metcon", 55, 9, [
            {"exercise_name": "Deadlift", "sets": [{"reps": 5, "weight_kg": 70}] * 5},
            {"exercise_name": "Wall Balls", "sets": [{"reps": 20}] * 3},
        ]),
    ]
    # Week 1
    cf_w1 = [
        (7, "WOD — Strength Focus", 60, 8, [
            {"exercise_name": "Front Squat", "sets": [{"reps": 5, "weight_kg": 50}] * 5},
            {"exercise_name": "Strict Press", "sets": [{"reps": 8, "weight_kg": 25}] * 4},
        ]),
        (6, "WOD — Metcon", 50, 9, [
            {"exercise_name": "Kettlebell Swings", "sets": [{"reps": 20, "weight_kg": 20}] * 4},
            {"exercise_name": "Push-ups", "sets": [{"reps": 15}] * 4},
            {"exercise_name": "Running", "sets": [{"reps": 1}] * 4},
        ]),
        (5, "WOD — Olympic Lifting", 55, 7, [
            {"exercise_name": "Power Clean", "sets": [{"reps": 3, "weight_kg": 42.5}] * 5},
            {"exercise_name": "Push Jerk", "sets": [{"reps": 3, "weight_kg": 35}] * 5},
        ]),
        (4, "WOD — AMRAP", 45, 9, [
            {"exercise_name": "Pull-ups", "sets": [{"reps": 10}] * 5},
            {"exercise_name": "Thrusters", "sets": [{"reps": 10, "weight_kg": 30}] * 5},
        ]),
        (3, "WOD — Strength + Metcon", 55, 8, [
            {"exercise_name": "Overhead Squat", "sets": [{"reps": 5, "weight_kg": 40}] * 5},
            {"exercise_name": "Toes to Bar", "sets": [{"reps": 12}] * 4},
        ]),
    ]

    for schedule in [cf_w2, cf_w1]:
        for days_ago, name, duration, rpe, exercises in schedule:
            vol = sum(
                sum(s.get("reps", 0) * s.get("weight_kg", 0) for s in ex.get("sets", []))
                for ex in exercises
            )
            training.append({
                "user_id": EMMA_ID, "event_date": _day(days_ago, 17),
                "module": "training", "source": "voice_conversation",
                "training_type": "strength", "training_name": name,
                "duration_minutes": duration, "rpe": rpe,
                "strength_data": {"exercises": exercises, "total_volume_kg": vol or 2500},
                "created_at": _day(days_ago, 17),
            })

    db["TrainingEvent"].insert_many(training)
    counts["TrainingEvent"] = len(training)

    # --- Sleep (6.5h average, worse on weekends) ---
    sleep = []
    sleep_data = [
        (14, 6.5, 6), (13, 7.0, 7), (12, 6.5, 6), (11, 6.0, 5),
        (10, 7.0, 7), (9, 6.5, 6), (8, 6.5, 6), (7, 7.0, 7),
        (6, 6.5, 6), (5, 6.0, 5), (4, 6.5, 6),
        (3, 6.0, 5),  # Friday — alcohol night
        (2, 7.0, 6),  # Saturday
        (1, 6.5, 6),  # Sunday
    ]
    for days_ago, duration, quality in sleep_data:
        sleep.append({
            "user_id": EMMA_ID, "event_date": _day(days_ago, 7),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": duration, "sleep_quality": quality,
            "created_at": _day(days_ago, 7),
        })
    # Today
    sleep.append({
        "user_id": EMMA_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 6.5, "sleep_quality": 5,
        "created_at": NOW,
    })
    db["SleepEvent"].insert_many(sleep)
    counts["SleepEvent"] = len(sleep)

    # --- Energy (declining over 5 days) ---
    energy = []
    energy_data = [(7, 7), (6, 6), (5, 6), (4, 5), (3, 5), (2, 5), (1, 4)]
    for days_ago, level in energy_data:
        energy.append({
            "user_id": EMMA_ID, "event_date": _day(days_ago, 9),
            "module": "energy", "source": "voice_conversation",
            "energy_level": level, "created_at": _day(days_ago, 9),
        })
    energy.append({
        "user_id": EMMA_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 5, "created_at": NOW,
    })
    db["EnergyEvent"].insert_many(energy)
    counts["EnergyEvent"] = len(energy)

    # --- Alcohol (Friday night, 4 drinks) ---
    db["AlcoholEvent"].insert_one({
        "user_id": EMMA_ID, "event_date": _day(3, 22),
        "module": "alcohol", "source": "voice_conversation",
        "total_standard_drinks": 4,
        "next_day_effects": {"hangover": True, "hangover_severity": 4},
        "created_at": _day(3, 22),
    })
    counts["AlcoholEvent"] = 1

    # --- Shoulder tightness mentioned 3 times ---
    for days_ago in [10, 6, 3]:
        db["InjuryEvent"].insert_one({
            "user_id": EMMA_ID, "event_date": _day(days_ago, 10),
            "module": "injury", "source": "voice_conversation",
            "body_part": "shoulder", "side": "right",
            "injury_type": "overuse", "status": "active",
            "pain_level": 3, "training_impact": "modified",
            "affected_exercises": ["overhead press", "handstand push-ups"],
            "notes": "Tightness in right shoulder during pressing movements",
            "created_at": _day(days_ago, 10),
        })
    counts["InjuryEvent"] = 3

    # --- Nutrition (inconsistent) ---
    for days_ago in [7, 5, 3, 1]:
        db["CalorieEvent"].insert_one({
            "user_id": EMMA_ID, "event_date": _day(days_ago, 12),
            "module": "nutrition", "source": "voice_conversation",
            "total_calories": 1700 + days_ago * 50,
            "total_protein_g": 90 + days_ago * 5,
            "created_at": _day(days_ago, 12),
        })
    counts["CalorieEvent"] = 4

    total = sum(counts.values())
    logger.info("Seeded %d documents for Emma: %s", total, counts)
    return counts


# ===================================================================
# Main Entry
# ===================================================================


def seed_all(db: Database) -> dict[str, dict[str, int]]:
    """Seed all four personas."""
    return {
        "sarah": seed_sarah(db),
        "jake": seed_jake(db),
        "marcus": seed_marcus(db),
        "emma": seed_emma(db),
    }
