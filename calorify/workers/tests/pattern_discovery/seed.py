"""
Seed realistic dummy data for Pattern Discovery pipeline testing.

Persona: "Priya" — 27F, Mumbai, experienced gym-goer (PPL split, 6 days/week).
High protein diet (~2000 cal/day), takes creatine + vitamin D + whey.
Social drinker. Currently in follicular phase (cycle day ~12-19 during window).

Timeline: 8 days of data (Day 1 = 8 days ago, Day 8 = yesterday).
- Morning conversation ~11 AM (logs sleep, meals, supplements, mood)
- Evening workout mode ~5 PM (logs training)
- 1 rest day (Day 5 / Saturday)

Intentional pattern (simple_direct):
    Late dinner (after 9 PM) on Days 4 and 7 → poor sleep those nights.

Organic data:
    - Alcohol on Day 4 evening (Friday social dinner)
    - Low energy on Day 5 morning (after alcohol + poor sleep)
    - Work stress on Day 7 (caused the late dinner)
    - Everything else is natural/consistent

Usage:
    from calorify.workers.tests.pattern_discovery.seed import seed_all
    seed_all(db, user_id)
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from bson import ObjectId
from pymongo.database import Database

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Timeline helpers
# ---------------------------------------------------------------------------

def _day(offset: int, hour: int = 12, minute: int = 0) -> datetime:
    """Return a UTC datetime for N days ago at the given hour.

    offset=1 means yesterday, offset=8 means 8 days ago.
    """
    base = datetime.now(timezone.utc).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )
    return base - timedelta(days=offset)


def _base_event(
    user_id: str,
    module: str,
    event_date: datetime,
    *,
    logged_via: str = "voice_conversation",
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Common base fields for every event document."""
    now = datetime.now(timezone.utc)
    return {
        "user_id": user_id,
        "module": module,
        "event_date": event_date,
        "timestamp": event_date,
        "logged_via": logged_via,
        "conversation_id": conversation_id,
        "deleted": False,
        "processed": True,
        "created_at": event_date,
        "updated_at": event_date,
    }


def _insert(db: Database, collection: str, docs: list[dict]) -> int:
    """Insert docs into a collection and return count."""
    if not docs:
        return 0
    db[collection].insert_many(docs)
    logger.info("Inserted %d docs into %s", len(docs), collection)
    return len(docs)


# ===================================================================
# Day-by-day plan (reference for all seed functions)
# ===================================================================
#
# Day 1 (8 days ago, Tue): Push day. Normal eating. Good sleep. Coffee.
# Day 2 (7 days ago, Wed): Pull day. Normal eating. Good sleep. Coffee.
# Day 3 (6 days ago, Thu): Leg day. Normal eating. Good sleep. Coffee.
# Day 4 (5 days ago, Fri): Upper body. **LATE DINNER 10 PM** (out with
#                           friends). **Alcohol** (2 wines). Coffee.
# Day 5 (4 days ago, Sat): **REST DAY**. **POOR SLEEP** (5.5h, quality 4).
#                           **Low energy** (4/10). Higher calories. Coffee.
# Day 6 (3 days ago, Sun): Pull day. Recovered. Normal eating. Coffee.
# Day 7 (2 days ago, Mon): Leg day. **LATE DINNER 9:30 PM** (work stress).
#                           Coffee. Contextual: work deadline.
# Day 8 (1 day ago, Tue):  Push day. **POOR SLEEP** (5.5h, quality 5).
#                           Lower energy (5/10). Normal dinner 7 PM. Coffee.
#
# Conversation IDs: conv_day{N}_am, conv_day{N}_pm


# ===================================================================
# Main entry point
# ===================================================================


def seed_all(db: Database, user_id: str) -> dict[str, int]:
    """Seed all test data. Returns counts per collection."""
    counts: dict[str, int] = {}

    # Module memory ObjectIds (we need these for VoiceAIMemory refs)
    mem_ids = {
        "nutrition": ObjectId(),
        "sleep": ObjectId(),
        "training": ObjectId(),
        "energy": ObjectId(),
        "caffeine": ObjectId(),
        "alcohol": ObjectId(),
        "supplements": ObjectId(),
        "mental_state": ObjectId(),
    }

    counts["VoiceAIMemory"] = _seed_voice_ai_memory(db, user_id, mem_ids)
    counts.update(_seed_module_memories(db, user_id, mem_ids))
    counts["CalorieEvent"] = _seed_nutrition_events(db, user_id)
    counts["SleepEvent"] = _seed_sleep_events(db, user_id)
    counts["EnergyEvent"] = _seed_energy_events(db, user_id)
    counts["TrainingEvent"] = _seed_training_events(db, user_id)
    counts["AlcoholEvent"] = _seed_alcohol_events(db, user_id)
    counts["SupplementEvent"] = _seed_supplement_events(db, user_id)
    counts["CaffeineEvent"] = _seed_caffeine_events(db, user_id)
    counts["MentalStateEvent"] = _seed_mental_state_events(db, user_id)
    counts["HungerSatietyEvent"] = _seed_hunger_satiety_events(db, user_id)
    counts["ContextualEvent"] = _seed_contextual_events(db, user_id)
    counts["MenstrualCycleEvent"] = _seed_menstrual_cycle_events(db, user_id)
    # RecoveryCheckin, RecoveryAction, CompetitionEvent, IllnessEvent,
    # InjuryEvent, BodyCompositionEvent — empty (realistic for 8-day user)

    total = sum(counts.values())
    logger.info("Seeded %d total documents: %s", total, counts)
    return counts


# ===================================================================
# VoiceAIMemory (core memory hub)
# ===================================================================


