"""
Seed data for Nightly Memory Refresh tests.

Persona: Same "Priya" from post-conversation tests — 27F, Mumbai,
intermediate lifter, PPL split.

Seeds 14 days of events across: nutrition, sleep, energy, training,
caffeine, supplements. Also seeds existing module memories and
VoiceAIMemory with some mentions (some expiring, some not).

All datetimes are fixed and timezone-aware (UTC).

Timeline: Days 1-14 relative to NOW (2026-03-19 22:00 UTC = nightly job time)
    Day 1  = 2026-03-19 (today)
    Day 2  = 2026-03-18 (yesterday)
    ...
    Day 14 = 2026-03-06

Expected outcomes after refresh:
    - Nutrition: usual_breakfast = oats + banana (appears 10/14 days)
      → status = established. dinner_usual ~ 8pm.
    - Sleep: duration_usual ~ 7h, bedtime_usual ~ 11pm.
    - Training: Monday = Push, Wednesday = Pull, Friday = Legs template.
      frequency_14d = 2 each (2 weeks).
    - Caffeine: morning coffee at ~8am (every day) → established.
    - Energy: typical_energy_level ~ 6.5.
    - Supplements: creatine + vitamin D daily → established.
    - Mentions: "work stress" mention expired (expires_at in past),
      "Delhi trip" mention still active, "knee pain" flagged high freq.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from bson import ObjectId
from pymongo.database import Database

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fixed timestamps
# ---------------------------------------------------------------------------

# Nightly job runs at 10 PM UTC on March 19
NOW = datetime(2026, 3, 19, 22, 0, 0, tzinfo=timezone.utc)

# Helper to get a date N days ago at a specific hour (IST → UTC offset -5:30)
def _day_ago(n: int, hour_ist: int = 12, minute: int = 0) -> datetime:
    """Return a UTC datetime for N days ago at the given IST hour."""
    # IST is UTC+5:30
    base = NOW - timedelta(days=n)
    ist_dt = base.replace(hour=hour_ist, minute=minute, second=0, microsecond=0)
    # Convert IST to UTC: subtract 5:30
    utc_dt = ist_dt - timedelta(hours=5, minutes=30)
    return utc_dt


def seed_all(db: Database, user_id: str) -> dict[str, Any]:
    """Seed all test data for nightly job testing."""
    counts: dict[str, int] = {}

    counts["VoiceAIMemory"] = _seed_voice_ai_memory(db, user_id)
    counts["NutritionMemory"] = _seed_nutrition_memory(db, user_id)
    counts["SleepMemory"] = _seed_sleep_memory(db, user_id)
    counts["TrainingMemory"] = _seed_training_memory(db, user_id)
    counts["EnergyMemory"] = _seed_energy_memory(db, user_id)
    counts["CaffeineMemory"] = _seed_caffeine_memory(db, user_id)
    counts["SupplementsMemory"] = _seed_supplements_memory(db, user_id)

    counts["CalorieEvent"] = _seed_nutrition_events(db, user_id)
    counts["SleepEvent"] = _seed_sleep_events(db, user_id)
    counts["TrainingEvent"] = _seed_training_events(db, user_id)
    counts["EnergyEvent"] = _seed_energy_events(db, user_id)
    counts["CaffeineEvent"] = _seed_caffeine_events(db, user_id)
    counts["SupplementEvent"] = _seed_supplement_events(db, user_id)

    total = sum(counts.values())
    logger.info("Seeded %d total documents: %s", total, counts)
    return {"counts": counts}


# ===================================================================
# VoiceAIMemory (with mentions for cleanup testing)
# ===================================================================

def _seed_voice_ai_memory(db: Database, user_id: str) -> int:
    doc = {
        "user_id": user_id,
        "user_profile": {
            "name": "Priya",
            "age": 27,
            "gender": "female",
            "location": "Mumbai",
            "timezone": "Asia/Kolkata",
        },
        "preferences": {
            "training": {"preferred_time": "morning"},
            "dietary": {"diet_type": "non-vegetarian"},
        },
        "goals": {
            "specific_goals": [
                {
                    "module": "training",
                    "description": "Bench press 50kg for 4x8",
                    "status": "achieved",
                },
            ],
        },
        "recent_mentions": [
            {
                "mention": "work has been stressful lately",
                "category": "life_event",
                "related_module": "mental_state",
                "mention_count": 2,
                "status": "active",
                "first_mentioned": NOW - timedelta(days=20),
                "last_mentioned": NOW - timedelta(days=12),
                # Expired 2 days ago
                "expires_at": NOW - timedelta(days=2),
            },
            {
                "mention": "traveling to Delhi for work conference",
                "category": "schedule",
                "related_module": "contextual",
                "mention_count": 1,
                "status": "active",
                "first_mentioned": NOW - timedelta(days=3),
                "last_mentioned": NOW - timedelta(days=3),
                # Still active
                "expires_at": NOW + timedelta(days=7),
            },
            {
                "mention": "knee has been bothering me during squats",
                "category": "injury",
                "related_module": "injury",
                "mention_count": 6,
                "status": "active",
                "first_mentioned": NOW - timedelta(days=10),
                "last_mentioned": NOW - timedelta(days=1),
                # Still active
                "expires_at": NOW + timedelta(days=9),
            },
            {
                "mention": "thinking about trying yoga",
                "category": "activity",
                "related_module": "training",
                "mention_count": 1,
                "status": "active",
                "first_mentioned": NOW - timedelta(days=25),
                "last_mentioned": NOW - timedelta(days=25),
                # Expired 15 days ago — should be REMOVED (>7 days past expiry)
                "expires_at": NOW - timedelta(days=15),
            },
        ],
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=1),
    }
    db["VoiceAIMemory"].insert_one(doc)
    return 1


# ===================================================================
# Module Memories (with stale baselines/templates to be refreshed)
# ===================================================================

def _seed_nutrition_memory(db: Database, user_id: str) -> int:
    db["NutritionMemory"].insert_one({
        "user_id": user_id,
        "module": "nutrition",
        "baselines": {
            "meal_timing": {
                "breakfast_usual": "8:30am",
                "lunch_usual": "1:00pm",
                "dinner_usual": "8:00pm",
                "late_dinner_threshold": "9:00pm",
            },
            "last_calculated": NOW - timedelta(days=7),
        },
        "templates": {
            "usual_breakfast": {
                "items": [{"food_name": "Oats", "typical_calories": 300}],
                "frequency_14d": 8,
                "status": "emerging",
            },
        },
        "memory_notes": "Priya prefers home-cooked Indian food. Targets high protein.",
        "metadata": {"created_at": NOW - timedelta(days=60), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=7),
    })
    return 1


def _seed_sleep_memory(db: Database, user_id: str) -> int:
    db["SleepMemory"].insert_one({
        "user_id": user_id,
        "module": "sleep",
        "baselines": {
            "bedtime_usual": "11:00pm",
            "duration_usual": 7.0,
            "naps_frequently": False,
            "last_calculated": NOW - timedelta(days=7),
        },
        "templates": {},
        "memory_notes": "Generally sleeps well. Affected by late meals and caffeine.",
        "metadata": {"created_at": NOW - timedelta(days=60), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=7),
    })
    return 1


def _seed_training_memory(db: Database, user_id: str) -> int:
    db["TrainingMemory"].insert_one({
        "user_id": user_id,
        "module": "training",
        "baselines": {},
        "templates": {
            "usual_split": "PPL",
            "monday": [],
            "tuesday": [],
            "wednesday": [],
            "thursday": [],
            "friday": [],
            "saturday": [],
            "sunday": [],
        },
        "memory_notes": "PPL split. Morning sessions. Intermediate lifter.",
        "metadata": {"created_at": NOW - timedelta(days=60), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=7),
    })
    return 1


def _seed_energy_memory(db: Database, user_id: str) -> int:
    db["EnergyMemory"].insert_one({
        "user_id": user_id,
        "module": "energy",
        "baselines": {
            "typical_energy_level": 6.0,
            "last_calculated": NOW - timedelta(days=7),
        },
        "templates": {},
        "memory_notes": "Energy correlates with sleep quality.",
        "metadata": {"created_at": NOW - timedelta(days=60), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=7),
    })
    return 1


def _seed_caffeine_memory(db: Database, user_id: str) -> int:
    db["CaffeineMemory"].insert_one({
        "user_id": user_id,
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "8:00am",
            "late_caffeine_threshold": "2:00pm",
            "last_calculated": NOW - timedelta(days=7),
        },
        "templates": {
            "morning_caffeine": [],
            "afternoon_caffeine": [],
            "evening_caffeine": [],
        },
        "memory_notes": "One coffee every morning. Sensitive to late caffeine.",
        "metadata": {"created_at": NOW - timedelta(days=60), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=7),
    })
    return 1


def _seed_supplements_memory(db: Database, user_id: str) -> int:
    db["SupplementsMemory"].insert_one({
        "user_id": user_id,
        "module": "supplements",
        "baselines": {},
        "templates": {
            "usual_supplements": [],
            "morning_stack": [],
            "pre_workout_stack": [],
            "night_stack": [],
        },
        "memory_notes": "Takes creatine and vitamin D daily with breakfast.",
        "metadata": {"created_at": NOW - timedelta(days=60), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=7),
    })
    return 1


# ===================================================================
# Events — 14 days of data
# ===================================================================

def _seed_nutrition_events(db: Database, user_id: str) -> int:
    """Seed 14 days of nutrition events.

    Pattern: Oats + banana for breakfast on 10/14 days (established).
    Lunch is rice + dal variants. Dinner around 8pm usually, late on 2 days.
    """
    events = []

    for day in range(14):
        date = _day_ago(day, hour_ist=9)  # Breakfast ~9 AM IST

        # Breakfast — oats + banana on 10 of 14 days
        if day not in [3, 7, 11, 13]:  # 4 days without oats
            events.append({
                "user_id": user_id,
                "event_date": date,
                "module": "nutrition",
                "source": "voice_conversation",
                "meal_type": "breakfast",
                "meal_time": "9:00 AM",
                "foods": [
                    {"food_name": "Oats", "calories": 300},
                    {"food_name": "Banana", "calories": 100},
                ],
                "total_calories": 400,
                "created_at": date,
            })
        else:
            # Alternative breakfasts
            events.append({
                "user_id": user_id,
                "event_date": date,
                "module": "nutrition",
                "source": "voice_conversation",
                "meal_type": "breakfast",
                "meal_time": "9:30 AM",
                "foods": [
                    {"food_name": "Eggs", "calories": 200},
                    {"food_name": "Toast", "calories": 150},
                ],
                "total_calories": 350,
                "created_at": date,
            })

        # Dinner — usually 8pm, late on days 2 and 9
        dinner_hour = 22 if day in [2, 9] else 20  # 10pm vs 8pm IST
        dinner_time = _day_ago(day, hour_ist=dinner_hour)
        events.append({
            "user_id": user_id,
            "event_date": dinner_time,
            "module": "nutrition",
            "source": "voice_conversation",
            "meal_type": "dinner",
            "meal_time": f"{dinner_hour}:00",
            "foods": [
                {"food_name": "Roti", "calories": 200},
                {"food_name": "Dal", "calories": 200},
                {"food_name": "Chicken Curry" if day % 2 == 0 else "Paneer", "calories": 300},
            ],
            "total_calories": 700,
            "created_at": dinner_time,
        })

    db["CalorieEvent"].insert_many(events)
    return len(events)


def _seed_sleep_events(db: Database, user_id: str) -> int:
    """Seed 14 days of sleep events.

    Pattern: ~7h duration, bedtime ~11pm. Two bad nights (5.5h).
    """
    events = []

    for day in range(14):
        # Sleep is reported for the previous night
        date = _day_ago(day, hour_ist=7)  # Wake time ~7 AM IST

        if day in [1, 8]:  # Bad sleep nights
            duration = 5.5
            quality = 4
        elif day in [5, 12]:  # Great sleep
            duration = 8.0
            quality = 9
        else:
            duration = 7.0 + (0.5 if day % 3 == 0 else 0)
            quality = 7

        events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "sleep",
            "source": "voice_conversation",
            "duration_hours": duration,
            "sleep_quality": quality,
            "bedtime": "11:00 PM",
            "wake_time": "7:00 AM" if duration >= 7 else "5:30 AM",
            "created_at": date,
        })

    db["SleepEvent"].insert_many(events)
    return len(events)


def _seed_training_events(db: Database, user_id: str) -> int:
    """Seed training events on a PPL split.

    Monday = Push, Wednesday = Pull, Friday = Legs.
    2 full weeks = 6 training events.
    """
    events = []

    # Map days to training type. Day 0 = March 19 (Thursday)
    # So we need to figure out which days are Mon/Wed/Fri
    # March 19 = Thursday. Go back:
    # Day 0 = Thu Mar 19
    # Day 1 = Wed Mar 18 (Pull)
    # Day 2 = Tue Mar 17
    # Day 3 = Mon Mar 16 (Push)
    # Day 4 = Sun Mar 15
    # Day 5 = Sat Mar 14
    # Day 6 = Fri Mar 13 (Legs)
    # Day 7 = Thu Mar 12
    # Day 8 = Wed Mar 11 (Pull)
    # Day 9 = Tue Mar 10
    # Day 10 = Mon Mar 9 (Push)
    # Day 11 = Sun Mar 8
    # Day 12 = Sat Mar 7
    # Day 13 = Fri Mar 6 (Legs)

    training_days = {
        1: ("Pull Day", "strength", ["back", "biceps"], [
            {"exercise_name": "Deadlift", "sets": [{"reps": 5, "weight_kg": 80}] * 3},
            {"exercise_name": "Barbell Rows", "sets": [{"reps": 8, "weight_kg": 40}] * 4},
            {"exercise_name": "Bicep Curls", "sets": [{"reps": 12, "weight_kg": 10}] * 3},
        ]),
        3: ("Push Day", "strength", ["chest", "shoulders", "triceps"], [
            {"exercise_name": "Bench Press", "sets": [{"reps": 8, "weight_kg": 50}] * 4},
            {"exercise_name": "Overhead Press", "sets": [{"reps": 8, "weight_kg": 30}] * 3},
            {"exercise_name": "Tricep Pushdowns", "sets": [{"reps": 15}] * 3},
        ]),
        6: ("Leg Day", "strength", ["quads", "hamstrings", "glutes"], [
            {"exercise_name": "Squats", "sets": [{"reps": 8, "weight_kg": 60}] * 4},
            {"exercise_name": "Romanian Deadlift", "sets": [{"reps": 10, "weight_kg": 50}] * 3},
            {"exercise_name": "Leg Press", "sets": [{"reps": 12, "weight_kg": 100}] * 3},
        ]),
        8: ("Pull Day", "strength", ["back", "biceps"], [
            {"exercise_name": "Deadlift", "sets": [{"reps": 5, "weight_kg": 80}] * 3},
            {"exercise_name": "Barbell Rows", "sets": [{"reps": 8, "weight_kg": 40}] * 4},
            {"exercise_name": "Bicep Curls", "sets": [{"reps": 12, "weight_kg": 10}] * 3},
        ]),
        10: ("Push Day", "strength", ["chest", "shoulders", "triceps"], [
            {"exercise_name": "Bench Press", "sets": [{"reps": 8, "weight_kg": 50}] * 4},
            {"exercise_name": "Overhead Press", "sets": [{"reps": 8, "weight_kg": 30}] * 3},
            {"exercise_name": "Tricep Pushdowns", "sets": [{"reps": 15}] * 3},
        ]),
        13: ("Leg Day", "strength", ["quads", "hamstrings", "glutes"], [
            {"exercise_name": "Squats", "sets": [{"reps": 8, "weight_kg": 60}] * 4},
            {"exercise_name": "Romanian Deadlift", "sets": [{"reps": 10, "weight_kg": 50}] * 3},
            {"exercise_name": "Leg Press", "sets": [{"reps": 12, "weight_kg": 100}] * 3},
        ]),
    }

    for day, (name, training_type, muscle_groups, exercises) in training_days.items():
        date = _day_ago(day, hour_ist=7)  # Morning sessions

        events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "training",
            "source": "voice_conversation",
            "training_type": training_type,
            "training_name": name,
            "duration_minutes": 60,
            "rpe": 7,
            "strength_data": {
                "exercises": exercises,
            },
            "created_at": date,
        })

    db["TrainingEvent"].insert_many(events)
    return len(events)


def _seed_energy_events(db: Database, user_id: str) -> int:
    """Seed 14 days of energy events. Average ~6.5."""
    events = []

    energy_levels = [7, 5, 7, 6, 7, 8, 6, 5, 7, 6, 7, 8, 6, 7]

    for day in range(14):
        date = _day_ago(day, hour_ist=10)
        events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "energy",
            "source": "voice_conversation",
            "energy_level": energy_levels[day],
            "created_at": date,
        })

    db["EnergyEvent"].insert_many(events)
    return len(events)


def _seed_caffeine_events(db: Database, user_id: str) -> int:
    """Seed 14 days of caffeine events. Morning coffee every day ~8am."""
    events = []

    for day in range(14):
        date = _day_ago(day, hour_ist=8)
        events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "caffeine",
            "source": "voice_conversation",
            "source_type": "coffee",
            "time_consumed": "8:00 AM",
            "amount_mg": 100,
            "created_at": date,
        })

        # Afternoon coffee on 3 days (late caffeine)
        if day in [1, 5, 10]:
            afternoon = _day_ago(day, hour_ist=16)
            events.append({
                "user_id": user_id,
                "event_date": afternoon,
                "module": "caffeine",
                "source": "voice_conversation",
                "source_type": "coffee",
                "time_consumed": "4:00 PM",
                "amount_mg": 100,
                "created_at": afternoon,
            })

    db["CaffeineEvent"].insert_many(events)
    return len(events)


def _seed_supplement_events(db: Database, user_id: str) -> int:
    """Seed 14 days of supplement events. Creatine + Vitamin D daily."""
    events = []

    for day in range(14):
        date = _day_ago(day, hour_ist=8, minute=30)
        events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "supplements",
            "source": "voice_conversation",
            "supplements_taken": [
                {"supplement_name": "Creatine", "dosage": "5g", "timing": "morning", "taken": True},
                {"supplement_name": "Vitamin D", "dosage": "2000 IU", "timing": "morning", "taken": True},
            ],
            "created_at": date,
        })

    db["SupplementEvent"].insert_many(events)
    return len(events)


# ===================================================================
# User 2: Edge Case Scenarios
# ===================================================================


def seed_edge_case_user(db: Database, user_id: str) -> dict[str, Any]:
    """Seed a second user with edge case data.

    Tests:
    1. Sparse data — only 2 days of nutrition events (new user)
    2. No existing memory document — no SleepMemory (test doc creation)
    3. Stale template — CaffeineMemory has established template but
       0 caffeine events in last 14 days (should go to fading)
    4. Mention without expires_at field
    5. Mention with exactly 5 count (threshold boundary)
    6. memory_notes preservation — verify notes aren't wiped by refresh
    7. User timezone from conversation (no timezone in profile)
    """
    counts: dict[str, int] = {}

    # VoiceAIMemory — no timezone in profile, mention edge cases
    db["VoiceAIMemory"].insert_one({
        "user_id": user_id,
        "user_profile": {
            "name": "Rahul",
            "age": 30,
            "gender": "male",
            "location": "Bangalore",
            # NOTE: no timezone field — should fallback to conversation
        },
        "preferences": {},
        "goals": {"specific_goals": []},
        "recent_mentions": [
            {
                # Mention WITHOUT expires_at — should be preserved without error
                "mention": "started a new job",
                "category": "life_event",
                "related_module": "contextual",
                "mention_count": 2,
                "status": "active",
                "first_mentioned": NOW - timedelta(days=5),
                "last_mentioned": NOW - timedelta(days=3),
                # no expires_at field!
            },
            {
                # Exactly 5 count — boundary test for high frequency flag
                "mention": "protein intake has been low",
                "category": "concern",
                "related_module": "nutrition",
                "mention_count": 5,
                "status": "active",
                "first_mentioned": NOW - timedelta(days=12),
                "last_mentioned": NOW - timedelta(days=1),
                "expires_at": NOW + timedelta(days=8),
            },
        ],
        "created_at": NOW - timedelta(days=10),
        "updated_at": NOW - timedelta(days=1),
    })
    counts["VoiceAIMemory"] = 1

    # Conversation — provides user_timezone as fallback
    db["Conversation"].insert_one({
        "user_id": user_id,
        "status": "completed",
        "mode": "standard",
        "started_at": NOW - timedelta(hours=6),
        "ended_at": NOW - timedelta(hours=5, minutes=50),
        "user_timezone": "Asia/Kolkata",
        "transcript": {"full_text": "", "speech_chunks": [], "total_chunks": 0},
        "created_at": NOW - timedelta(hours=6),
        "updated_at": NOW - timedelta(hours=5, minutes=50),
    })
    counts["Conversation"] = 1

    # NutritionMemory — exists, has memory_notes we want to verify survive
    db["NutritionMemory"].insert_one({
        "user_id": user_id,
        "module": "nutrition",
        "baselines": {
            "meal_timing": {
                "breakfast_usual": "8:00am",
                "dinner_usual": "7:30pm",
            },
            "last_calculated": NOW - timedelta(days=14),
        },
        "templates": {
            "usual_breakfast": {
                "items": [{"food_name": "Idli", "typical_calories": 250}],
                "frequency_14d": 5,
                "status": "emerging",
            },
        },
        "memory_notes": "Rahul is vegetarian. Prefers South Indian breakfast. IMPORTANT: do not overwrite this.",
        "metadata": {"created_at": NOW - timedelta(days=10), "last_updated": NOW - timedelta(days=14), "last_updated_by": "nightly_job"},
    })
    counts["NutritionMemory"] = 1

    # NO SleepMemory — test creation of new memory document
    # (don't insert anything for sleep)

    # CaffeineMemory — has established template but ZERO events
    # Template should transition to fading
    db["CaffeineMemory"].insert_one({
        "user_id": user_id,
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "7:30am",
            "late_caffeine_threshold": "3:00pm",
            "last_calculated": NOW - timedelta(days=7),
        },
        "templates": {
            "morning_caffeine": [
                {
                    "source": "coffee",
                    "usual_time": "7:30 AM",
                    "frequency_14d": 12,
                    "status": "active",
                    "last_consumed": NOW - timedelta(days=20),
                },
            ],
            "afternoon_caffeine": [],
            "evening_caffeine": [],
        },
        "memory_notes": "Used to drink coffee daily but may have stopped.",
        "metadata": {"created_at": NOW - timedelta(days=30), "last_updated": NOW - timedelta(days=7), "last_updated_by": "nightly_job"},
    })
    counts["CaffeineMemory"] = 1

    # Only 2 days of nutrition events (sparse data)
    sparse_events = []
    for day in [0, 1]:  # today and yesterday only
        date = _day_ago(day, hour_ist=9)
        sparse_events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "nutrition",
            "source": "voice_conversation",
            "meal_type": "breakfast",
            "meal_time": "9:00 AM",
            "foods": [
                {"food_name": "Dosa", "calories": 300},
                {"food_name": "Chutney", "calories": 50},
            ],
            "total_calories": 350,
            "created_at": date,
        })
    db["CalorieEvent"].insert_many(sparse_events)
    counts["CalorieEvent"] = len(sparse_events)

    # 2 days of sleep events — no SleepMemory exists, should create one
    sleep_events = []
    for day in [0, 1]:
        date = _day_ago(day, hour_ist=7)
        sleep_events.append({
            "user_id": user_id,
            "event_date": date,
            "module": "sleep",
            "source": "voice_conversation",
            "duration_hours": 6.5,
            "sleep_quality": 6,
            "bedtime": "12:00 AM",
            "wake_time": "6:30 AM",
            "created_at": date,
        })
    db["SleepEvent"].insert_many(sleep_events)
    counts["SleepEvent"] = len(sleep_events)

    # ZERO caffeine events — template should go to fading
    counts["CaffeineEvent"] = 0

    total = sum(counts.values())
    logger.info("Seeded %d edge case documents for user %s: %s", total, user_id, counts)
    return {"counts": counts}


# ===================================================================
# Pattern Lifecycle Test Data
# ===================================================================

# Pattern ObjectIds for lifecycle testing
LIFECYCLE_LATE_DINNER_OID = ObjectId()
LIFECYCLE_CAFFEINE_OID = ObjectId()
LIFECYCLE_TRAINING_SEQ_OID = ObjectId()


def seed_pattern_lifecycle_data(db: Database, user_id: str) -> dict[str, Any]:
    """Seed pattern definitions + tracking instances for lifecycle testing.

    Three instances:
    1. Late Dinner → Poor Sleep (TRACKING, window expired 2 days ago)
       - Daily logs show dinner at 10pm, slept 5.5h → should be CONFIRMED
    2. Late Caffeine → Sleep Disruption (TRACKING, window expired 2 days ago)
       - Daily logs show caffeine at 5pm, slept 8h → should be BROKEN (outcome didn't occur)
    3. Training Sequence (BROKEN by Flow 3, window expired 2 days ago)
       - Already broken — should skip LLM, just archive and remove
    """
    counts: dict[str, int] = {}

    # --- Pattern Definitions ---
    patterns = [
        {
            "_id": LIFECYCLE_LATE_DINNER_OID,
            "user_id": user_id,
            "pattern_id": "late_dinner_poor_sleep_lifecycle",
            "pattern_type": "simple_direct",
            "pattern_name": "Late Dinner → Poor Sleep",
            "pattern_description": "Eating dinner after 9pm tends to cause poor sleep quality",
            "modules_involved": ["nutrition", "sleep"],
            "confidence": "observing",
            "state": "active",
            "statistics": {
                "times_detected": 3,
                "times_confirmed": 2,
                "times_broken": 0,
                "first_detected": NOW - timedelta(days=30),
                "last_detected": NOW - timedelta(days=5),
                "confirmation_rate": 0.67,
            },
            "simple_direct_data": {
                "trigger_module": "nutrition",
                "trigger_condition": "Dinner or large meal consumed after 9:00 PM",
                "outcome_module": "sleep",
                "expected_outcome": "Sleep quality below baseline or duration under 6 hours",
                "typical_delay": "same_night",
                "strength": "moderate",
            },
            "warning_text": "You're eating late again. This usually affects your sleep.",
            "suggestion_text": "Try to finish dinner by 8:30 PM.",
            "intervention_type": "warning",
            "impact_level": "high",
            "actionability": "highly_actionable",
            "when_to_surface": {
                "timing": "trigger_detected",
                "channel": "voice_call",
                "frequency": "every_occurrence",
                "minimum_confidence": "emerging",
            },
            "user_interaction": {
                "times_surfaced": 2,
                "user_reactions": [],
                "last_surfaced": NOW - timedelta(days=5),
            },
            "invalidation": {"invalidated": False},
            "relevance_score": 70.0,
            "supporting_evidence": [
                {
                    "date": NOW - timedelta(days=20),
                    "description": "Initial discovery: dinner at 10:30pm, slept 5h.",
                    "event_ids": [],
                },
            ],
            "discovered_at": NOW - timedelta(days=30),
            "last_validated": NOW - timedelta(days=10),
            "discovery_job_id": "discovery_test",
            "created_at": NOW - timedelta(days=30),
            "updated_at": NOW - timedelta(days=5),
        },
        {
            "_id": LIFECYCLE_CAFFEINE_OID,
            "user_id": user_id,
            "pattern_id": "caffeine_sleep_lifecycle",
            "pattern_type": "simple_direct",
            "pattern_name": "Late Caffeine → Sleep Disruption",
            "pattern_description": "Consuming caffeine after 4pm disrupts sleep",
            "modules_involved": ["caffeine", "sleep"],
            "confidence": "observing",
            "state": "active",
            "statistics": {
                "times_detected": 2,
                "times_confirmed": 1,
                "times_broken": 0,
                "first_detected": NOW - timedelta(days=20),
                "last_detected": NOW - timedelta(days=5),
                "confirmation_rate": 0.50,
            },
            "simple_direct_data": {
                "trigger_module": "caffeine",
                "trigger_condition": "Caffeine consumed after 4:00 PM",
                "outcome_module": "sleep",
                "expected_outcome": "Difficulty falling asleep or sleep duration under 6.5 hours",
                "typical_delay": "same_night",
                "strength": "moderate",
            },
            "warning_text": "Late caffeine usually messes with your sleep.",
            "suggestion_text": "Try to keep caffeine before 2 PM.",
            "intervention_type": "warning",
            "impact_level": "medium",
            "actionability": "highly_actionable",
            "when_to_surface": {
                "timing": "trigger_detected",
                "channel": "voice_call",
                "frequency": "every_occurrence",
                "minimum_confidence": "emerging",
            },
            "user_interaction": {"times_surfaced": 1, "user_reactions": []},
            "invalidation": {"invalidated": False},
            "relevance_score": 60.0,
            "supporting_evidence": [],
            "discovered_at": NOW - timedelta(days=20),
            "last_validated": NOW - timedelta(days=10),
            "discovery_job_id": "discovery_test",
            "created_at": NOW - timedelta(days=20),
            "updated_at": NOW - timedelta(days=5),
        },
        {
            "_id": LIFECYCLE_TRAINING_SEQ_OID,
            "user_id": user_id,
            "pattern_id": "training_seq_lifecycle",
            "pattern_type": "multi_day_sequence",
            "pattern_name": "Hard Training + Poor Sleep → Low Energy",
            "pattern_description": "Intense training followed by poor sleep leads to low energy next day",
            "modules_involved": ["training", "sleep", "energy"],
            "confidence": "observing",
            "state": "active",
            "statistics": {
                "times_detected": 2,
                "times_confirmed": 1,
                "times_broken": 0,
                "first_detected": NOW - timedelta(days=30),
                "last_detected": NOW - timedelta(days=5),
                "confirmation_rate": 0.50,
            },
            "multi_day_sequence_data": {
                "sequence_steps": [
                    {"day": 1, "module": "training", "expected_event": "Intense training (RPE >= 7)", "is_trigger": True},
                    {"day": 1, "module": "sleep", "expected_event": "Poor sleep (< 6.5h)", "is_trigger": False},
                    {"day": 2, "module": "energy", "expected_event": "Low energy (< 5/10)", "is_trigger": False},
                ],
                "total_days": 2,
                "cascade_probability": 0.7,
            },
            "warning_text": "Hard training + poor sleep = low energy tomorrow.",
            "suggestion_text": "Prioritize sleep after intense sessions.",
            "intervention_type": "warning",
            "impact_level": "high",
            "actionability": "moderately_actionable",
            "when_to_surface": {
                "timing": "trigger_detected",
                "channel": "voice_call",
                "frequency": "every_occurrence",
                "minimum_confidence": "emerging",
            },
            "user_interaction": {"times_surfaced": 0, "user_reactions": []},
            "invalidation": {"invalidated": False},
            "relevance_score": 65.0,
            "supporting_evidence": [],
            "discovered_at": NOW - timedelta(days=30),
            "last_validated": NOW - timedelta(days=15),
            "discovery_job_id": "discovery_test",
            "created_at": NOW - timedelta(days=30),
            "updated_at": NOW - timedelta(days=5),
        },
    ]
    db["Pattern"].insert_many(patterns)
    counts["Pattern"] = 3

    # --- Tracking Instances ---
    # Window expired 2 days ago (end_date = NOW - 3 days, + 1 day buffer = NOW - 2 days < NOW)
    window_end = NOW - timedelta(days=3)
    triggered = NOW - timedelta(days=5)

    instances = [
        # Instance 1: Late dinner → should be CONFIRMED
        {
            "pattern_id": "late_dinner_poor_sleep_lifecycle",
            "pattern_object_id": str(LIFECYCLE_LATE_DINNER_OID),
            "instance_id": "late_dinner_poor_sleep_lifecycle_20260314",
            "triggered_at": triggered,
            "triggering_events": ["evt_dinner_late_001"],
            "status": "tracking",
            "daily_logs": [
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_dinner_late_001"],
                    "day_status": "on_track",
                    "notes": "Dinner at 10pm — butter chicken and rice, ~800 cal",
                },
                {
                    "day_number": 2,
                    "calendar_date": triggered + timedelta(days=1),
                    "relevant_event_ids": ["evt_sleep_poor_001"],
                    "day_status": "on_track",
                    "notes": "Slept 5.5 hours, quality 4/10. Woke up at 3am, couldn't fall back asleep.",
                },
            ],
            "relevance_window": {
                "start_date": triggered,
                "end_date": window_end,
                "total_days": 2,
                "current_day": 2,
            },
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [
                {
                    "surfaced_at": triggered,
                    "text_surfaced": "You're eating late again. This usually affects your sleep.",
                    "user_reaction": "acknowledged",
                    "guidance_followed": False,
                    "conversation_id": "conv_test_001",
                },
            ],
            "total_times_surfaced": 1,
            "user_followed_guidance": False,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered + timedelta(days=1),
            "expires_at": window_end + timedelta(days=5),
        },
        # Instance 2: Late caffeine → should be BROKEN (slept fine)
        {
            "pattern_id": "caffeine_sleep_lifecycle",
            "pattern_object_id": str(LIFECYCLE_CAFFEINE_OID),
            "instance_id": "caffeine_sleep_lifecycle_20260314",
            "triggered_at": triggered,
            "triggering_events": ["evt_caffeine_late_001"],
            "status": "tracking",
            "daily_logs": [
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_caffeine_late_001"],
                    "day_status": "on_track",
                    "notes": "Coffee at 5pm",
                },
                {
                    "day_number": 2,
                    "calendar_date": triggered + timedelta(days=1),
                    "relevant_event_ids": ["evt_sleep_good_001"],
                    "day_status": "deviating",
                    "notes": "Slept 8 hours, quality 8/10. No disruption despite late caffeine.",
                },
            ],
            "relevance_window": {
                "start_date": triggered,
                "end_date": window_end,
                "total_days": 2,
                "current_day": 2,
            },
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered + timedelta(days=1),
            "expires_at": window_end + timedelta(days=5),
        },
        # Instance 3: Training sequence → already BROKEN by Flow 3
        {
            "pattern_id": "training_seq_lifecycle",
            "pattern_object_id": str(LIFECYCLE_TRAINING_SEQ_OID),
            "instance_id": "training_seq_lifecycle_20260314",
            "triggered_at": triggered,
            "triggering_events": ["evt_training_hard_001"],
            "status": "broken",
            "daily_logs": [
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_training_hard_001"],
                    "day_status": "on_track",
                    "notes": "Hard push day, RPE 8",
                },
                {
                    "day_number": 2,
                    "calendar_date": triggered + timedelta(days=1),
                    "relevant_event_ids": ["evt_sleep_good_002"],
                    "day_status": "deviating",
                    "notes": "Slept 7.5 hours — good sleep despite hard training",
                },
            ],
            "relevance_window": {
                "start_date": triggered,
                "end_date": window_end,
                "total_days": 3,
                "current_day": 2,
            },
            "sequence_progress": {
                "steps_total": 3,
                "steps_completed": 1,
                "current_step": 2,
                "sequence_intact": False,
                "deviation_reason": "User reported 7.5h good sleep when poor sleep was expected at step 2",
            },
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "completion_reason": "sequence_broken",
            "completed_at": triggered + timedelta(days=1),
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered + timedelta(days=1),
            "expires_at": window_end + timedelta(days=5),
        },
    ]

    db["UserActivePatterns"].insert_one({
        "user_id": user_id,
        "active_patterns": instances,
        "metadata": {
            "total_active_patterns": 3,
            "last_updated": triggered + timedelta(days=1),
        },
        "created_at": triggered,
        "updated_at": triggered + timedelta(days=1),
    })
    counts["UserActivePatterns"] = 1

    total = sum(counts.values())
    logger.info("Seeded %d pattern lifecycle documents for user %s", total, user_id)
    return {"counts": counts}


# ===================================================================
# Pattern Lifecycle Edge Cases
# ===================================================================

LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID = ObjectId()
LIFECYCLE_EDGE_INVALIDATION_OID = ObjectId()
LIFECYCLE_EDGE_ORPHAN_OID = ObjectId()  # Will NOT have a Pattern doc


def seed_pattern_lifecycle_edge_cases(db: Database, user_id: str) -> dict[str, Any]:
    """Seed edge case patterns for lifecycle testing.

    Tests:
    1. emerging → confirmed transition (6 existing confirmations, this is #7, rate >60%)
    2. Invalidation (<30% rate after 5+ detections — 1 confirmed, 5 broken)
    3. contributes_to_validation=false (stats should NOT be updated)
    4. Orphaned instance (no parent Pattern doc exists)
    5. Instance still within 1-day buffer (should NOT be evaluated)
    6. Instance that's still actively tracking (status=tracking, window not expired)
    """
    counts: dict[str, int] = {}
    window_end = NOW - timedelta(days=3)
    triggered = NOW - timedelta(days=5)

    # --- Pattern 1: Almost confirmed (6 confirmations, emerging) ---
    db["Pattern"].insert_one({
        "_id": LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID,
        "user_id": user_id,
        "pattern_id": "edge_almost_confirmed",
        "pattern_type": "simple_direct",
        "pattern_name": "Hydration → Better Energy",
        "pattern_description": "Drinking 2L+ water correlates with higher energy",
        "modules_involved": ["nutrition", "energy"],
        "confidence": "emerging",
        "state": "active",
        "statistics": {
            "times_detected": 8,
            "times_confirmed": 6,
            "times_broken": 1,
            "first_detected": NOW - timedelta(days=60),
            "last_detected": NOW - timedelta(days=5),
            "confirmation_rate": 0.75,
        },
        "simple_direct_data": {
            "trigger_module": "nutrition",
            "trigger_condition": "Water intake >= 2L",
            "outcome_module": "energy",
            "expected_outcome": "Energy level >= 7/10",
            "typical_delay": "same_day",
            "strength": "moderate",
        },
        "warning_text": None,
        "suggestion_text": "Keep up the hydration — your energy is consistently better on 2L+ days.",
        "intervention_type": "encouragement",
        "impact_level": "medium",
        "actionability": "highly_actionable",
        "when_to_surface": {"timing": "check_in", "channel": "voice_call", "frequency": "daily_max_once", "minimum_confidence": "emerging"},
        "user_interaction": {"times_surfaced": 3, "user_reactions": []},
        "invalidation": {"invalidated": False},
        "relevance_score": 75.0,
        "supporting_evidence": [],
        "discovered_at": NOW - timedelta(days=60),
        "last_validated": NOW - timedelta(days=7),
        "discovery_job_id": "test",
        "created_at": NOW - timedelta(days=60),
        "updated_at": NOW - timedelta(days=5),
    })

    # --- Pattern 2: About to be invalidated (1 confirmed, 4 broken out of 5) ---
    db["Pattern"].insert_one({
        "_id": LIFECYCLE_EDGE_INVALIDATION_OID,
        "user_id": user_id,
        "pattern_id": "edge_invalidation",
        "pattern_type": "simple_direct",
        "pattern_name": "Morning Cardio → Better Mood",
        "pattern_description": "Morning cardio correlates with improved mood",
        "modules_involved": ["training", "mental_state"],
        "confidence": "observing",
        "state": "active",
        "statistics": {
            "times_detected": 5,
            "times_confirmed": 1,
            "times_broken": 4,
            "first_detected": NOW - timedelta(days=40),
            "last_detected": NOW - timedelta(days=5),
            "confirmation_rate": 0.20,
        },
        "simple_direct_data": {
            "trigger_module": "training",
            "trigger_condition": "Cardio session before 9am",
            "outcome_module": "mental_state",
            "expected_outcome": "Mood reported as good or great",
            "typical_delay": "same_day",
            "strength": "weak",
        },
        "warning_text": None,
        "suggestion_text": None,
        "insight_text": "Morning cardio seems to boost your mood.",
        "intervention_type": "insight",
        "impact_level": "low",
        "actionability": "awareness_only",
        "when_to_surface": {"timing": "check_in", "channel": "voice_call", "frequency": "once_per_pattern", "minimum_confidence": "emerging"},
        "user_interaction": {"times_surfaced": 0, "user_reactions": []},
        "invalidation": {"invalidated": False},
        "relevance_score": 30.0,
        "supporting_evidence": [],
        "discovered_at": NOW - timedelta(days=40),
        "last_validated": NOW - timedelta(days=20),
        "discovery_job_id": "test",
        "created_at": NOW - timedelta(days=40),
        "updated_at": NOW - timedelta(days=5),
    })

    counts["Pattern"] = 2

    # --- Instances ---
    instances = [
        # Instance 1: Should trigger emerging → confirmed (7th confirmation)
        {
            "pattern_id": "edge_almost_confirmed",
            "pattern_object_id": str(LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID),
            "instance_id": "edge_almost_confirmed_20260314",
            "triggered_at": triggered,
            "triggering_events": ["evt_hydration_001"],
            "status": "tracking",
            "daily_logs": [
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_hydration_001"],
                    "day_status": "on_track",
                    "notes": "Drank 2.5L water today",
                },
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_energy_high_001"],
                    "day_status": "on_track",
                    "notes": "Energy 8/10 — feeling great",
                },
            ],
            "relevance_window": {"start_date": triggered, "end_date": window_end, "total_days": 1, "current_day": 1},
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered,
            "expires_at": window_end + timedelta(days=5),
        },
        # Instance 2: Should trigger invalidation (6th broken, rate drops to ~17%)
        {
            "pattern_id": "edge_invalidation",
            "pattern_object_id": str(LIFECYCLE_EDGE_INVALIDATION_OID),
            "instance_id": "edge_invalidation_20260314",
            "triggered_at": triggered,
            "triggering_events": ["evt_cardio_morning_001"],
            "status": "tracking",
            "daily_logs": [
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_cardio_morning_001"],
                    "day_status": "on_track",
                    "notes": "30min morning run at 7am",
                },
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_mood_neutral_001"],
                    "day_status": "deviating",
                    "notes": "Mood reported as 'okay' — not the 'good/great' expected",
                },
            ],
            "relevance_window": {"start_date": triggered, "end_date": window_end, "total_days": 1, "current_day": 1},
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered,
            "expires_at": window_end + timedelta(days=5),
        },
        # Instance 3: contributes_to_validation=false — stats should NOT update
        {
            "pattern_id": "edge_almost_confirmed",
            "pattern_object_id": str(LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID),
            "instance_id": "edge_no_validation_20260314",
            "triggered_at": triggered,
            "triggering_events": ["evt_hydration_002"],
            "status": "tracking",
            "daily_logs": [
                {
                    "day_number": 1,
                    "calendar_date": triggered,
                    "relevant_event_ids": ["evt_hydration_002"],
                    "day_status": "on_track",
                    "notes": "Drank 3L water",
                },
            ],
            "relevance_window": {"start_date": triggered, "end_date": window_end, "total_days": 1, "current_day": 1},
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": False,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered,
            "expires_at": window_end + timedelta(days=5),
        },
        # Instance 4: Orphaned — no Pattern document exists for this pattern_id
        {
            "pattern_id": "nonexistent_pattern_deleted",
            "pattern_object_id": str(LIFECYCLE_EDGE_ORPHAN_OID),
            "instance_id": "orphan_instance_20260314",
            "triggered_at": triggered,
            "triggering_events": [],
            "status": "tracking",
            "daily_logs": [],
            "relevance_window": {"start_date": triggered, "end_date": window_end, "total_days": 1, "current_day": 1},
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": triggered,
            "last_updated": triggered,
            "expires_at": window_end + timedelta(days=5),
        },
        # Instance 5: Within 1-day buffer — should NOT be evaluated yet
        {
            "pattern_id": "edge_almost_confirmed",
            "pattern_object_id": str(LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID),
            "instance_id": "edge_within_buffer_20260319",
            "triggered_at": NOW - timedelta(hours=18),
            "triggering_events": ["evt_hydration_003"],
            "status": "tracking",
            "daily_logs": [],
            "relevance_window": {
                "start_date": NOW - timedelta(hours=18),
                "end_date": NOW - timedelta(hours=6),  # Ended 6 hours ago — within 1-day buffer
                "total_days": 1,
                "current_day": 1,
            },
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": NOW - timedelta(hours=18),
            "last_updated": NOW - timedelta(hours=6),
            "expires_at": NOW + timedelta(days=3),
        },
        # Instance 6: Still actively tracking (window not expired at all)
        {
            "pattern_id": "edge_almost_confirmed",
            "pattern_object_id": str(LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID),
            "instance_id": "edge_still_tracking_20260319",
            "triggered_at": NOW - timedelta(hours=3),
            "triggering_events": ["evt_hydration_004"],
            "status": "tracking",
            "daily_logs": [],
            "relevance_window": {
                "start_date": NOW - timedelta(hours=3),
                "end_date": NOW + timedelta(days=2),  # Ends in 2 days
                "total_days": 3,
                "current_day": 1,
            },
            "outcome_status": "pending",
            "outcome_events": [],
            "surfacing_history": [],
            "total_times_surfaced": 0,
            "contributes_to_validation": True,
            "validation_result": "pending",
            "created_at": NOW - timedelta(hours=3),
            "last_updated": NOW - timedelta(hours=3),
            "expires_at": NOW + timedelta(days=5),
        },
    ]

    db["UserActivePatterns"].insert_one({
        "user_id": user_id,
        "active_patterns": instances,
        "metadata": {"total_active_patterns": len(instances), "last_updated": NOW},
        "created_at": triggered,
        "updated_at": NOW,
    })
    counts["UserActivePatterns"] = 1

    total = sum(counts.values())
    logger.info("Seeded %d pattern lifecycle edge case documents for user %s", total, user_id)
    return {"counts": counts}
