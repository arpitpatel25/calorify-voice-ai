"""
Edge case seed data for Recovery Engine tests.

Five additional scenarios:

1. Alex — Cold start (day 2), onboarding only, minimal data.
   Tests: cold start fingerprint, very sparse assessment.

2. Ryan — Return from 12-day break after being active for weeks.
   Tests: break detection, detraining adjustment, conservative return.

3. Mia — Active illness (flu, day 3).
   Tests: illness modifier, all accounts suppressed.

4. Tom — Elite powerlifter, preparing for competition in 3 weeks.
   Tests: strength athlete CNS, peak day planning, taper logic.

5. Crash scenario — Depleted bank (extreme overload + poor sleep + stress).
   Tests: bank depleted state, training not advised output.

All timestamps relative to NOW = March 25, 2026, 8:00 AM UTC.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from pymongo.database import Database

logger = logging.getLogger(__name__)

NOW = datetime(2026, 3, 25, 8, 0, 0, tzinfo=timezone.utc)
NIGHTLY_TIME = datetime(2026, 3, 24, 22, 0, 0, tzinfo=timezone.utc)


def _day(n: int, hour: int = 12) -> datetime:
    return NOW - timedelta(days=n, hours=NOW.hour - hour)


# User IDs
ALEX_ID = "test_recovery_edge_alex_001"
RYAN_ID = "test_recovery_edge_ryan_001"
MIA_ID = "test_recovery_edge_mia_001"
TOM_ID = "test_recovery_edge_tom_001"
CRASH_ID = "test_recovery_edge_crash_001"


def _create_baseline(db, user_id, fingerprint, onboarding_answers=None):
    db["RecoveryEngineBaseline"].insert_one({
        "user_id": user_id,
        "fingerprint": {
            **fingerprint,
            "last_updated": NOW - timedelta(days=1),
            "confidence": fingerprint.get("_confidence", "established"),
        },
        "pre_computed": None,
        "onboarding_complete": True,
        "onboarding_answers": onboarding_answers or {},
        "created_at": NOW - timedelta(days=30),
        "updated_at": NOW - timedelta(days=1),
    })


def _create_memory(db, user_id, name, age, gender, training_style, **extra):
    db["VoiceAIMemory"].insert_one({
        "user_id": user_id,
        "user_profile": {
            "name": name, "age": age, "gender": gender,
            "timezone": "America/New_York", **extra,
        },
        "preferences": {"training": {"training_style": training_style}},
        "goals": {"specific_goals": []},
        "recent_mentions": [],
        "onboarding": {"completed": True},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=1),
    })


# ===================================================================
# 1. Alex — Cold Start (Day 2)
# ===================================================================

def seed_alex(db: Database) -> dict[str, int]:
    """Cold start: just finished onboarding yesterday, did one workout,
    slept one night. Minimal data. Tests cold start assessment quality.
    """
    counts: dict[str, int] = {}

    _create_memory(db, ALEX_ID, "Alex", 30, "male",
                   "general fitness", fitness_level="beginner",
                   training_experience_years=0.5)

    _create_baseline(db, ALEX_ID, {
        "deposit_rate": "moderate",
        "debt_tolerance": "low",
        "recovery_curve_shape": "steady",
        "sleep_sensitivity": "moderate",
        "systemic_bleed_rate": "high",
        "bank_strength": "weak",
        "training_age": "beginner",
        "stress_sensitivity": "moderate",
        "plateau_threshold_weeks": 4,
        "_confidence": "cold_start",
    }, onboarding_answers={
        "training_age": "6 months",
        "frequency": "3-4 days",
        "sport": "gym, general fitness",
        "recovery_speed": "couple of days",
        "sleep": "about 7 hours",
    })

    # One workout yesterday
    db["TrainingEvent"].insert_one({
        "user_id": ALEX_ID, "event_date": _day(1, 18),
        "module": "training", "source": "voice_conversation",
        "training_type": "strength", "training_name": "Full Body",
        "duration_minutes": 40, "rpe": 6,
        "strength_data": {"exercises": [
            {"exercise_name": "Bench Press", "sets": [{"reps": 10, "weight_kg": 30}] * 3},
            {"exercise_name": "Squats", "sets": [{"reps": 10, "weight_kg": 35}] * 3},
        ], "total_volume_kg": 1950},
        "created_at": _day(1, 18),
    })
    counts["TrainingEvent"] = 1

    # One sleep (yesterday)
    db["SleepEvent"].insert_one({
        "user_id": ALEX_ID, "event_date": _day(1, 7),
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 7.0, "sleep_quality": 7,
        "created_at": _day(1, 7),
    })
    # Today's sleep
    db["SleepEvent"].insert_one({
        "user_id": ALEX_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 7.5, "sleep_quality": 7,
        "created_at": NOW,
    })
    counts["SleepEvent"] = 2

    # Today's energy
    db["EnergyEvent"].insert_one({
        "user_id": ALEX_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 7, "created_at": NOW,
    })
    counts["EnergyEvent"] = 1

    logger.info("Seeded %d docs for Alex (cold start)", sum(counts.values()))
    return counts


# ===================================================================
# 2. Ryan — Return From 12-Day Break
# ===================================================================

def seed_ryan(db: Database) -> dict[str, int]:
    """Was training 4x/week for weeks, then 12-day gap (vacation).
    Yesterday was first session back. Tests break detection + detraining.
    """
    counts: dict[str, int] = {}

    _create_memory(db, RYAN_ID, "Ryan", 28, "male",
                   "PPL split", fitness_level="intermediate",
                   training_experience_years=3)

    _create_baseline(db, RYAN_ID, {
        "deposit_rate": "moderate",
        "debt_tolerance": "moderate",
        "recovery_curve_shape": "steady",
        "sleep_sensitivity": "moderate",
        "systemic_bleed_rate": "moderate",
        "bank_strength": "developing",
        "training_age": "intermediate",
        "stress_sensitivity": "moderate",
        "plateau_threshold_weeks": 4,
    })

    # Training BEFORE the break (15-21 days ago)
    pre_break = [
        (21, "Push Day", 7), (19, "Pull Day", 7),
        (17, "Leg Day", 8), (15, "Push Day", 7),
    ]
    for days_ago, name, rpe in pre_break:
        db["TrainingEvent"].insert_one({
            "user_id": RYAN_ID, "event_date": _day(days_ago, 7),
            "module": "training", "source": "voice_conversation",
            "training_type": "strength", "training_name": name,
            "duration_minutes": 55, "rpe": rpe,
            "strength_data": {"exercises": [
                {"exercise_name": "Bench Press", "sets": [{"reps": 8, "weight_kg": 50}] * 4},
            ], "total_volume_kg": 3200},
            "created_at": _day(days_ago, 7),
        })

    # 12-DAY GAP (days 3-14 — no training at all)

    # First session back (yesterday) — went lighter
    db["TrainingEvent"].insert_one({
        "user_id": RYAN_ID, "event_date": _day(1, 17),
        "module": "training", "source": "voice_conversation",
        "training_type": "strength", "training_name": "Push Day (return)",
        "duration_minutes": 40, "rpe": 6,
        "strength_data": {"exercises": [
            {"exercise_name": "Bench Press", "sets": [{"reps": 8, "weight_kg": 42.5}] * 3},
            {"exercise_name": "Overhead Press", "sets": [{"reps": 8, "weight_kg": 20}] * 3},
        ], "total_volume_kg": 1500},
        "notes": "First session back after vacation. Took it easy.",
        "created_at": _day(1, 17),
    })
    counts["TrainingEvent"] = 5

    # Sleep — recent only
    for days_ago in [3, 2, 1]:
        db["SleepEvent"].insert_one({
            "user_id": RYAN_ID, "event_date": _day(days_ago, 7),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": 8.0, "sleep_quality": 8,
            "created_at": _day(days_ago, 7),
        })
    db["SleepEvent"].insert_one({
        "user_id": RYAN_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 8.0, "sleep_quality": 8,
        "created_at": NOW,
    })
    counts["SleepEvent"] = 4

    db["EnergyEvent"].insert_one({
        "user_id": RYAN_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 8, "created_at": NOW,
    })
    counts["EnergyEvent"] = 1

    logger.info("Seeded %d docs for Ryan (break return)", sum(counts.values()))
    return counts


# ===================================================================
# 3. Mia — Active Illness (Flu, Day 3)
# ===================================================================

def seed_mia(db: Database) -> dict[str, int]:
    """Regular intermediate lifter who caught the flu 3 days ago.
    Hasn't trained since. Sleep disrupted. Tests illness modifier.
    """
    counts: dict[str, int] = {}

    _create_memory(db, MIA_ID, "Mia", 25, "female",
                   "upper/lower split", fitness_level="intermediate",
                   training_experience_years=2)

    _create_baseline(db, MIA_ID, {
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

    # Training before illness (4-10 days ago)
    for days_ago in [10, 8, 6, 4]:
        db["TrainingEvent"].insert_one({
            "user_id": MIA_ID, "event_date": _day(days_ago, 7),
            "module": "training", "source": "voice_conversation",
            "training_type": "strength",
            "training_name": "Upper" if days_ago % 4 == 0 else "Lower",
            "duration_minutes": 50, "rpe": 7,
            "strength_data": {"total_volume_kg": 2800},
            "created_at": _day(days_ago, 7),
        })
    counts["TrainingEvent"] = 4

    # Illness logged 3 days ago
    db["IllnessEvent"].insert_one({
        "user_id": MIA_ID, "event_date": _day(3, 10),
        "module": "illness", "source": "voice_conversation",
        "illness_type": "flu", "status": "active", "severity": 6,
        "symptoms": [
            {"symptom": "fever", "severity": 6},
            {"symptom": "body_aches", "severity": 7},
            {"symptom": "fatigue", "severity": 8},
        ],
        "training_impact": "unable_to_train",
        "created_at": _day(3, 10),
    })
    counts["IllnessEvent"] = 1

    # Disrupted sleep during illness
    sleep_data = [
        (5, 7.0, 7), (4, 7.0, 7),  # Before illness
        (3, 5.0, 3), (2, 5.5, 3), (1, 6.0, 4),  # During illness
    ]
    for days_ago, dur, qual in sleep_data:
        db["SleepEvent"].insert_one({
            "user_id": MIA_ID, "event_date": _day(days_ago, 7),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": dur, "sleep_quality": qual,
            "created_at": _day(days_ago, 7),
        })
    db["SleepEvent"].insert_one({
        "user_id": MIA_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 6.5, "sleep_quality": 5,
        "created_at": NOW,
    })
    counts["SleepEvent"] = 6

    db["EnergyEvent"].insert_one({
        "user_id": MIA_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 3, "created_at": NOW,
    })
    counts["EnergyEvent"] = 1

    logger.info("Seeded %d docs for Mia (illness)", sum(counts.values()))
    return counts


# ===================================================================
# 4. Tom — Elite Powerlifter, Competition in 3 Weeks
# ===================================================================

def seed_tom(db: Database) -> dict[str, int]:
    """Elite powerlifter, 10 years experience, competition in 3 weeks.
    Heavy training this week with RPE 9-10 sessions. Tests CNS fatigue
    and strength athlete profile.
    """
    counts: dict[str, int] = {}

    _create_memory(db, TOM_ID, "Tom", 34, "male",
                   "powerlifting", fitness_level="elite",
                   training_experience_years=10)

    _create_baseline(db, TOM_ID, {
        "deposit_rate": "moderate",
        "debt_tolerance": "high",
        "recovery_curve_shape": "fast_bounce",
        "sleep_sensitivity": "moderate",
        "systemic_bleed_rate": "low",
        "bank_strength": "very_strong",
        "training_age": "elite",
        "stress_sensitivity": "resilient",
        "plateau_threshold_weeks": 4,
    })

    # Heavy training week — competition prep
    training = [
        (7, "Heavy Squat", 90, 10, [
            {"exercise_name": "Back Squat", "sets": [{"reps": 1, "weight_kg": 220}] * 3},
            {"exercise_name": "Pause Squat", "sets": [{"reps": 2, "weight_kg": 180}] * 3},
        ], 1740),
        (5, "Heavy Bench", 75, 9, [
            {"exercise_name": "Bench Press", "sets": [{"reps": 1, "weight_kg": 160}] * 3},
            {"exercise_name": "Close Grip Bench", "sets": [{"reps": 3, "weight_kg": 130}] * 3},
        ], 1650),
        (3, "Heavy Deadlift", 80, 10, [
            {"exercise_name": "Deadlift", "sets": [{"reps": 1, "weight_kg": 260}] * 3},
            {"exercise_name": "Deficit Deadlift", "sets": [{"reps": 2, "weight_kg": 200}] * 3},
        ], 1980),
        (1, "Light Accessory", 45, 5, [
            {"exercise_name": "Lat Pulldowns", "sets": [{"reps": 12, "weight_kg": 60}] * 3},
            {"exercise_name": "Face Pulls", "sets": [{"reps": 15, "weight_kg": 15}] * 3},
        ], 2835),
    ]
    for days_ago, name, dur, rpe, exercises, vol in training:
        db["TrainingEvent"].insert_one({
            "user_id": TOM_ID, "event_date": _day(days_ago, 7),
            "module": "training", "source": "voice_conversation",
            "training_type": "strength", "training_name": name,
            "duration_minutes": dur, "rpe": rpe,
            "performance_quality": "great" if rpe <= 5 else "good",
            "strength_data": {"exercises": exercises, "total_volume_kg": vol},
            "created_at": _day(days_ago, 7),
        })
    counts["TrainingEvent"] = 4

    # Good sleep
    for days_ago in range(1, 8):
        db["SleepEvent"].insert_one({
            "user_id": TOM_ID, "event_date": _day(days_ago, 6),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": 8.5, "sleep_quality": 9,
            "created_at": _day(days_ago, 6),
        })
    db["SleepEvent"].insert_one({
        "user_id": TOM_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 9.0, "sleep_quality": 9,
        "created_at": NOW,
    })
    counts["SleepEvent"] = 8

    db["EnergyEvent"].insert_one({
        "user_id": TOM_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 7, "created_at": NOW,
    })
    counts["EnergyEvent"] = 1

    # Good nutrition
    for days_ago in range(1, 5):
        db["CalorieEvent"].insert_one({
            "user_id": TOM_ID, "event_date": _day(days_ago, 12),
            "module": "nutrition", "source": "voice_conversation",
            "total_calories": 3500, "total_protein_g": 200,
            "created_at": _day(days_ago, 12),
        })
    counts["CalorieEvent"] = 4

    logger.info("Seeded %d docs for Tom (powerlifter)", sum(counts.values()))
    return counts


# ===================================================================
# 5. Crash — Depleted Bank Scenario
# ===================================================================

def seed_crash(db: Database) -> dict[str, int]:
    """Intermediate athlete who has been overtraining for 2 weeks.
    7 consecutive hard days, terrible sleep, high stress, poor nutrition.
    Tests depleted bank state.
    """
    counts: dict[str, int] = {}

    _create_memory(db, CRASH_ID, "Chris", 27, "male",
                   "bodybuilding", fitness_level="intermediate",
                   training_experience_years=2)

    _create_baseline(db, CRASH_ID, {
        "deposit_rate": "moderate",
        "debt_tolerance": "moderate",
        "recovery_curve_shape": "steady",
        "sleep_sensitivity": "sensitive",
        "systemic_bleed_rate": "moderate",
        "bank_strength": "developing",
        "training_age": "intermediate",
        "stress_sensitivity": "sensitive",
        "plateau_threshold_weeks": 4,
    })

    # 7 consecutive hard days — overtraining
    for days_ago in range(1, 8):
        db["TrainingEvent"].insert_one({
            "user_id": CRASH_ID, "event_date": _day(days_ago, 17),
            "module": "training", "source": "voice_conversation",
            "training_type": "strength",
            "training_name": f"Day {8 - days_ago} — Hard Session",
            "duration_minutes": 75, "rpe": 9,
            "performance_quality": "poor" if days_ago <= 3 else "okay",
            "strength_data": {"total_volume_kg": 5000},
            "created_at": _day(days_ago, 17),
        })
    counts["TrainingEvent"] = 7

    # Terrible sleep for 5 nights
    sleep_data = [
        (7, 6.0, 5), (6, 5.0, 3), (5, 5.5, 4),
        (4, 4.5, 2), (3, 5.0, 3), (2, 4.5, 2), (1, 5.0, 3),
    ]
    for days_ago, dur, qual in sleep_data:
        db["SleepEvent"].insert_one({
            "user_id": CRASH_ID, "event_date": _day(days_ago, 6),
            "module": "sleep", "source": "voice_conversation",
            "duration_hours": dur, "sleep_quality": qual,
            "created_at": _day(days_ago, 6),
        })
    db["SleepEvent"].insert_one({
        "user_id": CRASH_ID, "event_date": NOW,
        "module": "sleep", "source": "voice_conversation",
        "duration_hours": 4.5, "sleep_quality": 2,
        "created_at": NOW,
    })
    counts["SleepEvent"] = 8

    # Low energy, declining
    for days_ago in range(1, 6):
        db["EnergyEvent"].insert_one({
            "user_id": CRASH_ID, "event_date": _day(days_ago, 9),
            "module": "energy", "source": "voice_conversation",
            "energy_level": max(2, 6 - days_ago),
            "created_at": _day(days_ago, 9),
        })
    db["EnergyEvent"].insert_one({
        "user_id": CRASH_ID, "event_date": NOW,
        "module": "energy", "source": "voice_conversation",
        "energy_level": 2, "created_at": NOW,
    })
    counts["EnergyEvent"] = 6

    # High stress
    for days_ago in [5, 3, 1]:
        db["MentalStateEvent"].insert_one({
            "user_id": CRASH_ID, "event_date": _day(days_ago, 10),
            "module": "mental_state", "source": "voice_conversation",
            "stress_level": 9, "mood": 3, "motivation_level": 2,
            "created_at": _day(days_ago, 10),
        })
    counts["MentalStateEvent"] = 3

    # Poor nutrition
    for days_ago in [3, 1]:
        db["CalorieEvent"].insert_one({
            "user_id": CRASH_ID, "event_date": _day(days_ago, 12),
            "module": "nutrition", "source": "voice_conversation",
            "total_calories": 1400, "total_protein_g": 60,
            "created_at": _day(days_ago, 12),
        })
    counts["CalorieEvent"] = 2

    # Alcohol 2 nights ago
    db["AlcoholEvent"].insert_one({
        "user_id": CRASH_ID, "event_date": _day(2, 22),
        "module": "alcohol", "source": "voice_conversation",
        "total_standard_drinks": 6,
        "created_at": _day(2, 22),
    })
    counts["AlcoholEvent"] = 1

    logger.info("Seeded %d docs for Crash (depleted)", sum(counts.values()))
    return counts


def seed_all_edge_cases(db: Database) -> dict[str, dict[str, int]]:
    return {
        "alex": seed_alex(db),
        "ryan": seed_ryan(db),
        "mia": seed_mia(db),
        "tom": seed_tom(db),
        "crash": seed_crash(db),
    }