def _seed_voice_ai_memory(
    db: Database, user_id: str, mem_ids: dict[str, ObjectId]
) -> int:
    doc = {
        "user_id": user_id,
        "user_profile": {
            "gender": "female",
            "age": 27,
            "location": "Mumbai",
            "timezone": "Asia/Kolkata",
            "occupation": "Software Engineer",
        },
        "preferences": {
            "dietary": {
                "type": "omnivore",
                "restrictions": [],
                "food_preferences": ["high_protein", "home_cooked", "indian_cuisine"],
                "eating_style": "structured",
            },
            "training": {
                "training_modality": ["strength"],
                "environment": "gym",
                "training_partner": "solo",
            },
            "lifestyle": {
                "workout_timing_preference": "evening",
                "sleep_routine_preference": ["consistent_schedule"],
                "typical_schedule": "9_to_5",
            },
            "alcohol": {
                "drinks_alcohol": True,
                "preferred_drinks": ["wine"],
                "typical_frequency": "occasionally",
                "typical_amount": "1-2 drinks",
            },
            "contextual": {
                "work_type": "office",
                "stress_management_methods": ["exercise", "reading"],
            },
            "communication": {
                "preferred_name": "Priya",
                "tone_preference": "casual",
                "detail_level": "moderate",
                "asks_follow_up_questions": True,
            },
        },
        "goals": {
            "primary_goal": "body_recomposition",
            "specific_goals": [
                {
                    "goal_id": str(ObjectId()),
                    "module": "training",
                    "goal_description": "Squat 80kg for 5 reps",
                    "target_value": 80,
                    "target_date": None,
                    "status": "active",
                    "created_at": _day(9),
                },
                {
                    "goal_id": str(ObjectId()),
                    "module": "nutrition",
                    "goal_description": "Hit 130g protein daily",
                    "target_value": 130,
                    "target_date": None,
                    "status": "active",
                    "created_at": _day(9),
                },
            ],
            "current_focus": ["increase_protein", "sleep_consistency", "progressive_overload"],
        },
        "recent_mentions": [
            {
                "mention_id": str(ObjectId()),
                "mention": "Started creatine loading this week",
                "category": "experiment",
                "related_module": "supplements",
                "actionable": True,
                "extracted_info": {"old_value": None, "new_value": "creatine 5g daily"},
                "first_mentioned": _day(8),
                "last_mentioned": _day(8),
                "mention_count": 1,
                "expires_at": _day(8) + timedelta(days=30),
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
        ],
        "module_memory": {
            "nutrition_memory_id": mem_ids["nutrition"],
            "supplements_memory_id": mem_ids["supplements"],
            "caffeine_memory_id": mem_ids["caffeine"],
            "alcohol_memory_id": mem_ids["alcohol"],
            "training_memory_id": mem_ids["training"],
            "competition_memory_id": None,
            "sleep_memory_id": mem_ids["sleep"],
            "recovery_memory_id": None,
            "energy_memory_id": mem_ids["energy"],
            "mental_memory_id": mem_ids["mental_state"],
            "menstrual_memory_id": None,
            "illness_memory_id": None,
            "contextual_memory_id": None,
            "hunger_satiety_memory_id": None,
            "body_composition_memory_id": None,
        },
        "onboarding": {
            "completed": True,
            "completed_at": _day(9),
            "initial_data_collected": {
                "gender": True,
                "goals": True,
                "dietary_preferences": True,
                "training_background": True,
                "sleep_habits": True,
                "menstrual_cycle_info": True,
            },
        },
        "metadata": {
            "created_at": _day(9),
            "last_updated": _day(1),
            "last_conversation": _day(1, hour=11),
            "last_pattern_detection_run": None,
            "last_memory_update_run": _day(1),
            "memory_version": 1,
            "total_conversations": 16,
            "total_events_logged": 65,
        },
    }
    db["VoiceAIMemory"].insert_one(doc)
    return 1


# ===================================================================
# Module Memories (progressively built over 8 nightly jobs)
# ===================================================================


def _seed_module_memories(
    db: Database, user_id: str, mem_ids: dict[str, ObjectId]
) -> dict[str, int]:
    """Seed module memory documents that the nightly job would have built."""
    now = _day(1)
    counts: dict[str, int] = {}

    # --- NutritionMemory ---
    db["NutritionMemory"].insert_one({
        "_id": mem_ids["nutrition"],
        "user_id": user_id,
        "module": "nutrition",
        "baselines": {
            "meal_timing": {
                "breakfast_usual": "8:30am",
                "lunch_usual": "12:30pm",
                "dinner_usual": "7:30pm",
                "late_dinner_threshold": "9:00pm",
            },
            "last_calculated": now,
        },
        "templates": {
            "usual_breakfast": {
                "items": [
                    {"food_name": "oats", "typical_quantity": "1 cup", "typical_calories": 300},
                    {"food_name": "banana", "typical_quantity": "1 medium", "typical_calories": 105},
                    {"food_name": "whey protein", "typical_quantity": "1 scoop", "typical_calories": 120},
                ],
                "last_seen": _day(1),
                "frequency_14d": 7,
                "status": "emerging",
            },
            "usual_lunch": {
                "items": [
                    {"food_name": "rice", "typical_quantity": "1 cup"},
                    {"food_name": "dal", "typical_quantity": "1 bowl"},
                    {"food_name": "vegetables", "typical_quantity": "1 serving"},
                    {"food_name": "curd", "typical_quantity": "1 bowl"},
                ],
                "last_seen": _day(1),
                "frequency_14d": 6,
                "status": "emerging",
            },
            "usual_dinner": {
                "items": [
                    {"food_name": "chicken/paneer", "typical_quantity": "150g"},
                    {"food_name": "rice/roti", "typical_quantity": "1 serving"},
                    {"food_name": "salad", "typical_quantity": "1 bowl"},
                ],
                "last_seen": _day(1),
                "frequency_14d": 5,
                "status": "emerging",
            },
            "usual_post_workout": {
                "items": [
                    {"food_name": "whey shake", "typical_quantity": "1 scoop", "typical_calories": 120},
                    {"food_name": "banana", "typical_quantity": "1 medium", "typical_calories": 105},
                ],
                "timing_after_workout": "within 30 min",
                "last_seen": _day(1),
                "frequency_14d": 6,
                "status": "emerging",
            },
        },
        "memory_notes": (
            "Priya follows a structured high-protein diet, mostly home-cooked Indian meals. "
            "Targets ~2000 cal and 130g protein daily. Eats oats + whey for breakfast consistently. "
            "Occasionally eats out on Fridays — tends to eat later and higher calories when dining out. "
            "Tracks macros but estimates portions rather than weighing."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["NutritionMemory"] = 1

    # --- SleepMemory ---
    db["SleepMemory"].insert_one({
        "_id": mem_ids["sleep"],
        "user_id": user_id,
        "module": "sleep",
        "baselines": {
            "bedtime_usual": "11:00pm",
            "duration_usual": 7.0,
            "last_calculated": now,
        },
        "templates": {
            "usual_bedtime_routine": {
                "activities": ["reading", "no_screens_30min"],
                "typical_start_time": "10:30pm",
                "last_done": _day(2),
                "frequency_14d": 5,
                "status": "emerging",
            },
        },
        "memory_notes": (
            "Generally sleeps 7-7.5h on training days. Sleep quality drops notably when "
            "eating dinner after 9 PM — has happened twice in the last week. "
            "Tries to avoid screens before bed but not always consistent. "
            "No sleep supplements currently."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["SleepMemory"] = 1

    # --- TrainingMemory ---
    db["TrainingMemory"].insert_one({
        "_id": mem_ids["training"],
        "user_id": user_id,
        "module": "training",
        "templates": {
            "usual_split": "push/pull/legs",
            "tuesday": [{
                "name": "Push A",
                "training_type": "strength",
                "muscle_groups": ["chest", "shoulders", "triceps"],
                "exercises": [
                    {"exercise_name": "Bench Press", "typical_sets": 4, "typical_reps": 8, "typical_weight_kg": 60, "equipment": "barbell"},
                    {"exercise_name": "OHP", "typical_sets": 3, "typical_reps": 10, "typical_weight_kg": 30, "equipment": "barbell"},
                    {"exercise_name": "Cable Flies", "typical_sets": 3, "typical_reps": 12, "equipment": "cable"},
                ],
                "typical_time_of_day": "17:00",
                "typical_duration_minutes": 65,
                "typical_rpe": 7.5,
                "last_done": _day(1),
                "frequency_14d": 2,
                "status": "emerging",
            }],
            "wednesday": [{
                "name": "Pull A",
                "training_type": "strength",
                "muscle_groups": ["back", "biceps", "rear_delts"],
                "exercises": [
                    {"exercise_name": "Barbell Row", "typical_sets": 4, "typical_reps": 8, "typical_weight_kg": 50, "equipment": "barbell"},
                    {"exercise_name": "Lat Pulldown", "typical_sets": 3, "typical_reps": 10, "equipment": "cable"},
                    {"exercise_name": "Face Pulls", "typical_sets": 3, "typical_reps": 15, "equipment": "cable"},
                ],
                "typical_time_of_day": "17:00",
                "typical_duration_minutes": 60,
                "typical_rpe": 7.0,
                "last_done": _day(7),
                "frequency_14d": 2,
                "status": "emerging",
            }],
            "thursday": [{
                "name": "Legs A",
                "training_type": "strength",
                "muscle_groups": ["quads", "hamstrings", "glutes", "calves"],
                "exercises": [
                    {"exercise_name": "Squat", "typical_sets": 5, "typical_reps": 5, "typical_weight_kg": 75, "equipment": "barbell"},
                    {"exercise_name": "Romanian Deadlift", "typical_sets": 3, "typical_reps": 10, "typical_weight_kg": 50, "equipment": "barbell"},
                    {"exercise_name": "Leg Press", "typical_sets": 3, "typical_reps": 12, "equipment": "machine"},
                ],
                "typical_time_of_day": "17:00",
                "typical_duration_minutes": 70,
                "typical_rpe": 8.0,
                "last_done": _day(6),
                "frequency_14d": 2,
                "status": "emerging",
            }],
            "friday": [{
                "name": "Upper B",
                "training_type": "strength",
                "muscle_groups": ["chest", "back", "shoulders"],
                "typical_time_of_day": "17:00",
                "typical_duration_minutes": 60,
                "typical_rpe": 7.0,
                "last_done": _day(5),
                "frequency_14d": 1,
                "status": "fading",
            }],
            "sunday": [{
                "name": "Pull B",
                "training_type": "strength",
                "muscle_groups": ["back", "biceps"],
                "typical_time_of_day": "17:00",
                "typical_duration_minutes": 55,
                "typical_rpe": 7.0,
                "last_done": _day(3),
                "frequency_14d": 1,
                "status": "fading",
            }],
            "monday": [{
                "name": "Legs B",
                "training_type": "strength",
                "muscle_groups": ["quads", "hamstrings", "glutes"],
                "typical_time_of_day": "17:00",
                "typical_duration_minutes": 65,
                "typical_rpe": 7.5,
                "last_done": _day(2),
                "frequency_14d": 1,
                "status": "fading",
            }],
        },
        "memory_notes": (
            "Priya follows a PPL (push/pull/legs) split, training 6 days per week with "
            "Saturday as rest day. Experienced lifter — been training consistently for 2+ years. "
            "Currently focused on progressive overload for squats (goal: 80kg x 5). "
            "Trains in the evening around 5 PM after work. Session duration ~60-70 min."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["TrainingMemory"] = 1

    # --- EnergyMemory ---
    db["EnergyMemory"].insert_one({
        "_id": mem_ids["energy"],
        "user_id": user_id,
        "module": "energy",
        "baselines": {
            "typical_energy_level": 6.8,
            "last_calculated": now,
        },
        "memory_notes": (
            "Energy typically 7/10 on well-rested training days. Drops to 4-5/10 after "
            "poor sleep nights. Morning energy tends to set the tone for the day. "
            "Post-workout energy is usually high."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["EnergyMemory"] = 1

    # --- CaffeineMemory ---
    db["CaffeineMemory"].insert_one({
        "_id": mem_ids["caffeine"],
        "user_id": user_id,
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "8:00am",
            "late_caffeine_threshold": "2:00pm",
            "last_calculated": now,
        },
        "templates": {
            "morning_caffeine": {
                "source": "coffee",
                "usual_time": "8:00am",
                "last_consumed": _day(1),
                "frequency_14d": 8,
                "status": "emerging",
            },
        },
        "memory_notes": (
            "One black coffee every morning around 8 AM. No afternoon caffeine. "
            "No pre-workout supplements with caffeine."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["CaffeineMemory"] = 1

    # --- AlcoholMemory ---
    db["AlcoholMemory"].insert_one({
        "_id": mem_ids["alcohol"],
        "user_id": user_id,
        "module": "alcohol",
        "baselines": {
            "drinks_alcohol": True,
            "typical_days": ["friday"],
            "last_calculated": now,
        },
        "templates": {
            "typical_session": {
                "drink_types": ["wine"],
                "typical_amount": 2,
                "last_consumed": _day(5),
                "frequency_30d": 1,
                "status": "fading",
            },
        },
        "memory_notes": (
            "Social drinker — usually wine when out with friends. "
            "Had 2 glasses of wine last Friday at dinner. "
            "Noticed poor sleep and low energy the next morning."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["AlcoholMemory"] = 1

    # --- SupplementsMemory ---
    db["SupplementsMemory"].insert_one({
        "_id": mem_ids["supplements"],
        "user_id": user_id,
        "module": "supplements",
        "templates": {
            "usual_supplements": [
                {
                    "supplement_name": "Creatine Monohydrate",
                    "typical_dosage": "5g",
                    "typical_timing": "morning",
                    "last_taken": _day(1),
                    "frequency_14d": 8,
                    "status": "emerging",
                },
                {
                    "supplement_name": "Vitamin D3",
                    "typical_dosage": "2000 IU",
                    "typical_timing": "morning",
                    "last_taken": _day(1),
                    "frequency_14d": 8,
                    "status": "emerging",
                },
                {
                    "supplement_name": "Whey Protein",
                    "typical_dosage": "1 scoop (30g)",
                    "typical_timing": "post_workout",
                    "last_taken": _day(1),
                    "frequency_14d": 7,
                    "status": "emerging",
                },
            ],
            "morning_stack": ["Creatine Monohydrate", "Vitamin D3"],
        },
        "memory_notes": (
            "Takes creatine (5g) and vitamin D (2000 IU) every morning with breakfast. "
            "Whey protein shake post-workout on training days. Started creatine recently."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["SupplementsMemory"] = 1

    # --- MentalStateMemory ---
    db["MentalStateMemory"].insert_one({
        "_id": mem_ids["mental_state"],
        "user_id": user_id,
        "module": "mental_state",
        "baselines": {
            "typical_mood": "good",
            "typical_stress_level": "low",
            "last_calculated": now,
        },
        "memory_notes": (
            "Generally positive mood. Motivated by gym progress. "
            "Work deadlines occasionally cause stress — last Monday was stressful (project deadline). "
            "Uses exercise as primary stress relief."
        ),
        "metadata": {"created_at": _day(9), "last_updated": now, "last_updated_by": "nightly_job"},
    })
    counts["MentalStateMemory"] = 1

    return counts


# ===================================================================
# CalorieEvent (Nutrition) — 8 days, 2-3 meals/day
# ===================================================================


def _seed_nutrition_events(db: Database, user_id: str) -> int:
    docs = []

    # --- Day 1 (8 days ago, Tue) — normal ---
    d = _day(8)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with banana", "quantity": "1 bowl", "calories": 350, "protein_g": 25, "carbs_g": 50, "fat_g": 8},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 470, "total_protein_g": 49, "total_carbs_g": 53, "total_fat_g": 9,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=30)),
        "meal_type": "lunch", "meal_time": "12:30pm",
        "foods": [{"food_name": "Dal", "quantity": "1 bowl", "calories": 180, "protein_g": 12, "carbs_g": 25, "fat_g": 4},
                  {"food_name": "Rice", "quantity": "1 cup", "calories": 200, "protein_g": 4, "carbs_g": 45, "fat_g": 0.5},
                  {"food_name": "Chicken curry", "quantity": "150g", "calories": 250, "protein_g": 30, "carbs_g": 5, "fat_g": 12}],
        "total_calories": 630, "total_protein_g": 46, "total_carbs_g": 75, "total_fat_g": 16.5,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=19, minute=30)),
        "meal_type": "dinner", "meal_time": "7:30pm",
        "foods": [{"food_name": "Paneer tikka", "quantity": "200g", "calories": 350, "protein_g": 28, "carbs_g": 8, "fat_g": 22},
                  {"food_name": "Roti", "quantity": "2", "calories": 200, "protein_g": 6, "carbs_g": 36, "fat_g": 4},
                  {"food_name": "Salad", "quantity": "1 bowl", "calories": 50, "protein_g": 2, "carbs_g": 8, "fat_g": 1}],
        "total_calories": 600, "total_protein_g": 36, "total_carbs_g": 52, "total_fat_g": 27,
        "meal_context": "home_cooked", "notes": None})

    # --- Day 2 (7 days ago, Wed) — normal ---
    d = _day(7)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with berries", "quantity": "1 bowl", "calories": 330, "protein_g": 22, "carbs_g": 48, "fat_g": 8},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 450, "total_protein_g": 46, "total_carbs_g": 51, "total_fat_g": 9,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=30)),
        "meal_type": "lunch", "meal_time": "12:30pm",
        "foods": [{"food_name": "Rajma rice", "quantity": "1 plate", "calories": 420, "protein_g": 18, "carbs_g": 65, "fat_g": 8},
                  {"food_name": "Curd", "quantity": "1 bowl", "calories": 80, "protein_g": 5, "carbs_g": 6, "fat_g": 4}],
        "total_calories": 500, "total_protein_g": 23, "total_carbs_g": 71, "total_fat_g": 12,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=19, minute=30)),
        "meal_type": "dinner", "meal_time": "7:30pm",
        "foods": [{"food_name": "Grilled chicken breast", "quantity": "200g", "calories": 330, "protein_g": 50, "carbs_g": 0, "fat_g": 12},
                  {"food_name": "Sweet potato", "quantity": "1 medium", "calories": 110, "protein_g": 2, "carbs_g": 26, "fat_g": 0},
                  {"food_name": "Steamed broccoli", "quantity": "1 cup", "calories": 55, "protein_g": 4, "carbs_g": 10, "fat_g": 0.5}],
        "total_calories": 495, "total_protein_g": 56, "total_carbs_g": 36, "total_fat_g": 12.5,
        "meal_context": "home_cooked", "notes": None})

    # --- Day 3 (6 days ago, Thu) — normal ---
    d = _day(6)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with banana and peanut butter", "quantity": "1 bowl", "calories": 420, "protein_g": 28, "carbs_g": 52, "fat_g": 14},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 540, "total_protein_g": 52, "total_carbs_g": 55, "total_fat_g": 15,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=45)),
        "meal_type": "lunch", "meal_time": "12:45pm",
        "foods": [{"food_name": "Chicken biryani (homemade)", "quantity": "1 plate", "calories": 550, "protein_g": 35, "carbs_g": 60, "fat_g": 16}],
        "total_calories": 550, "total_protein_g": 35, "total_carbs_g": 60, "total_fat_g": 16,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=19, minute=30)),
        "meal_type": "dinner", "meal_time": "7:30pm",
        "foods": [{"food_name": "Egg bhurji", "quantity": "4 eggs", "calories": 360, "protein_g": 28, "carbs_g": 4, "fat_g": 26},
                  {"food_name": "Multigrain roti", "quantity": "2", "calories": 180, "protein_g": 6, "carbs_g": 32, "fat_g": 3}],
        "total_calories": 540, "total_protein_g": 34, "total_carbs_g": 36, "total_fat_g": 29,
        "meal_context": "home_cooked", "notes": None})

    # --- Day 4 (5 days ago, Fri) — **LATE DINNER 10 PM** (out with friends) ---
    d = _day(5)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with banana", "quantity": "1 bowl", "calories": 350, "protein_g": 25, "carbs_g": 50, "fat_g": 8},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 470, "total_protein_g": 49, "total_carbs_g": 53, "total_fat_g": 9,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=30)),
        "meal_type": "lunch", "meal_time": "12:30pm",
        "foods": [{"food_name": "Chole rice", "quantity": "1 plate", "calories": 480, "protein_g": 16, "carbs_g": 68, "fat_g": 14}],
        "total_calories": 480, "total_protein_g": 16, "total_carbs_g": 68, "total_fat_g": 14,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=22, minute=0)),
        "meal_type": "dinner", "meal_time": "10:00pm",
        "foods": [{"food_name": "Butter chicken", "quantity": "1 serving", "calories": 450, "protein_g": 32, "carbs_g": 12, "fat_g": 30},
                  {"food_name": "Naan", "quantity": "2", "calories": 320, "protein_g": 8, "carbs_g": 52, "fat_g": 8},
                  {"food_name": "Gulab jamun", "quantity": "2 pieces", "calories": 180, "protein_g": 2, "carbs_g": 30, "fat_g": 6}],
        "total_calories": 950, "total_protein_g": 42, "total_carbs_g": 94, "total_fat_g": 44,
        "meal_context": "restaurant",
        "notes": "Dinner out with friends. Ate much later than usual."})

    # --- Day 5 (4 days ago, Sat) — REST DAY, higher calories, comfort food ---
    d = _day(4)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=10, minute=0)),
        "meal_type": "breakfast", "meal_time": "10:00am",
        "foods": [{"food_name": "Aloo paratha", "quantity": "2", "calories": 400, "protein_g": 10, "carbs_g": 52, "fat_g": 16},
                  {"food_name": "Curd", "quantity": "1 bowl", "calories": 80, "protein_g": 5, "carbs_g": 6, "fat_g": 4}],
        "total_calories": 480, "total_protein_g": 15, "total_carbs_g": 58, "total_fat_g": 20,
        "meal_context": "home_cooked", "notes": "Late breakfast, woke up tired."})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=13, minute=30)),
        "meal_type": "lunch", "meal_time": "1:30pm",
        "foods": [{"food_name": "Maggi noodles", "quantity": "2 packets", "calories": 420, "protein_g": 10, "carbs_g": 58, "fat_g": 16}],
        "total_calories": 420, "total_protein_g": 10, "total_carbs_g": 58, "total_fat_g": 16,
        "meal_context": "home_cooked", "notes": "Lazy day, quick meal."})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=20, minute=0)),
        "meal_type": "dinner", "meal_time": "8:00pm",
        "foods": [{"food_name": "Pizza (ordered)", "quantity": "4 slices", "calories": 880, "protein_g": 32, "carbs_g": 96, "fat_g": 36}],
        "total_calories": 880, "total_protein_g": 32, "total_carbs_g": 96, "total_fat_g": 36,
        "meal_context": "takeout", "notes": "Ordered in. Not feeling great."})

    # --- Day 6 (3 days ago, Sun) — recovered, back to normal ---
    d = _day(3)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with banana", "quantity": "1 bowl", "calories": 350, "protein_g": 25, "carbs_g": 50, "fat_g": 8},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 470, "total_protein_g": 49, "total_carbs_g": 53, "total_fat_g": 9,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=30)),
        "meal_type": "lunch", "meal_time": "12:30pm",
        "foods": [{"food_name": "Chicken curry", "quantity": "200g", "calories": 300, "protein_g": 35, "carbs_g": 8, "fat_g": 14},
                  {"food_name": "Rice", "quantity": "1 cup", "calories": 200, "protein_g": 4, "carbs_g": 45, "fat_g": 0.5}],
        "total_calories": 500, "total_protein_g": 39, "total_carbs_g": 53, "total_fat_g": 14.5,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=19, minute=30)),
        "meal_type": "dinner", "meal_time": "7:30pm",
        "foods": [{"food_name": "Fish curry", "quantity": "200g", "calories": 280, "protein_g": 38, "carbs_g": 6, "fat_g": 12},
                  {"food_name": "Rice", "quantity": "1 cup", "calories": 200, "protein_g": 4, "carbs_g": 45, "fat_g": 0.5},
                  {"food_name": "Salad", "quantity": "1 bowl", "calories": 50, "protein_g": 2, "carbs_g": 8, "fat_g": 1}],
        "total_calories": 530, "total_protein_g": 44, "total_carbs_g": 59, "total_fat_g": 13.5,
        "meal_context": "home_cooked", "notes": None})

    # --- Day 7 (2 days ago, Mon) — **LATE DINNER 9:30 PM** (work stress) ---
    d = _day(2)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with banana", "quantity": "1 bowl", "calories": 350, "protein_g": 25, "carbs_g": 50, "fat_g": 8},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 470, "total_protein_g": 49, "total_carbs_g": 53, "total_fat_g": 9,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=30)),
        "meal_type": "lunch", "meal_time": "12:30pm",
        "foods": [{"food_name": "Dal tadka", "quantity": "1 bowl", "calories": 200, "protein_g": 14, "carbs_g": 28, "fat_g": 5},
                  {"food_name": "Rice", "quantity": "1 cup", "calories": 200, "protein_g": 4, "carbs_g": 45, "fat_g": 0.5},
                  {"food_name": "Chicken tikka", "quantity": "150g", "calories": 250, "protein_g": 35, "carbs_g": 3, "fat_g": 10}],
        "total_calories": 650, "total_protein_g": 53, "total_carbs_g": 76, "total_fat_g": 15.5,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=21, minute=30)),
        "meal_type": "dinner", "meal_time": "9:30pm",
        "foods": [{"food_name": "Pasta with chicken", "quantity": "1 large plate", "calories": 650, "protein_g": 35, "carbs_g": 72, "fat_g": 22}],
        "total_calories": 650, "total_protein_g": 35, "total_carbs_g": 72, "total_fat_g": 22,
        "meal_context": "home_cooked",
        "notes": "Ate late — was stuck working on a project deadline."})

    # --- Day 8 (1 day ago, Tue) — normal dinner, back on track ---
    d = _day(1)
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=8, minute=30)),
        "meal_type": "breakfast", "meal_time": "8:30am",
        "foods": [{"food_name": "Oats with banana", "quantity": "1 bowl", "calories": 350, "protein_g": 25, "carbs_g": 50, "fat_g": 8},
                  {"food_name": "Whey protein shake", "quantity": "1 scoop", "calories": 120, "protein_g": 24, "carbs_g": 3, "fat_g": 1}],
        "total_calories": 470, "total_protein_g": 49, "total_carbs_g": 53, "total_fat_g": 9,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=12, minute=30)),
        "meal_type": "lunch", "meal_time": "12:30pm",
        "foods": [{"food_name": "Chicken rice bowl", "quantity": "1 bowl", "calories": 520, "protein_g": 40, "carbs_g": 55, "fat_g": 12}],
        "total_calories": 520, "total_protein_g": 40, "total_carbs_g": 55, "total_fat_g": 12,
        "meal_context": "home_cooked", "notes": None})
    docs.append({**_base_event(user_id, "nutrition", d.replace(hour=19, minute=0)),
        "meal_type": "dinner", "meal_time": "7:00pm",
        "foods": [{"food_name": "Dal rice", "quantity": "1 plate", "calories": 380, "protein_g": 16, "carbs_g": 58, "fat_g": 8},
                  {"food_name": "Cucumber raita", "quantity": "1 bowl", "calories": 70, "protein_g": 4, "carbs_g": 6, "fat_g": 3}],
        "total_calories": 450, "total_protein_g": 20, "total_carbs_g": 64, "total_fat_g": 11,
        "meal_context": "home_cooked", "notes": "Ate early tonight — trying to get back on schedule."})

    return _insert(db, "CalorieEvent", docs)


# ===================================================================
# SleepEvent — 8 nights (poor sleep on nights after Day 4 and Day 7)
# ===================================================================


def _seed_sleep_events(db: Database, user_id: str) -> int:
    docs = []
    sleep_data = [
        # (offset, bedtime, wake, duration, quality, restfulness, notes)
        (8, "11:00pm", "6:30am", 7.5, 8, "rested", None),
        (7, "11:15pm", "6:30am", 7.25, 7, "rested", None),
        (6, "11:00pm", "6:15am", 7.25, 7, "okay", "Legs were sore from leg day."),
        (5, "12:30am", "6:00am", 5.5, 4, "tired",
         "Went to bed very late after dinner out. Restless sleep, woke up once."),
        (4, "11:30pm", "7:30am", 8.0, 7, "rested",
         "Slept in on Saturday. Recovered from bad night."),
        (3, "10:45pm", "6:15am", 7.5, 8, "very_rested", None),
        (2, "12:00am", "5:30am", 5.5, 5, "tired",
         "Couldn't fall asleep after eating late. Mind racing about work."),
        (1, "11:00pm", "6:30am", 7.5, 7, "rested",
         "Better night. Ate dinner early."),
    ]

    for offset, bedtime, wake, duration, quality, restfulness, notes in sleep_data:
        d = _day(offset)
        doc = {
            **_base_event(user_id, "sleep", d),
            "bedtime": bedtime,
            "wake_time": wake,
            "duration_hours": duration,
            "time_to_fall_asleep_minutes": 10 if quality >= 7 else 35,
            "sleep_quality": quality,
            "restfulness": restfulness,
            "deep_sleep_quality": "good" if quality >= 7 else "poor",
            "disruptions": [],
            "total_disruptions": 0,
            "environment": {
                "room_temperature": "comfortable",
                "darkness": "very_dark",
                "noise_level": "quiet",
                "bed_comfort": "comfortable",
                "screen_before_bed": quality < 6,
                "screen_minutes_before_bed": 30 if quality < 6 else 0,
            },
            "nap": False,
            "notes": notes,
        }
        # Add disruption for poor sleep nights
        if quality <= 5:
            doc["disruptions"] = [
                {"type": "woke_up", "time": "3:00am", "duration_minutes": 20,
                 "notes": "Woke up feeling bloated" if offset == 5 else "Mind racing"}
            ]
            doc["total_disruptions"] = 1
        docs.append(doc)

    return _insert(db, "SleepEvent", docs)


# ===================================================================
# EnergyEvent — 8 days (low energy on Day 5 and Day 8 mornings)
# ===================================================================


def _seed_energy_events(db: Database, user_id: str) -> int:
    docs = []
    energy_data = [
        # (offset, time_of_day, level, trend, factors, notes)
        (8, "morning", 7, "stable", [], None),
        (7, "morning", 7, "stable", [], None),
        (6, "morning", 6, "stable", [], "Slightly lower after leg day yesterday."),
        (5, "morning", 7, "stable", [], None),
        (4, "morning", 4, "declined", ["poor_sleep"], "Tired after bad sleep and alcohol last night."),
        (3, "morning", 7, "rising", [], "Good energy, recovered well."),
        (2, "morning", 7, "stable", [], None),
        (1, "morning", 5, "declined", ["poor_sleep"], "Groggy from poor sleep, ate dinner too late."),
    ]

    for offset, tod, level, trend, factors, notes in energy_data:
        d = _day(offset, hour=11)
        docs.append({
            **_base_event(user_id, "energy", d),
            "time_of_day": tod,
            "energy_level": level,
            "trend": trend,
            "contributing_factors": factors,
            "notes": notes,
        })

    return _insert(db, "EnergyEvent", docs)


# ===================================================================
# TrainingEvent — 7 sessions (rest on Day 5 / Saturday)
# ===================================================================


def _seed_training_events(db: Database, user_id: str) -> int:
    docs = []

    def _strength_event(offset, name, muscle_groups, exercises, duration, rpe,
                        performance, energy, strength, volume, sets, reps, notes=None):
        d = _day(offset, hour=17)
        return {
            **_base_event(user_id, "training", d, logged_via="workout_mode"),
            "training_type": "strength",
            "training_name": name,
            "duration_minutes": duration,
            "rpe": rpe,
            "performance_quality": performance,
            "feel": {"energy": energy, "focus": 7, "strength": strength, "notes": None},
            "strength_data": {
                "exercises": exercises,
                "total_volume_kg": volume,
                "total_sets": sets,
                "total_reps": reps,
            },
            "notes": notes,
        }

    # Day 1 — Push A
    docs.append(_strength_event(8, "Push A", ["chest", "shoulders", "triceps"], [
        {"exercise_name": "Bench Press", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 30, "set_type": "warmup"},
                  {"set_number": 2, "reps": 8, "weight_kg": 45, "set_type": "working"},
                  {"set_number": 3, "reps": 8, "weight_kg": 45, "set_type": "working"},
                  {"set_number": 4, "reps": 6, "weight_kg": 47.5, "set_type": "working"}]},
        {"exercise_name": "OHP", "equipment": "dumbbell",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 10, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 10, "set_type": "working"},
                  {"set_number": 3, "reps": 8, "weight_kg": 12, "set_type": "working"}]},
        {"exercise_name": "Tricep Pushdown", "equipment": "cable",
         "sets": [{"set_number": 1, "reps": 12, "weight_kg": 15, "set_type": "working"},
                  {"set_number": 2, "reps": 12, "weight_kg": 15, "set_type": "working"},
                  {"set_number": 3, "reps": 10, "weight_kg": 17.5, "set_type": "working"}]},
    ], duration=65, rpe=7, performance="good", energy=7, strength="strong",
       volume=7200, sets=10, reps=94))

    # Day 2 — Pull A
    docs.append(_strength_event(7, "Pull A", ["back", "biceps", "rear_delts"], [
        {"exercise_name": "Barbell Row", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 8, "weight_kg": 40, "set_type": "working"},
                  {"set_number": 2, "reps": 8, "weight_kg": 40, "set_type": "working"},
                  {"set_number": 3, "reps": 7, "weight_kg": 42.5, "set_type": "working"}]},
        {"exercise_name": "Lat Pulldown", "equipment": "cable",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 35, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 35, "set_type": "working"},
                  {"set_number": 3, "reps": 8, "weight_kg": 37.5, "set_type": "working"}]},
        {"exercise_name": "Barbell Curl", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 12, "weight_kg": 15, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 15, "set_type": "working"}]},
    ], duration=60, rpe=8, performance="good", energy=7, strength="strong",
       volume=6800, sets=8, reps=73))

    # Day 3 — Legs A
    docs.append(_strength_event(6, "Legs A", ["quads", "hamstrings", "glutes", "calves"], [
        {"exercise_name": "Barbell Squat", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 8, "weight_kg": 40, "set_type": "warmup"},
                  {"set_number": 2, "reps": 5, "weight_kg": 65, "set_type": "working"},
                  {"set_number": 3, "reps": 5, "weight_kg": 67.5, "set_type": "working"},
                  {"set_number": 4, "reps": 5, "weight_kg": 70, "set_type": "working"}]},
        {"exercise_name": "Romanian Deadlift", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 8, "weight_kg": 50, "set_type": "working"},
                  {"set_number": 2, "reps": 8, "weight_kg": 50, "set_type": "working"},
                  {"set_number": 3, "reps": 8, "weight_kg": 52.5, "set_type": "working"}]},
        {"exercise_name": "Walking Lunges", "equipment": "dumbbell",
         "sets": [{"set_number": 1, "reps": 12, "weight_kg": 10, "set_type": "working"},
                  {"set_number": 2, "reps": 12, "weight_kg": 10, "set_type": "working"}]},
    ], duration=70, rpe=8, performance="good", energy=7, strength="strong",
       volume=8500, sets=9, reps=71))

    # Day 4 — Upper B (before going out)
    docs.append(_strength_event(5, "Upper B", ["chest", "back", "shoulders"], [
        {"exercise_name": "Incline Dumbbell Press", "equipment": "dumbbell",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 16, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 16, "set_type": "working"},
                  {"set_number": 3, "reps": 8, "weight_kg": 18, "set_type": "working"}]},
        {"exercise_name": "Cable Row", "equipment": "cable",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 30, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 30, "set_type": "working"}]},
        {"exercise_name": "Lateral Raises", "equipment": "dumbbell",
         "sets": [{"set_number": 1, "reps": 15, "weight_kg": 6, "set_type": "working"},
                  {"set_number": 2, "reps": 15, "weight_kg": 6, "set_type": "working"},
                  {"set_number": 3, "reps": 12, "weight_kg": 7, "set_type": "working"}]},
    ], duration=55, rpe=7, performance="good", energy=7, strength="normal",
       volume=5200, sets=8, reps=90))

    # Day 5 — REST DAY (no training event)

    # Day 6 — Pull B
    docs.append(_strength_event(3, "Pull B", ["back", "biceps"], [
        {"exercise_name": "Deadlift", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 5, "weight_kg": 60, "set_type": "warmup"},
                  {"set_number": 2, "reps": 5, "weight_kg": 80, "set_type": "working"},
                  {"set_number": 3, "reps": 5, "weight_kg": 82.5, "set_type": "working"},
                  {"set_number": 4, "reps": 3, "weight_kg": 85, "set_type": "working"}]},
        {"exercise_name": "Pull-ups", "equipment": "bodyweight",
         "sets": [{"set_number": 1, "reps": 8, "weight_kg": 0, "set_type": "working"},
                  {"set_number": 2, "reps": 7, "weight_kg": 0, "set_type": "working"},
                  {"set_number": 3, "reps": 6, "weight_kg": 0, "set_type": "working"}]},
        {"exercise_name": "Hammer Curl", "equipment": "dumbbell",
         "sets": [{"set_number": 1, "reps": 12, "weight_kg": 8, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 8, "set_type": "working"}]},
    ], duration=60, rpe=7, performance="good", energy=8, strength="strong",
       volume=7100, sets=9, reps=61))

    # Day 7 — Legs B (trained despite work stress)
    docs.append(_strength_event(2, "Legs B", ["quads", "hamstrings", "glutes"], [
        {"exercise_name": "Barbell Squat", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 8, "weight_kg": 40, "set_type": "warmup"},
                  {"set_number": 2, "reps": 5, "weight_kg": 67.5, "set_type": "working"},
                  {"set_number": 3, "reps": 5, "weight_kg": 70, "set_type": "working"},
                  {"set_number": 4, "reps": 4, "weight_kg": 72.5, "set_type": "working", "rpe": 9}]},
        {"exercise_name": "Leg Press", "equipment": "machine",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 120, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 120, "set_type": "working"}]},
        {"exercise_name": "Calf Raises", "equipment": "machine",
         "sets": [{"set_number": 1, "reps": 15, "weight_kg": 40, "set_type": "working"},
                  {"set_number": 2, "reps": 15, "weight_kg": 40, "set_type": "working"}]},
    ], duration=65, rpe=8, performance="good", energy=7, strength="strong",
       volume=8800, sets=8, reps=72))

    # Day 8 — Push B (tired from poor sleep)
    docs.append(_strength_event(1, "Push B", ["chest", "shoulders", "triceps"], [
        {"exercise_name": "Bench Press", "equipment": "barbell",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 30, "set_type": "warmup"},
                  {"set_number": 2, "reps": 8, "weight_kg": 42.5, "set_type": "working"},
                  {"set_number": 3, "reps": 7, "weight_kg": 42.5, "set_type": "working"},
                  {"set_number": 4, "reps": 5, "weight_kg": 45, "set_type": "working"}]},
        {"exercise_name": "Dumbbell Shoulder Press", "equipment": "dumbbell",
         "sets": [{"set_number": 1, "reps": 10, "weight_kg": 10, "set_type": "working"},
                  {"set_number": 2, "reps": 8, "weight_kg": 10, "set_type": "working"}]},
        {"exercise_name": "Overhead Tricep Extension", "equipment": "cable",
         "sets": [{"set_number": 1, "reps": 12, "weight_kg": 12.5, "set_type": "working"},
                  {"set_number": 2, "reps": 10, "weight_kg": 12.5, "set_type": "working"}]},
    ], duration=60, rpe=6, performance="okay", energy=5, strength="weak",
       volume=5900, sets=8, reps=70,
       notes="Felt weak today. Didn't sleep well last night after eating late."))

    return _insert(db, "TrainingEvent", docs)


# ===================================================================
# AlcoholEvent — Day 4 only (Friday social dinner)
# ===================================================================


def _seed_alcohol_events(db: Database, user_id: str) -> int:
    d = _day(5, hour=21)
    docs = [{
        **_base_event(user_id, "alcohol", d),
        "drinks": [
            {"drink_type": "wine", "drink_name": "Red wine", "quantity": 2,
             "size": "glass", "abv_percent": 13.5},
        ],
        "total_standard_drinks": 2.0,
        "duration_hours": 2.5,
        "context": "social",
        "location": "restaurant",
        "intoxication_level": "light_buzz",
        "next_day_effects": {
            "hangover": False,
            "hangover_severity": None,
            "sleep_impact": "worse",
            "training_impact": "skipped_training",
            "notes": "Didn't feel like training the next day. Tired.",
        },
        "notes": "Friday dinner with college friends.",
    }]
    return _insert(db, "AlcoholEvent", docs)


# ===================================================================
# SupplementEvent — 8 days
# ===================================================================


def _seed_supplement_events(db: Database, user_id: str) -> int:
    docs = []
    for offset in range(8, 0, -1):
        d = _day(offset, hour=8, minute=30)
        is_training_day = offset != 4  # Day 5 (offset=4) is rest day
        supps = [
            {"supplement_name": "Creatine Monohydrate", "dosage": "5g", "timing": "morning", "taken": True},
            {"supplement_name": "Vitamin D3", "dosage": "2000 IU", "timing": "morning", "taken": True},
        ]
        if is_training_day:
            supps.append(
                {"supplement_name": "Whey Protein", "dosage": "1 scoop (30g)", "timing": "post_workout", "taken": True}
            )
        docs.append({
            **_base_event(user_id, "supplements", d),
            "supplements_taken": supps,
            "notes": None,
        })
    return _insert(db, "SupplementEvent", docs)


# ===================================================================
# CaffeineEvent — 8 days (one coffee every morning)
# ===================================================================


def _seed_caffeine_events(db: Database, user_id: str) -> int:
    docs = []
    for offset in range(8, 0, -1):
        d = _day(offset, hour=8)
        docs.append({
            **_base_event(user_id, "caffeine", d),
            "source": "coffee",
            "drink_name": "Black coffee",
            "caffeine_mg": 95,
            "size": "medium",
            "time_consumed": "8:00am",
            "energy_boost": 6,
            "jitters": False,
            "crash_later": False,
            "notes": None,
        })
    return _insert(db, "CaffeineEvent", docs)


# ===================================================================
# MentalStateEvent — 8 days
# ===================================================================


def _seed_mental_state_events(db: Database, user_id: str) -> int:
    docs = []
    mental_data = [
        # (offset, mood, mood_desc, stress, motivation, factors, notes)
        (8, 7, "motivated", 3, 8, [], None),
        (7, 7, "calm", 3, 7, [], None),
        (6, 6, "neutral", 4, 7, [], "Tired after leg day but mood is fine."),
        (5, 8, "happy", 2, 7, ["social"], "Good mood — looking forward to dinner with friends."),
        (4, 5, "neutral", 4, 4, ["sleep"], "Tired and sluggish from poor sleep."),
        (3, 7, "content", 3, 7, [], "Back on track. Good workout today."),
        (2, 5, "stressed", 7, 6, ["work_stress"], "Project deadline at work. Feeling pressure."),
        (1, 6, "neutral", 4, 6, ["sleep"], "Tired but managing. Sleep was bad again."),
    ]

    for offset, mood, mood_desc, stress, motivation, factors, notes in mental_data:
        d = _day(offset, hour=11)
        docs.append({
            **_base_event(user_id, "mental_state", d),
            "mood": mood,
            "mood_description": mood_desc,
            "stress_level": stress,
            "anxiety_level": max(1, stress - 1),
            "focus_level": 7 if stress <= 4 else 5,
            "motivation_level": motivation,
            "confidence_level": 7,
            "contributing_factors": factors,
            "coping_actions": ["exercise"] if stress >= 5 else [],
            "notes": notes,
        })

    return _insert(db, "MentalStateEvent", docs)


# ===================================================================
# HungerSatietyEvent — a few entries
# ===================================================================


def _seed_hunger_satiety_events(db: Database, user_id: str) -> int:
    docs = [
        {**_base_event(user_id, "hunger_satiety", _day(5, hour=16)),
         "time_of_day": "afternoon", "hunger_level": 8, "satiety_level": None,
         "context": "between_meals", "craving": "something sweet",
         "hours_since_last_meal": 3.5, "notes": "Very hungry before going out for dinner."},
        {**_base_event(user_id, "hunger_satiety", _day(4, hour=10)),
         "time_of_day": "morning", "hunger_level": 3, "satiety_level": None,
         "context": "before_meal", "craving": None,
         "hours_since_last_meal": None, "notes": "Not hungry at all — still full from last night."},
        {**_base_event(user_id, "hunger_satiety", _day(2, hour=20)),
         "time_of_day": "evening", "hunger_level": 9, "satiety_level": None,
         "context": "between_meals", "craving": "carbs",
         "hours_since_last_meal": 7.5, "notes": "Starving — skipped snack because of work."},
    ]
    return _insert(db, "HungerSatietyEvent", docs)


# ===================================================================
# ContextualEvent — work stress on Day 7
# ===================================================================


def _seed_contextual_events(db: Database, user_id: str) -> int:
    docs = [{
        **_base_event(user_id, "contextual", _day(2, hour=11)),
        "context_type": "work_stress",
        "description": "Project deadline tomorrow. Working late tonight.",
        "severity_impact": 7,
        "work_data": {
            "stress_level": 7,
            "hours_worked": 10,
            "type": "deadline",
        },
        "impacts": ["meal_timing", "sleep_schedule", "stress_level"],
        "notes": "This caused me to eat dinner very late at 9:30 PM.",
    }]
    return _insert(db, "ContextualEvent", docs)


# ===================================================================
# MenstrualCycleEvent — a couple of daily logs (follicular phase)
# ===================================================================


def _seed_menstrual_cycle_events(db: Database, user_id: str) -> int:
    docs = [
        {**_base_event(user_id, "menstrual_cycle", _day(8)),
         "event_type": "daily_log", "flow_intensity": None,
         "symptoms": [], "energy_level": 7, "mood": "good",
         "training_impact": "no_impact",
         "notes": "Cycle day 12. Feeling good, follicular phase."},
        {**_base_event(user_id, "menstrual_cycle", _day(4)),
         "event_type": "daily_log", "flow_intensity": None,
         "symptoms": [], "energy_level": 7, "mood": "good",
         "training_impact": "no_impact",
         "notes": "Cycle day 16. Around ovulation. Energy is high."},
    ]
    return _insert(db, "MenstrualCycleEvent", docs)
