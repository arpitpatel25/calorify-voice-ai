"""
Seed realistic dummy data for Question Engine pipeline testing — Vikram persona.

Persona: "Vikram" — 32M, Bangalore, triathlete preparing for half-Ironman (~10 weeks out).
Remote engineer. Trains 2x/day (AM endurance + PM strength). 1 rest day/week (Monday).
Recovery-focused: sauna 3-4x/week, cold plunge 1-2x/week. Complex supplement stack.
No alcohol, no injuries, no illness.

Key arc: Under-fueling episode Days 12-9 caused energy crash and poor recovery.
Recognized it Day 9, corrected from Day 8 onward. Now back to full training.

Timeline: 14 days of data (Day 14 = 14d ago, Day 0 = today).
Today (Day 0, Saturday) has partial data — AM cycling ride completed but not logged.

See persona_vikram.md for full details.

Usage:
    from calorify.voice.question_engine.tests.seed_vikram import seed_all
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
    """Return a UTC datetime for N days ago at the given hour (IST-ish).

    offset=0 means today, offset=1 means yesterday, offset=14 means 14 days ago.
    Hours are in IST conceptually (UTC+5:30), so we subtract 5.5h for storage.
    """
    base = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    ist_offset = timedelta(hours=5, minutes=30)
    target_day = base - timedelta(days=offset)
    return target_day + timedelta(hours=hour, minutes=minute) - ist_offset


def _base_event(
    user_id: str,
    module: str,
    event_date: datetime,
    *,
    logged_via: str = "voice_conversation",
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Common base fields for every event document."""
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
# Conversation IDs
# ===================================================================


def _conv_id(day: int, period: str = "am") -> str:
    """Generate a conversation ID: conv_v_day{N}_{am|pm}."""
    return f"conv_v_day{day}_{period}"


# ===================================================================
# Main entry point
# ===================================================================


def seed_all(db: Database, user_id: str) -> dict[str, int]:
    """Seed all test data for Vikram persona. Returns counts per collection."""
    counts: dict[str, int] = {}

    mem_ids = {
        "nutrition": ObjectId(),
        "sleep": ObjectId(),
        "training": ObjectId(),
        "energy": ObjectId(),
        "caffeine": ObjectId(),
        "alcohol": ObjectId(),
        "supplements": ObjectId(),
        "mental_state": ObjectId(),
        "recovery": ObjectId(),
        "illness": ObjectId(),
        "injury": ObjectId(),
        "contextual": ObjectId(),
        "body_composition": ObjectId(),
        "hunger_satiety": ObjectId(),
        "competition": ObjectId(),
    }

    counts["VoiceAIMemory"] = _seed_voice_ai_memory(db, user_id, mem_ids)
    counts.update(_seed_module_memories(db, user_id, mem_ids))

    counts["CalorieEvent"] = _seed_nutrition_events(db, user_id)
    counts["SleepEvent"] = _seed_sleep_events(db, user_id)
    counts["TrainingEvent"] = _seed_training_events(db, user_id)
    counts["CaffeineEvent"] = _seed_caffeine_events(db, user_id)
    counts["SupplementEvent"] = _seed_supplement_events(db, user_id)
    counts["AlcoholEvent"] = 0  # Doesn't drink
    counts["EnergyEvent"] = _seed_energy_events(db, user_id)
    counts["MentalStateEvent"] = _seed_mental_state_events(db, user_id)
    counts["RecoveryCheckin"] = _seed_recovery_checkin_events(db, user_id)
    counts["RecoveryAction"] = _seed_recovery_action_events(db, user_id)
    counts["InjuryEvent"] = 0  # No injuries
    counts["ContextualEvent"] = _seed_contextual_events(db, user_id)
    counts["BodyCompositionEvent"] = _seed_body_composition_events(db, user_id)
    counts["HungerSatietyEvent"] = _seed_hunger_satiety_events(db, user_id)
    counts["CompetitionEvent"] = 0  # No past competition events, race is upcoming
    counts["IllnessEvent"] = 0
    counts["MenstrualCycleEvent"] = 0

    counts["Pattern"] = _seed_patterns(db, user_id)
    counts["UserActivePatterns"] = _seed_active_patterns(db, user_id)
    counts["Conversation"] = _seed_conversations(db, user_id)

    total = sum(counts.values())
    logger.info("Seeded %d total documents: %s", total, counts)
    return counts


# ===================================================================
# VoiceAIMemory
# ===================================================================


def _seed_voice_ai_memory(
    db: Database, user_id: str, mem_ids: dict[str, ObjectId]
) -> int:
    doc = {
        "user_id": user_id,
        "user_profile": {
            "gender": "male",
            "age": 32,
            "location": "Bangalore, India",
            "timezone": "Asia/Kolkata",
            "occupation": "Software Engineer (Remote)",
        },
        "preferences": {
            "dietary": {
                "type": "omnivore",
                "restrictions": [],
                "food_preferences": ["high carb", "high protein", "Indian food", "endurance nutrition"],
                "eating_style": "structured",
            },
            "training": {
                "training_modality": ["swimming", "cycling", "running", "strength"],
                "environment": "mixed",
                "training_partner": "solo",
            },
            "lifestyle": {
                "workout_timing_preference": "morning",
                "sleep_routine_preference": ["consistent"],
                "typical_schedule": "flexible",
            },
            "alcohol": {
                "drinks_alcohol": False,
                "preferred_drinks": [],
                "typical_frequency": "never",
                "typical_amount": None,
            },
            "contextual": {
                "work_type": "remote",
                "stress_management_methods": ["exercise", "sauna", "meditation"],
            },
            "communication": {
                "preferred_name": "Vikram",
                "tone_preference": "motivational",
                "detail_level": "detailed",
                "asks_follow_up_questions": True,
            },
        },
        "goals": {
            "primary_goal": "improve_performance",
            "specific_goals": [
                {
                    "goal_id": "goal_half_ironman",
                    "module": "competition",
                    "goal_description": "Complete half-Ironman in under 5:30",
                    "target_value": 330.0,  # minutes
                    "target_date": _day(-70),  # ~10 weeks from now
                    "status": "active",
                    "created_at": _day(60),
                },
                {
                    "goal_id": "goal_ftp",
                    "module": "training",
                    "goal_description": "Increase cycling FTP to 280W",
                    "target_value": 280.0,
                    "target_date": None,
                    "status": "active",
                    "created_at": _day(60),
                },
                {
                    "goal_id": "goal_weight",
                    "module": "body_composition",
                    "goal_description": "Maintain race weight at 74 kg",
                    "target_value": 74.0,
                    "target_date": None,
                    "status": "active",
                    "created_at": _day(60),
                },
            ],
            "current_focus": ["half-Ironman training block", "fueling properly for volume"],
        },
        "recent_mentions": [
            {
                "mention_id": "mention_under_fueling",
                "mention": "I think I'm not eating enough. My legs feel dead and I have no energy for the PM sessions.",
                "category": "experiment",
                "related_module": "nutrition",
                "actionable": True,
                "extracted_info": {"insight": "under-fueling during high volume", "action": "increase calorie intake"},
                "first_mentioned": _day(12),  # Day 12 "sluggish" comment
                "last_mentioned": _day(9),    # Day 9 explicit realization
                "mention_count": 2,
                "expires_at": _day(9) + timedelta(days=30),
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
            {
                "mention_id": "mention_sports_massage",
                "mention": "Thinking about getting a sports massage this week",
                "category": "schedule_change",
                "related_module": "recovery",
                "actionable": True,
                "extracted_info": {"plan": "sports massage", "when": "this week"},
                "first_mentioned": _day(5),
                "last_mentioned": _day(5),
                "mention_count": 1,
                "expires_at": _day(5) + timedelta(days=30),
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
            {
                "mention_id": "mention_race_volume",
                "mention": "Race is 10 weeks out, need to start increasing run volume soon",
                "category": "schedule_change",
                "related_module": "training",
                "actionable": True,
                "extracted_info": {"plan": "increase run volume", "context": "race prep"},
                "first_mentioned": _day(2),
                "last_mentioned": _day(2),
                "mention_count": 1,
                "expires_at": _day(2) + timedelta(days=30),
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
            {
                "mention_id": "mention_adjust_volume",
                "mention": "I think I need to adjust my training volume for next week",
                "category": "schedule_change",
                "related_module": "training",
                "actionable": True,
                "extracted_info": {"plan": "reduce volume", "reason": "accumulated fatigue"},
                "first_mentioned": _day(7),
                "last_mentioned": _day(7),
                "mention_count": 1,
                "expires_at": _day(7) + timedelta(days=30),
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
        ],
        "module_memory": {
            "nutrition_memory_id": str(mem_ids["nutrition"]),
            "sleep_memory_id": str(mem_ids["sleep"]),
            "training_memory_id": str(mem_ids["training"]),
            "energy_memory_id": str(mem_ids["energy"]),
            "caffeine_memory_id": str(mem_ids["caffeine"]),
            "alcohol_memory_id": str(mem_ids["alcohol"]),
            "supplements_memory_id": str(mem_ids["supplements"]),
            "mental_state_memory_id": str(mem_ids["mental_state"]),
            "recovery_memory_id": str(mem_ids["recovery"]),
            "illness_memory_id": str(mem_ids["illness"]),
            "injury_memory_id": str(mem_ids["injury"]),
            "contextual_memory_id": str(mem_ids["contextual"]),
            "body_composition_memory_id": str(mem_ids["body_composition"]),
            "hunger_satiety_memory_id": str(mem_ids["hunger_satiety"]),
            "competition_memory_id": str(mem_ids["competition"]),
        },
        "onboarding": {
            "completed": True,
            "completed_at": _day(60),
            "initial_data_collected": {
                "gender": True,
                "goals": True,
                "dietary_preferences": True,
                "training_background": True,
                "sleep_habits": True,
                "menstrual_cycle_info": False,
            },
        },
        "metadata": {
            "created_at": _day(60),
            "last_updated": _day(1, 18, 30),
            "last_conversation": _day(1, 18, 30),
            "last_pattern_detection_run": _day(1, 2, 0),
            "last_memory_update_run": _day(1, 18, 30),
            "memory_version": 28,
            "total_conversations": 56,
            "total_events_logged": 320,
        },
        "created_at": _day(60),
        "updated_at": _day(1, 18, 30),
    }
    return _insert(db, "VoiceAIMemory", [doc])


# ===================================================================
# Module Memories
# ===================================================================


def _seed_module_memories(
    db: Database, user_id: str, mem_ids: dict[str, ObjectId]
) -> dict[str, int]:
    counts = {}

    # -- Nutrition Memory --
    counts["NutritionMemory"] = _insert(db, "NutritionMemory", [{
        "_id": mem_ids["nutrition"],
        "user_id": user_id,
        "module": "nutrition",
        "baselines": {
            "meal_timing": {
                "breakfast_usual": "5:45 AM",
                "lunch_usual": "12:30 PM",
                "dinner_usual": "7:00 PM",
                "late_dinner_threshold": "9:00 PM",
            },
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "usual_breakfast": {
                "items": [
                    {"food_name": "Oats with banana and honey", "last_seen": _day(1, 5, 45), "frequency_14d": 8, "status": "active"},
                    {"food_name": "Eggs and toast with avocado", "last_seen": _day(2, 5, 45), "frequency_14d": 5, "status": "active"},
                ],
            },
            "usual_lunch": {
                "items": [
                    {"food_name": "Rice with chicken and vegetables", "last_seen": _day(1, 12, 30), "frequency_14d": 7, "status": "active"},
                    {"food_name": "Pasta with meat sauce", "last_seen": _day(3, 12, 30), "frequency_14d": 4, "status": "active"},
                ],
            },
            "usual_dinner": {
                "items": [
                    {"food_name": "Grilled chicken with sweet potato and salad", "last_seen": _day(1, 19, 0), "frequency_14d": 6, "status": "active"},
                    {"food_name": "Fish curry with rice", "last_seen": _day(2, 19, 0), "frequency_14d": 4, "status": "active"},
                ],
            },
            "usual_pre_workout": {
                "items": [
                    {"food_name": "Banana with peanut butter", "last_seen": _day(1, 5, 30), "frequency_14d": 10, "status": "active"},
                ],
            },
            "usual_post_workout": {
                "items": [
                    {"food_name": "Whey protein shake with banana", "last_seen": _day(1, 18, 30), "frequency_14d": 12, "status": "active"},
                    {"food_name": "Rice bowl with chicken and vegetables", "last_seen": _day(1, 10, 0), "frequency_14d": 10, "status": "active"},
                ],
            },
        },
        "memory_notes": "Vikram is a triathlete with high calorie needs (~3200-3500 cal/day). "
                        "Eats 6-7 times a day: breakfast, pre-AM snack, post-AM meal, lunch, "
                        "pre-PM snack, post-PM shake, dinner. Had an under-fueling episode "
                        "Days 12-9 that caused energy crash. Now eating more aggressively. "
                        "Tends to skip meals when rushed between sessions.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Sleep Memory --
    counts["SleepMemory"] = _insert(db, "SleepMemory", [{
        "_id": mem_ids["sleep"],
        "user_id": user_id,
        "module": "sleep",
        "baselines": {
            "bedtime_usual": "9:45 PM",
            "duration_usual": 8.0,
            "typical_nap_time": None,
            "typical_nap_duration": None,
            "naps_frequently": False,
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "usual_bedtime_routine": {
                "activities": ["stretching", "reading"],
                "typical_start_time": "9:15 PM",
                "last_done": _day(1, 21, 15),
                "frequency_14d": 13,
                "status": "established",
            },
        },
        "memory_notes": "Vikram sleeps early (9:30-10 PM) and wakes at 5:30 AM for training. "
                        "Targets 8-8.5h. Quality usually 7-8/10. Sleep suffers after very hard "
                        "interval sessions (RPE 8+) and when under-fueled. Consistent routine.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Training Memory --
    # Full weekly template: 2 sessions/day, rest day Monday
    counts["TrainingMemory"] = _insert(db, "TrainingMemory", [{
        "_id": mem_ids["training"],
        "user_id": user_id,
        "module": "training",
        "baselines": {
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "usual_split": "Triathlon: AM endurance + PM strength, 6+1 schedule",
            "monday": [
                {"name": "Light Gym — Mobility + Core", "training_type": "mobility",
                 "muscle_groups": ["core", "full body"],
                 "typical_time_of_day": "5:00 PM", "typical_duration_minutes": 45,
                 "typical_rpe": 3, "last_done": _day(5, 17, 0),
                 "frequency_14d": 2, "status": "established"},
            ],
            "tuesday": [
                {"name": "Swimming", "training_type": "sport_specific",
                 "muscle_groups": ["full body"],
                 "typical_time_of_day": "6:00 AM", "typical_duration_minutes": 60,
                 "typical_rpe": 7, "last_done": _day(4, 6, 0),
                 "frequency_14d": 2, "status": "established"},
                {"name": "Strength — Upper Body", "training_type": "strength",
                 "muscle_groups": ["chest", "shoulders", "back", "arms"],
                 "typical_time_of_day": "5:30 PM", "typical_duration_minutes": 60,
                 "typical_rpe": 7, "last_done": _day(4, 17, 30),
                 "frequency_14d": 2, "status": "established"},
            ],
            "wednesday": [
                {"name": "Cycling — Intervals or Steady", "training_type": "cardio",
                 "muscle_groups": ["quads", "hamstrings", "glutes"],
                 "typical_time_of_day": "6:00 AM", "typical_duration_minutes": 130,
                 "typical_rpe": 8, "last_done": _day(3, 6, 0),
                 "frequency_14d": 2, "status": "established"},
                {"name": "Strength — Legs", "training_type": "strength",
                 "muscle_groups": ["quads", "hamstrings", "glutes", "calves"],
                 "typical_time_of_day": "5:30 PM", "typical_duration_minutes": 50,
                 "typical_rpe": 7, "last_done": _day(3, 17, 30),
                 "frequency_14d": 2, "status": "established"},
            ],
            "thursday": [
                {"name": "Running", "training_type": "cardio",
                 "muscle_groups": ["quads", "hamstrings", "calves"],
                 "typical_time_of_day": "6:00 AM", "typical_duration_minutes": 55,
                 "typical_rpe": 7, "last_done": _day(2, 6, 0),
                 "frequency_14d": 2, "status": "established"},
                {"name": "Strength — Upper Body", "training_type": "strength",
                 "muscle_groups": ["chest", "shoulders", "back", "arms"],
                 "typical_time_of_day": "5:30 PM", "typical_duration_minutes": 50,
                 "typical_rpe": 7, "last_done": _day(2, 17, 30),
                 "frequency_14d": 2, "status": "established"},
            ],
            "friday": [
                {"name": "Swimming", "training_type": "sport_specific",
                 "muscle_groups": ["full body"],
                 "typical_time_of_day": "6:00 AM", "typical_duration_minutes": 55,
                 "typical_rpe": 7, "last_done": _day(1, 6, 0),
                 "frequency_14d": 2, "status": "established"},
                {"name": "Strength — Full Body", "training_type": "strength",
                 "muscle_groups": ["full body"],
                 "typical_time_of_day": "5:30 PM", "typical_duration_minutes": 55,
                 "typical_rpe": 7, "last_done": _day(1, 17, 30),
                 "frequency_14d": 2, "status": "established"},
            ],
            "saturday": [
                {"name": "Cycling — Long Ride", "training_type": "cardio",
                 "muscle_groups": ["quads", "hamstrings", "glutes"],
                 "typical_time_of_day": "6:30 AM", "typical_duration_minutes": 180,
                 "typical_rpe": 8, "last_done": _day(7, 6, 30),
                 "frequency_14d": 2, "status": "established"},
                {"name": "Strength — Legs", "training_type": "strength",
                 "muscle_groups": ["quads", "hamstrings", "glutes", "calves"],
                 "typical_time_of_day": "5:00 PM", "typical_duration_minutes": 45,
                 "typical_rpe": 5, "last_done": _day(14, 17, 0),
                 "frequency_14d": 1, "status": "fading"},
            ],
            "sunday": [
                {"name": "Running — Long Run", "training_type": "cardio",
                 "muscle_groups": ["quads", "hamstrings", "calves"],
                 "typical_time_of_day": "6:00 AM", "typical_duration_minutes": 80,
                 "typical_rpe": 7, "last_done": _day(6, 6, 0),
                 "frequency_14d": 2, "status": "established"},
                {"name": "Core + Mobility", "training_type": "mobility",
                 "muscle_groups": ["core", "full body"],
                 "typical_time_of_day": "4:00 PM", "typical_duration_minutes": 30,
                 "typical_rpe": 3, "last_done": _day(6, 16, 0),
                 "frequency_14d": 2, "status": "established"},
            ],
        },
        "memory_notes": "Vikram is a triathlete training for a half-Ironman. Follows a "
                        "structured 6+1 schedule: AM endurance + PM strength daily, Monday "
                        "rest (light gym only). Had a tough week (Days 12-9) with under-fueling "
                        "that forced modified sessions. Skipped PM on Day 7 — very rare. "
                        "Back to full volume from Day 4. Typical RPE 6-8.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Caffeine Memory --
    counts["CaffeineMemory"] = _insert(db, "CaffeineMemory", [{
        "_id": mem_ids["caffeine"],
        "user_id": user_id,
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "5:45 AM",
            "late_caffeine_threshold": "3:00 PM",
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "morning_caffeine": [
                {"source": "espresso", "usual_time": "5:45 AM",
                 "last_consumed": _day(1, 5, 45), "frequency_14d": 14, "status": "active"},
            ],
            "afternoon_caffeine": [
                {"source": "espresso", "usual_time": "1:00 PM",
                 "last_consumed": _day(1, 13, 0), "frequency_14d": 10, "status": "active"},
            ],
            "evening_caffeine": [],
        },
        "memory_notes": "Vikram has a strict caffeine routine: espresso at 5:45 AM, "
                        "caffeine gel before AM training, afternoon espresso around 1 PM "
                        "before PM session. Never has caffeine after 3 PM.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Supplements Memory --
    counts["SupplementsMemory"] = _insert(db, "SupplementsMemory", [{
        "_id": mem_ids["supplements"],
        "user_id": user_id,
        "module": "supplements",
        "baselines": {},
        "templates": {
            "usual_supplements": [
                {"supplement_name": "Creatine", "typical_dosage": "5g",
                 "typical_timing": "morning", "last_taken": _day(1, 5, 45),
                 "frequency_14d": 14, "status": "active"},
                {"supplement_name": "Multivitamin", "typical_dosage": "1 tablet",
                 "typical_timing": "morning", "last_taken": _day(1, 5, 45),
                 "frequency_14d": 14, "status": "active"},
                {"supplement_name": "Fish Oil", "typical_dosage": "2 capsules",
                 "typical_timing": "morning", "last_taken": _day(1, 5, 45),
                 "frequency_14d": 14, "status": "active"},
                {"supplement_name": "Electrolytes", "typical_dosage": "1 scoop",
                 "typical_timing": "morning", "last_taken": _day(1, 5, 45),
                 "frequency_14d": 14, "status": "active"},
                {"supplement_name": "Whey Protein", "typical_dosage": "30g",
                 "typical_timing": "post_workout", "last_taken": _day(1, 18, 30),
                 "frequency_14d": 12, "status": "active"},
                {"supplement_name": "Magnesium", "typical_dosage": "400mg",
                 "typical_timing": "evening", "last_taken": _day(1, 21, 0),
                 "frequency_14d": 13, "status": "active"},
            ],
            "morning_stack": ["Creatine", "Multivitamin", "Fish Oil", "Electrolytes"],
            "pre_workout_stack": [],
            "night_stack": ["Magnesium"],
        },
        "memory_notes": "Complex supplement stack. Morning: creatine, multivitamin, fish oil, "
                        "electrolytes. Post-workout: whey protein (after both sessions usually). "
                        "Evening: magnesium. Missed evening magnesium on Day 10 (forgot during "
                        "the under-fueling crash). Otherwise very consistent.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Alcohol Memory --
    counts["AlcoholMemory"] = _insert(db, "AlcoholMemory", [{
        "_id": mem_ids["alcohol"],
        "user_id": user_id,
        "module": "alcohol",
        "baselines": {
            "drinks_alcohol": False,
            "typical_days": [],
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {},
        "memory_notes": "Does not drink alcohol. Strict about this during training blocks.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Energy Memory --
    counts["EnergyMemory"] = _insert(db, "EnergyMemory", [{
        "_id": mem_ids["energy"],
        "user_id": user_id,
        "module": "energy",
        "baselines": {
            "typical_energy_level": 7.5,
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Energy usually 7-8/10 when well-fueled. Crashed to 4/10 during "
                        "under-fueling episode (Days 12-9). Recovered to 7-8 after increasing "
                        "calorie intake. Energy tends to dip after hard interval sessions.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Mental State Memory --
    counts["MentalStateMemory"] = _insert(db, "MentalStateMemory", [{
        "_id": mem_ids["mental_state"],
        "user_id": user_id,
        "module": "mental_state",
        "baselines": {
            "typical_mood": "motivated",
            "typical_stress_level": "low",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Generally very positive and driven. Experienced frustration during "
                        "the under-fueling/overtraining period (Days 10-7) when training quality "
                        "dropped. Mood recovered fully by Day 5. Race excitement is building.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Recovery Memory --
    counts["RecoveryMemory"] = _insert(db, "RecoveryMemory", [{
        "_id": mem_ids["recovery"],
        "user_id": user_id,
        "module": "recovery",
        "baselines": {
            "typical_soreness_duration": 24.0,
            "recovery_by_intensity": {
                "high": {"typical_hours_to_ready": 36, "typical_peak_soreness": 5,
                         "typical_doms_peak_day": 1, "sample_count": 15},
                "moderate": {"typical_hours_to_ready": 18, "typical_peak_soreness": 3,
                             "typical_doms_peak_day": 1, "sample_count": 20},
            },
            "frequent_soreness_areas": ["quads", "shoulders", "calves"],
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "post_workout_recovery": {
                "actions": [
                    {"action_type": "stretching", "typical_duration_minutes": 15,
                     "typical_body_areas": ["full body"], "perceived_benefit_avg": 7},
                    {"action_type": "sauna", "typical_duration_minutes": 20,
                     "typical_body_areas": ["full body"], "perceived_benefit_avg": 8},
                    {"action_type": "cold_plunge", "typical_duration_minutes": 5,
                     "typical_body_areas": ["full body"], "perceived_benefit_avg": 7},
                ],
                "last_done": _day(1, 19, 0),
                "frequency_14d": 10,
                "status": "established",
            },
            "rest_day_routine": {
                "actions": [
                    {"action_type": "foam_rolling", "typical_duration_minutes": 15,
                     "typical_body_areas": ["quads", "calves", "back"], "perceived_benefit_avg": 7},
                    {"action_type": "sauna", "typical_duration_minutes": 25,
                     "typical_body_areas": ["full body"], "perceived_benefit_avg": 8},
                ],
            },
        },
        "memory_notes": "Vikram is diligent about recovery. Sauna 3-4x/week, cold plunge 1-2x/week, "
                        "daily stretching. Foam rolling on rest days. Recovery took a hit during "
                        "the under-fueling period — soreness was elevated and slow to resolve. "
                        "Mentioned interest in sports massage.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Injury Memory --
    counts["InjuryMemory"] = _insert(db, "InjuryMemory", [{
        "_id": mem_ids["injury"],
        "user_id": user_id,
        "module": "injury",
        "baselines": {
            "illness_frequency": "rarely",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "No current injuries. History of mild Achilles tendinitis 6 months ago, "
                        "fully resolved.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Illness Memory --
    counts["IllnessMemory"] = _insert(db, "IllnessMemory", [{
        "_id": mem_ids["illness"],
        "user_id": user_id,
        "module": "illness",
        "baselines": {
            "illness_frequency": "rarely",
            "typical_recovery_timeline": None,
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "No recent illnesses.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Contextual Memory --
    counts["ContextualMemory"] = _insert(db, "ContextualMemory", [{
        "_id": mem_ids["contextual"],
        "user_id": user_id,
        "module": "contextual",
        "baselines": {
            "work_type": "remote",
            "typical_schedule": "flexible",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Remote software engineer with flexible schedule that accommodates "
                        "2x/day training. Work stress is generally low. Race prep is the "
                        "primary stressor currently.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Body Composition Memory --
    counts["BodyCompositionMemory"] = _insert(db, "BodyCompositionMemory", [{
        "_id": mem_ids["body_composition"],
        "user_id": user_id,
        "module": "body_composition",
        "baselines": {
            "current_weight": 74.2,
            "weight_unit": "kg",
            "weight_trend": "stable",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Weight stable at 74-75 kg. Race weight target is 74 kg. "
                        "Last weigh-in 5 days ago: 74.2 kg.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Hunger Satiety Memory --
    counts["HungerSatietyMemory"] = _insert(db, "HungerSatietyMemory", [{
        "_id": mem_ids["hunger_satiety"],
        "user_id": user_id,
        "module": "hunger_satiety",
        "baselines": {
            "typical_satiety_duration": 3.0,
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Generally high appetite due to training volume. "
                        "Appetite was noticeably reduced during under-fueling period "
                        "(paradoxical — training hard but not hungry). Now back to normal.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Competition Memory --
    counts["CompetitionMemory"] = _insert(db, "CompetitionMemory", [{
        "_id": mem_ids["competition"],
        "user_id": user_id,
        "module": "competition",
        "baselines": {
            "sport": "triathlon",
            "competition_frequency": "quarterly",
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "pre_comp_routine": {
                "night_before": ["early dinner", "gear check", "light stretching"],
                "morning_of": ["wake 2h before", "light breakfast", "caffeine"],
                "typical_meal": "Oats with banana, toast with honey",
                "last_used": None,
            },
            "warm_up_routine": {
                "activities": ["light jog", "dynamic stretching", "sport-specific drills"],
                "duration_minutes": 20,
                "last_used": None,
            },
        },
        "memory_notes": "Training for half-Ironman (~10 weeks out). Previous race experience: "
                        "2 Olympic-distance triathlons, several running races. This is his first "
                        "half-Ironman distance. Currently in base-building/volume phase.",
        "created_at": _day(60),
        "updated_at": _day(1, 2, 0),
    }])

    return counts


# ===================================================================
# Nutrition Events (CalorieEvent)
# ===================================================================


def _seed_nutrition_events(db: Database, user_id: str) -> int:
    docs = []

    def _meal(day: int, meal_type: str, hour: int, minute: int,
              description: str, calories: int, protein: float,
              conv: str | None = None,
              logged_via: str = "voice_conversation") -> dict:
        evt = _base_event(user_id, "nutrition", _day(day, hour, minute),
                          logged_via=logged_via,
                          conversation_id=conv or _conv_id(day, "am"))
        evt.update({
            "meal_type": meal_type,
            "meal_time": f"{hour}:{minute:02d}",
            "meal_description": description,
            "total_calories": calories,
            "total_protein_g": protein,
            "notes": None,
        })
        return evt

    # --- Day 1 (yesterday, Friday) — well-fueled day ---
    docs.append(_meal(1, "breakfast", 5, 45, "Oats with banana, honey, and peanut butter", 550, 25, _conv_id(1, "am"), "workout_mode"))
    docs.append(_meal(1, "snack", 7, 30, "Post-swim recovery smoothie: whey, banana, berries", 350, 30, _conv_id(1, "am"), "workout_mode"))
    docs.append(_meal(1, "lunch", 12, 30, "Rice with grilled chicken, vegetables, and dal", 700, 45, _conv_id(1, "am")))
    docs.append(_meal(1, "snack", 16, 30, "Pre-workout: banana with peanut butter, espresso", 300, 10, _conv_id(1, "pm")))
    docs.append(_meal(1, "snack", 18, 30, "Post-workout whey protein shake", 250, 30, _conv_id(1, "pm"), "workout_mode"))
    docs.append(_meal(1, "dinner", 19, 0, "Grilled chicken with sweet potato, salad, and rice", 750, 50, _conv_id(1, "pm")))
    # ~3400 cal total — on target

    # --- Day 2 (2 days ago, Thursday) — well-fueled ---
    docs.append(_meal(2, "breakfast", 5, 45, "Eggs and toast with avocado", 500, 30, _conv_id(2, "am")))
    docs.append(_meal(2, "snack", 7, 30, "Post-run smoothie", 350, 28, _conv_id(2, "am")))
    docs.append(_meal(2, "lunch", 12, 30, "Pasta with chicken and pesto", 680, 42, _conv_id(2, "am")))
    docs.append(_meal(2, "snack", 16, 30, "Banana and almonds", 250, 8, _conv_id(2, "pm")))
    docs.append(_meal(2, "snack", 18, 15, "Whey shake", 250, 30, _conv_id(2, "pm")))
    docs.append(_meal(2, "dinner", 19, 0, "Fish curry with rice and vegetables", 700, 45, _conv_id(2, "pm")))
    # ~3300 cal

    # --- Day 3 (3 days ago, Wednesday) — aggressively fueled (learned from under-fueling) ---
    docs.append(_meal(3, "breakfast", 5, 30, "Big oats bowl with whey, banana, honey", 600, 35, _conv_id(3, "am")))
    docs.append(_meal(3, "snack", 9, 0, "Post-ride: rice bowl with chicken and egg", 650, 40, _conv_id(3, "am"), "workout_mode"))
    docs.append(_meal(3, "lunch", 12, 30, "Rice with dal, chicken, and vegetables", 700, 45, _conv_id(3, "am")))
    docs.append(_meal(3, "snack", 16, 30, "Banana, peanut butter toast", 350, 12, _conv_id(3, "pm")))
    docs.append(_meal(3, "snack", 18, 15, "Whey shake with banana", 300, 32, _conv_id(3, "pm")))
    docs.append(_meal(3, "dinner", 19, 0, "Chicken breast with sweet potato and greens", 700, 48, _conv_id(3, "pm")))
    # ~3500 cal

    # --- Day 10 (10 days ago, Wednesday) — THE BAD DAY (under-fueled) ---
    docs.append(_meal(10, "breakfast", 5, 30, "Oats with banana", 400, 18, _conv_id(10, "am")))
    # Skipped post-ride meal — felt nauseous after intervals
    docs.append(_meal(10, "lunch", 13, 0, "Light dal and rice", 450, 20, _conv_id(10, "am")))
    docs.append(_meal(10, "snack", 16, 30, "Banana", 100, 1, _conv_id(10, "pm")))
    docs.append(_meal(10, "snack", 18, 0, "Whey shake", 250, 30, _conv_id(10, "pm")))
    docs.append(_meal(10, "dinner", 19, 0, "Light soup and bread — no appetite", 400, 15, _conv_id(10, "pm")))
    # ~2600 cal — way under target

    # --- Day 9 (9 days ago, Thursday) — still under-fueled ---
    docs.append(_meal(9, "breakfast", 5, 45, "Toast and eggs (small)", 350, 20, _conv_id(9, "am")))
    docs.append(_meal(9, "snack", 7, 30, "Post-run smoothie (small)", 250, 22, _conv_id(9, "am")))
    docs.append(_meal(9, "lunch", 12, 30, "Rice and chicken — ate more than yesterday", 600, 38, _conv_id(9, "am")))
    docs.append(_meal(9, "snack", 18, 0, "Whey shake", 250, 30, _conv_id(9, "pm")))
    docs.append(_meal(9, "dinner", 19, 0, "Chicken with rice and dal", 650, 42, _conv_id(9, "pm")))
    # ~2700 cal — still under

    # TODAY (Day 0) — NOTHING LOGGED YET (AM ride done, post-ride meal eaten, but not logged)

    return _insert(db, "CalorieEvent", docs)


# ===================================================================
# Sleep Events
# ===================================================================


def _seed_sleep_events(db: Database, user_id: str) -> int:
    docs = []

    def _sleep(day: int, bedtime: str, wake: str, duration: float,
               quality: int, notes: str | None = None) -> dict:
        evt = _base_event(user_id, "sleep", _day(day, 5, 45),
                          conversation_id=_conv_id(day, "am"))
        evt.update({
            "bedtime": bedtime,
            "wake_time": wake,
            "duration_hours": duration,
            "sleep_quality": quality,
            "restfulness": (
                "very_rested" if quality >= 8 else
                "rested" if quality >= 6 else
                "tired" if quality >= 4 else
                "exhausted"
            ),
            "total_disruptions": 0 if quality >= 7 else 1,
            "nap": False,
            "notes": notes,
        })
        return evt

    docs.append(_sleep(1, "9:45 PM", "5:30 AM", 8.0, 8))  # Yesterday — good
    docs.append(_sleep(2, "9:30 PM", "5:30 AM", 8.0, 8))  # 2 days ago — good
    docs.append(_sleep(3, "10:00 PM", "5:30 AM", 7.5, 7))  # 3 days ago — ok (post intervals)
    docs.append(_sleep(4, "9:30 PM", "5:30 AM", 8.0, 8))  # 4 days ago — good
    docs.append(_sleep(5, "9:30 PM", "5:30 AM", 8.5, 8))  # 5 days ago — rest day, great
    docs.append(_sleep(6, "9:15 PM", "5:30 AM", 9.0, 8))  # 6 days ago — recovery catching up
    docs.append(_sleep(7, "9:30 PM", "5:30 AM", 8.5, 8))  # 7 days ago — body catching up
    docs.append(_sleep(8, "9:45 PM", "5:30 AM", 8.0, 7))  # 8 days ago
    docs.append(_sleep(9, "9:45 PM", "5:30 AM", 7.5, 6, "Restless, legs aching"))  # After Day 10 crash
    docs.append(_sleep(10, "10:15 PM", "5:30 AM", 7.0, 6, "Legs aching, restless after hard intervals"))
    docs.append(_sleep(11, "9:45 PM", "5:30 AM", 7.5, 7))
    docs.append(_sleep(12, "9:45 PM", "5:30 AM", 8.0, 7))
    docs.append(_sleep(13, "9:30 PM", "5:30 AM", 8.5, 8))
    docs.append(_sleep(14, "9:30 PM", "5:30 AM", 8.0, 8))

    # TODAY — NOT LOGGED YET

    return _insert(db, "SleepEvent", docs)


# ===================================================================
# Training Events
# ===================================================================


def _seed_training_events(db: Database, user_id: str) -> int:
    docs = []

    def _training(day: int, name: str, training_type: str, duration: int,
                  rpe: int, muscle_groups: list[str],
                  hour: int = 6, minute: int = 0,
                  notes: str | None = None,
                  logged_via: str = "workout_mode") -> dict:
        period = "am" if hour < 12 else "pm"
        evt = _base_event(user_id, "training", _day(day, hour, minute),
                          logged_via=logged_via,
                          conversation_id=_conv_id(day, period))
        evt.update({
            "training_type": training_type,
            "training_name": name,
            "description": None,
            "duration_minutes": duration,
            "rpe": rpe,
            "performance_quality": "good" if rpe <= 7 else "okay",
            "muscle_groups": muscle_groups,
            "notes": notes,
        })
        return evt

    # --- Day 1 (yesterday, Friday) — Swim + Full Body ---
    docs.append(_training(1, "Swimming", "swimming", 55, 7, ["full body"], 6, 0))
    docs.append(_training(1, "Strength — Full Body", "strength", 55, 7, ["full body"], 17, 30))

    # --- Day 2 (Thursday) — Run + Upper ---
    docs.append(_training(2, "Running", "running", 55, 7, ["quads", "hamstrings", "calves"], 6, 0))
    docs.append(_training(2, "Strength — Upper Body", "strength", 55, 7, ["chest", "shoulders", "back", "arms"], 17, 30))

    # --- Day 3 (Wednesday) — Cycling intervals + Legs ---
    docs.append(_training(3, "Cycling — Intervals", "cycling", 130, 8, ["quads", "hamstrings", "glutes"], 6, 0,
                          "Hard interval session, handled well this time"))
    docs.append(_training(3, "Strength — Legs", "strength", 55, 7, ["quads", "hamstrings", "glutes", "calves"], 17, 30))

    # --- Day 4 (Tuesday) — Swim + Upper ---
    docs.append(_training(4, "Swimming", "swimming", 65, 7, ["full body"], 6, 0))
    docs.append(_training(4, "Strength — Upper Body", "strength", 60, 7, ["chest", "shoulders", "back", "arms"], 17, 30))

    # --- Day 5 (Monday — Rest day) — Light gym only ---
    docs.append(_training(5, "Light Gym — Mobility + Core", "mobility", 40, 3, ["core", "full body"], 17, 0,
                          logged_via="voice_conversation"))

    # --- Day 6 (Sunday) — Modified long run + Core ---
    docs.append(_training(6, "Running — Long Run (shortened)", "running", 70, 6, ["quads", "hamstrings", "calves"], 6, 0,
                          "Shortened from 18km to 14km"))
    docs.append(_training(6, "Core + Stretch", "mobility", 25, 2, ["core", "full body"], 16, 0,
                          logged_via="voice_conversation"))

    # --- Day 7 (Saturday) — Modified ride, SKIPPED PM ---
    docs.append(_training(7, "Cycling — Long Ride (shortened)", "cycling", 150, 7, ["quads", "hamstrings", "glutes"], 6, 30,
                          "Shortened from 100km to 70km, accumulated fatigue"))
    # PM session SKIPPED — rare miss

    # --- Day 8 (Friday) — Swim + Full Body (easy) ---
    docs.append(_training(8, "Swimming — Technique Focus", "swimming", 50, 6, ["full body"], 6, 0,
                          "Kept easy, technique focus"))
    docs.append(_training(8, "Strength — Full Body", "strength", 50, 6, ["full body"], 17, 30))

    # --- Day 9 (Thursday) — Run + Upper (cut short) ---
    docs.append(_training(9, "Running — Easy", "running", 50, 6, ["quads", "hamstrings", "calves"], 6, 0,
                          "Deliberately easy, felt tired"))
    docs.append(_training(9, "Strength — Upper (cut short)", "strength", 45, 6, ["chest", "shoulders", "back", "arms"], 17, 30,
                          "Low energy, cut short"))

    # --- Day 10 (Wednesday) — Cycling intervals + Legs (brutal) ---
    docs.append(_training(10, "Cycling — Hard Intervals", "cycling", 120, 8, ["quads", "hamstrings", "glutes"], 6, 0,
                          "Very hard interval session"))
    docs.append(_training(10, "Strength — Legs", "strength", 50, 8, ["quads", "hamstrings", "glutes", "calves"], 17, 30))

    # TODAY (Day 0) — AM cycling done but NOT LOGGED

    return _insert(db, "TrainingEvent", docs)


# ===================================================================
# Caffeine Events
# ===================================================================


def _seed_caffeine_events(db: Database, user_id: str) -> int:
    docs = []

    def _coffee(day: int, hour: int, minute: int = 0,
                source: str = "espresso", mg: float = 80.0) -> dict:
        period = "am" if hour < 12 else "pm"
        evt = _base_event(user_id, "caffeine", _day(day, hour, minute),
                          conversation_id=_conv_id(day, period))
        evt.update({
            "source": source,
            "drink_name": source,
            "caffeine_mg": mg,
            "size": "single" if source == "espresso" else "one",
            "time_consumed": f"{hour}:{minute:02d}",
            "notes": None,
        })
        return evt

    # Last 5 days — morning espresso + caffeine gel + afternoon espresso
    for day in range(1, 6):
        docs.append(_coffee(day, 5, 45, "espresso", 80.0))
        docs.append(_coffee(day, 13, 0, "espresso", 80.0))

    # Caffeine gels on training days (not rest days)
    for day in [1, 2, 3, 4]:
        docs.append(_coffee(day, 5, 55, "caffeine_gel", 50.0))

    # Earlier days
    for day in range(6, 11):
        docs.append(_coffee(day, 5, 45, "espresso", 80.0))
        docs.append(_coffee(day, 13, 0, "espresso", 80.0))

    # TODAY — morning espresso had but NOT LOGGED

    return _insert(db, "CaffeineEvent", docs)


# ===================================================================
# Supplement Events
# ===================================================================


def _seed_supplement_events(db: Database, user_id: str) -> int:
    docs = []

    def _supp(day: int, hour: int, name: str, dosage: str, timing: str) -> dict:
        period = "am" if hour < 12 else "pm"
        evt = _base_event(user_id, "supplements", _day(day, hour, 0),
                          conversation_id=_conv_id(day, period))
        evt.update({
            "supplements_taken": [
                {"supplement_name": name, "dosage": dosage, "timing": timing, "taken": True},
            ],
            "notes": None,
        })
        return evt

    # Last 3 days — full stack
    for day in range(1, 4):
        docs.append(_supp(day, 5, "Creatine", "5g", "morning"))
        docs.append(_supp(day, 5, "Multivitamin", "1 tablet", "morning"))
        docs.append(_supp(day, 5, "Fish Oil", "2 capsules", "morning"))
        docs.append(_supp(day, 5, "Electrolytes", "1 scoop", "morning"))
        docs.append(_supp(day, 18, "Whey Protein", "30g", "post_workout"))
        docs.append(_supp(day, 21, "Magnesium", "400mg", "evening"))

    # Day 10 — missed evening magnesium
    docs.append(_supp(10, 5, "Creatine", "5g", "morning"))
    docs.append(_supp(10, 5, "Multivitamin", "1 tablet", "morning"))
    docs.append(_supp(10, 5, "Fish Oil", "2 capsules", "morning"))
    docs.append(_supp(10, 5, "Electrolytes", "1 scoop", "morning"))
    docs.append(_supp(10, 18, "Whey Protein", "30g", "post_workout"))
    # No magnesium on Day 10 — forgot

    # TODAY — supplements taken but NOT LOGGED

    return _insert(db, "SupplementEvent", docs)


# ===================================================================
# Energy Events
# ===================================================================


def _seed_energy_events(db: Database, user_id: str) -> int:
    docs = []

    def _energy(day: int, hour: int, level: int, trend: str,
                factors: list[str] | None = None) -> dict:
        evt = _base_event(user_id, "energy", _day(day, hour, 0),
                          conversation_id=_conv_id(day, "am"))
        evt.update({
            "time_of_day": (
                "morning" if hour < 12 else
                "afternoon" if hour < 17 else
                "evening"
            ),
            "energy_level": level,
            "trend": trend,
            "contributing_factors": factors or [],
            "notes": None,
        })
        return evt

    # Recent days — recovered energy
    docs.append(_energy(1, 10, 8, "stable"))
    docs.append(_energy(2, 10, 7, "stable"))
    docs.append(_energy(3, 10, 7, "stable"))
    docs.append(_energy(4, 10, 8, "rising"))
    docs.append(_energy(5, 10, 8, "stable"))

    # Under-fueling arc
    docs.append(_energy(6, 10, 7, "rising"))   # recovering
    docs.append(_energy(7, 10, 6, "stable"))   # still low
    docs.append(_energy(8, 10, 6, "rising"))   # slightly better
    docs.append(_energy(9, 10, 4, "crashed", ["under_fueling", "poor_sleep"]))  # worst
    docs.append(_energy(10, 10, 5, "falling", ["under_fueling"]))  # bad
    docs.append(_energy(12, 10, 6, "falling"))  # rest day but flat

    return _insert(db, "EnergyEvent", docs)


# ===================================================================
# Mental State Events
# ===================================================================


def _seed_mental_state_events(db: Database, user_id: str) -> int:
    docs = []

    def _mental(day: int, mood: int, mood_desc: str, stress: int,
                motivation: int, factors: list[str] | None = None) -> dict:
        evt = _base_event(user_id, "mental_state", _day(day, 10, 0),
                          conversation_id=_conv_id(day, "am"))
        evt.update({
            "mood": mood,
            "mood_description": mood_desc,
            "stress_level": stress,
            "motivation_level": motivation,
            "contributing_factors": factors or [],
            "coping_actions": [],
            "notes": None,
        })
        return evt

    # Day 10 — training load stress
    docs.append(_mental(10, 5, "stressed", 5, 6, ["training_load", "fatigue"]))
    # Day 7 — frustration at cut ride and missed PM
    docs.append(_mental(7, 6, "frustrated", 4, 5, ["training", "fatigue"]))

    return _insert(db, "MentalStateEvent", docs)


# ===================================================================
# Recovery Events
# ===================================================================


def _seed_recovery_checkin_events(db: Database, user_id: str) -> int:
    docs = []

    def _checkin(day: int, soreness: int, fatigue: int, readiness: int,
                 areas: list[dict] | None = None,
                 notes: str | None = None) -> dict:
        evt = _base_event(user_id, "recovery", _day(day, 9, 0),
                          conversation_id=_conv_id(day, "am"))
        evt.update({
            "overall_soreness": soreness,
            "overall_fatigue": fatigue,
            "readiness_to_train": readiness,
            "soreness_areas": areas or [],
            "notes": notes,
        })
        return evt

    # Day 10 — high soreness after hard day + under-fueling
    docs.append(_checkin(10, 6, 7, 4,
                         [{"body_part": "quads", "severity": 6, "type": "doms",
                           "notes": "After hard cycling intervals"}],
                         "Hitting a wall, legs are destroyed"))

    # Day 8 — improving
    docs.append(_checkin(8, 4, 5, 5,
                         [{"body_part": "quads", "severity": 3, "type": "doms"}],
                         "Slightly better after eating more yesterday"))

    # Day 6 — good recovery
    docs.append(_checkin(6, 3, 3, 7, [], "Feeling much better, recovery catching up"))

    # Day 3 — expected soreness after intervals
    docs.append(_checkin(3, 4, 4, 7,
                         [{"body_part": "quads", "severity": 4, "type": "doms",
                           "notes": "Expected after intervals"}],
                         "Handled the intervals well, normal DOMS"))

    # Day 13 — after long run
    docs.append(_checkin(13, 4, 3, 7,
                         [{"body_part": "quads", "severity": 3, "type": "doms"}],
                         "Legs tired but manageable after 18km"))

    return _insert(db, "RecoveryCheckin", docs)


def _seed_recovery_action_events(db: Database, user_id: str) -> int:
    docs = []

    def _action(day: int, action_type: str, duration: int,
                areas: list[str], benefit: int,
                hour: int = 19) -> dict:
        evt = _base_event(user_id, "recovery", _day(day, hour, 0),
                          conversation_id=_conv_id(day, "pm"))
        evt.update({
            "action_type": action_type,
            "duration_minutes": duration,
            "body_areas": areas,
            "perceived_benefit": benefit,
            "notes": None,
        })
        return evt

    # Sauna sessions (3-4x/week)
    docs.append(_action(1, "sauna", 20, ["full body"], 8))
    docs.append(_action(3, "sauna", 20, ["full body"], 8))
    docs.append(_action(5, "sauna", 25, ["full body"], 8))
    docs.append(_action(7, "sauna", 20, ["full body"], 7))
    docs.append(_action(10, "sauna", 20, ["full body"], 7))
    docs.append(_action(12, "sauna", 20, ["full body"], 8))
    docs.append(_action(14, "sauna", 20, ["full body"], 8))

    # Cold plunge sessions (1-2x/week)
    docs.append(_action(3, "cold_plunge", 5, ["full body"], 7, hour=10))
    docs.append(_action(8, "cold_plunge", 5, ["full body"], 7))
    docs.append(_action(13, "cold_plunge", 5, ["full body"], 7, hour=10))

    # Stretching (daily, track a few)
    docs.append(_action(1, "stretching", 15, ["full body"], 7))
    docs.append(_action(2, "stretching", 15, ["full body"], 7))
    docs.append(_action(3, "stretching", 15, ["full body"], 7))

    # Foam rolling on rest days
    docs.append(_action(5, "foam_rolling", 15, ["quads", "calves", "back"], 7, hour=17))
    docs.append(_action(12, "foam_rolling", 15, ["quads", "calves", "back"], 7, hour=17))

    return _insert(db, "RecoveryAction", docs)


# ===================================================================
# Contextual Events
# ===================================================================


def _seed_contextual_events(db: Database, user_id: str) -> int:
    docs = []

    # Race prep context
    evt = _base_event(user_id, "contextual", _day(2, 10, 0),
                      conversation_id=_conv_id(2, "am"))
    evt.update({
        "context_type": "competition_prep",
        "description": "Half-Ironman race 10 weeks out, entering volume build phase",
        "severity_impact": 3,
        "work_data": None,
        "impacts": ["training_schedule", "nutrition"],
        "notes": "Need to start increasing run volume",
    })
    docs.append(evt)

    return _insert(db, "ContextualEvent", docs)


# ===================================================================
# Body Composition Events
# ===================================================================


def _seed_body_composition_events(db: Database, user_id: str) -> int:
    docs = []

    evt = _base_event(user_id, "body_composition", _day(5, 5, 45),
                      conversation_id=_conv_id(5, "am"))
    evt.update({
        "weight_kg": 74.2,
        "weight_lbs": None,
        "body_fat_percentage": None,
        "measurement_method": "scale",
        "how_feeling_about_body": "good",
        "notes": "Morning weight, fasted, post-rest day",
    })
    docs.append(evt)

    return _insert(db, "BodyCompositionEvent", docs)


# ===================================================================
# Hunger/Satiety Events
# ===================================================================


def _seed_hunger_satiety_events(db: Database, user_id: str) -> int:
    docs = []

    # Day 10 — low appetite during under-fueling (paradoxical)
    evt1 = _base_event(user_id, "hunger_satiety", _day(10, 12, 0),
                       conversation_id=_conv_id(10, "am"))
    evt1.update({
        "time_of_day": "afternoon",
        "hunger_level": 3,
        "satiety_level": None,
        "context": "after_workout",
        "craving": None,
        "hours_since_last_meal": 6.5,
        "notes": "Nauseous after hard ride, no appetite despite 6h since eating",
    })
    docs.append(evt1)

    # Day 9 — still suppressed
    evt2 = _base_event(user_id, "hunger_satiety", _day(9, 10, 0),
                       conversation_id=_conv_id(9, "am"))
    evt2.update({
        "time_of_day": "morning",
        "hunger_level": 4,
        "satiety_level": None,
        "context": "between_meals",
        "craving": None,
        "hours_since_last_meal": 4.0,
        "notes": "Appetite still low, forcing myself to eat",
    })
    docs.append(evt2)

    # Day 5 — appetite recovered
    evt3 = _base_event(user_id, "hunger_satiety", _day(5, 10, 0),
                       conversation_id=_conv_id(5, "am"))
    evt3.update({
        "time_of_day": "morning",
        "hunger_level": 7,
        "satiety_level": None,
        "context": "between_meals",
        "craving": "carbs",
        "hours_since_last_meal": 3.0,
        "notes": "Hungry again, craving carbs — good sign",
    })
    docs.append(evt3)

    return _insert(db, "HungerSatietyEvent", docs)


# ===================================================================
# Patterns
# ===================================================================


def _seed_patterns(db: Database, user_id: str) -> int:
    docs = []

    # Pattern 1: Under-fueling → Energy Crash + Poor Recovery (multi_day_sequence)
    docs.append({
        "user_id": user_id,
        "pattern_id": "under_fueling_energy_crash",
        "pattern_type": "multi_day_sequence",
        "pattern_name": "Under-fueling → Energy Crash + Poor Recovery",
        "pattern_description": (
            "When Vikram's calorie intake drops significantly below his ~3200 cal target "
            "for 2+ consecutive days, his energy crashes and recovery deteriorates — "
            "soreness increases and readiness to train drops."
        ),
        "modules_involved": ["nutrition", "energy", "recovery"],
        "confidence": "emerging",
        "state": "active",
        "statistics": {
            "times_detected": 1,
            "times_confirmed": 1,
            "times_broken": 0,
            "first_detected": _day(8),
            "last_detected": _day(8),
            "average_duration_days": 3,
            "confirmation_rate": 1.0,
        },
        "multi_day_sequence_data": {
            "sequence_steps": [
                {"day": 1, "module": "nutrition", "expected_event": "Calorie intake < 2800 cal", "is_trigger": True},
                {"day": 2, "module": "energy", "expected_event": "Energy level drops noticeably (< 6/10)", "is_trigger": False},
                {"day": 3, "module": "recovery", "expected_event": "Soreness spikes, readiness drops (< 5/10)", "is_trigger": False},
            ],
            "total_days": 3,
            "critical_break_points": [1],
            "cascade_probability": 0.8,
        },
        "warning_text": "Your calorie intake has been low — this could affect your energy and recovery if it continues.",
        "suggestion_text": "Try to hit at least 3000 cal today, especially around your workouts.",
        "encouragement_text": None,
        "insight_text": "Last time you under-fueled for 3 days, your energy dropped to 4/10 and soreness spiked.",
        "when_to_surface": {
            "timing": "trigger_detected",
            "channel": "voice_call",
            "frequency": "daily_max_once",
            "minimum_confidence": "emerging",
        },
        "intervention_type": "warning",
        "impact_level": "high",
        "actionability": "highly_actionable",
        "user_interaction": {
            "times_surfaced": 0,
            "user_reactions": [],
            "user_found_helpful": None,
            "last_surfaced": None,
        },
        "invalidation": {
            "invalidated": False,
            "invalidation_reason": None,
            "invalidated_at": None,
        },
        "relevance_score": 85.0,
        "priority_rank": 1,
        "related_patterns": [],
        "supporting_evidence": [
            {"date": _day(12), "description": "Day 12: 2800 cal → Day 11: energy 6 → Day 10: soreness 6/10, readiness 4/10",
             "event_ids": []},
        ],
        "discovered_at": _day(8),
        "last_validated": _day(8),
        "discovery_job_id": "discovery_job_vikram_001",
        "created_at": _day(8),
        "updated_at": _day(8),
    })

    # Pattern 2: Hard Intervals → Sleep Disruption (simple_direct)
    docs.append({
        "user_id": user_id,
        "pattern_id": "hard_intervals_sleep_disruption",
        "pattern_type": "simple_direct",
        "pattern_name": "Hard Intervals → Sleep Disruption",
        "pattern_description": (
            "When Vikram does a high-intensity interval session (cycling or running, RPE >= 8), "
            "he tends to have disrupted sleep that night — legs aching, restless."
        ),
        "modules_involved": ["training", "sleep"],
        "confidence": "observing",
        "state": "active",
        "statistics": {
            "times_detected": 1,
            "times_confirmed": 1,
            "times_broken": 1,
            "first_detected": _day(8),
            "last_detected": _day(8),
            "average_duration_days": 1,
            "confirmation_rate": 0.5,
        },
        "simple_direct_data": {
            "trigger_module": "training",
            "trigger_condition": "Cycling or running interval session logged with RPE >= 8",
            "outcome_module": "sleep",
            "expected_outcome": "Sleep quality drops below 7/10, restless/aching legs",
            "typical_delay": "same night",
            "strength": "weak",
        },
        "warning_text": "Hard interval sessions may affect your sleep tonight.",
        "suggestion_text": "Consider extra stretching and maybe a sauna after intense intervals.",
        "encouragement_text": None,
        "insight_text": "After your last hard interval session, your sleep quality dropped to 6/10.",
        "when_to_surface": {
            "timing": "trigger_detected",
            "channel": "voice_call",
            "frequency": "every_occurrence",
            "minimum_confidence": "emerging",
        },
        "intervention_type": "suggestion",
        "impact_level": "low",
        "actionability": "moderately_actionable",
        "user_interaction": {
            "times_surfaced": 0,
            "user_reactions": [],
            "user_found_helpful": None,
            "last_surfaced": None,
        },
        "invalidation": {
            "invalidated": False,
            "invalidation_reason": None,
            "invalidated_at": None,
        },
        "relevance_score": 45.0,
        "priority_rank": 2,
        "related_patterns": [{"pattern_id": "under_fueling_energy_crash", "relationship": "contributes_to"}],
        "supporting_evidence": [
            {"date": _day(10), "description": "RPE 8 cycling intervals → sleep quality 6/10, legs aching",
             "event_ids": []},
        ],
        "discovered_at": _day(8),
        "last_validated": _day(3),
        "discovery_job_id": "discovery_job_vikram_001",
        "created_at": _day(8),
        "updated_at": _day(3),
    })

    return _insert(db, "Pattern", docs)


def _seed_active_patterns(db: Database, user_id: str) -> int:
    docs = []

    # Under-fueling pattern — monitoring, no trigger today
    docs.append({
        "user_id": user_id,
        "pattern_id": "under_fueling_energy_crash",
        "instance_id": "instance_under_fueling_001",
        "triggered_at": None,
        "status": "monitoring",
        "outcome_status": None,
        "relevance_window": {
            "start_date": _day(0, 0, 0),
            "end_date": _day(0, 23, 59),
            "total_days": 1,
            "current_day": 1,
            "current_phase": "watching_for_trigger",
        },
        "daily_logs": [
            {
                "calendar_date": _day(0, 0, 0),
                "day_number": 1,
                "day_status": "in_progress",
                "events_logged": [],
                "questions_asked": [],
                "notes": "Monitoring for calorie dip",
            },
        ],
        "surfacing_history": [],
        "created_at": _day(0, 0, 0),
        "updated_at": _day(0, 0, 0),
    })

    # Hard intervals → sleep — no trigger today (today is cycling but not logged yet)
    docs.append({
        "user_id": user_id,
        "pattern_id": "hard_intervals_sleep_disruption",
        "instance_id": "instance_intervals_sleep_001",
        "triggered_at": None,
        "status": "monitoring",
        "outcome_status": None,
        "relevance_window": {
            "start_date": _day(0, 0, 0),
            "end_date": _day(0, 23, 59),
            "total_days": 1,
            "current_day": 1,
            "current_phase": "watching_for_trigger",
        },
        "daily_logs": [
            {
                "calendar_date": _day(0, 0, 0),
                "day_number": 1,
                "day_status": "in_progress",
                "events_logged": [],
                "questions_asked": [],
                "notes": "Monitoring for high-intensity interval session",
            },
        ],
        "surfacing_history": [],
        "created_at": _day(0, 0, 0),
        "updated_at": _day(0, 0, 0),
    })

    return _insert(db, "UserActivePatterns", docs)


# ===================================================================
# Conversations
# ===================================================================


def _seed_conversations(db: Database, user_id: str) -> int:
    docs = []

    # Yesterday — AM workout mode call (swimming)
    docs.append({
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "workout",
        "started_at": _day(1, 8, 0),
        "ended_at": _day(1, 8, 10),
        "duration_minutes": 10.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {
            "full_text": (
                "AI: Good morning Vikram! How was the swim?\n"
                "User: Good swim, 3km in 55 minutes. Felt strong.\n"
                "AI: Nice! How'd you sleep?\n"
                "User: 8 hours, slept well.\n"
                "AI: And breakfast?\n"
                "User: Oats with banana and peanut butter before the swim. "
                "Had a recovery smoothie after.\n"
                "AI: Supplements?\n"
                "User: Took everything — creatine, multivitamin, fish oil, electrolytes.\n"
                "AI: Race is coming up. How's the prep feeling?\n"
                "User: Yeah 10 weeks out, need to start increasing run volume soon.\n"
            ),
            "speech_chunks": [],
            "total_chunks": 12,
            "total_audio_seconds": 150.0,
        },
        "pre_conversation_context": {
            "questions_generated": [
                {"question_text": "How was the swim?", "priority": 1, "related_module": "training",
                 "was_asked": True, "user_answered": True},
                {"question_text": "How did you sleep?", "priority": 2, "related_module": "sleep",
                 "was_asked": True, "user_answered": True},
                {"question_text": "What did you have for breakfast?", "priority": 3, "related_module": "nutrition",
                 "was_asked": True, "user_answered": True},
                {"question_text": "Supplements taken?", "priority": 4, "related_module": "supplements",
                 "was_asked": True, "user_answered": True},
            ],
            "conversation_opener": "Good morning Vikram!",
            "tone_guidance": "motivational, detailed",
            "topics_to_avoid": [],
            "active_pattern_ids": ["under_fueling_energy_crash", "hard_intervals_sleep_disruption"],
            "on_the_fly_insights": [],
        },
        "post_conversation": {},
        "metrics": {
            "user_messages_count": 5,
            "ai_messages_count": 5,
            "questions_asked": 4,
            "questions_answered": 5,
            "topics_discussed": ["training", "sleep", "nutrition", "supplements", "competition"],
            "user_initiated_topics": ["competition"],
            "denied_modules": [],
        },
        "created_at": _day(1, 8, 0),
        "updated_at": _day(1, 8, 10),
    })

    # Yesterday — PM workout mode call (strength)
    docs.append({
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "workout",
        "started_at": _day(1, 18, 15),
        "ended_at": _day(1, 18, 25),
        "duration_minutes": 10.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {
            "full_text": (
                "AI: Hey Vikram, how was the full body session?\n"
                "User: Felt great, 55 minutes, RPE 7. Hit all my numbers.\n"
                "AI: Did you have your afternoon coffee?\n"
                "User: Yes, espresso at 1. Had a banana and PB before the session too.\n"
                "AI: Post-workout shake?\n"
                "User: Having it now. Dinner will be chicken and sweet potato.\n"
                "AI: Planning a sauna today?\n"
                "User: Yeah, 20 minutes after dinner.\n"
            ),
            "speech_chunks": [],
            "total_chunks": 10,
            "total_audio_seconds": 120.0,
        },
        "pre_conversation_context": {
            "questions_generated": [],
        },
        "post_conversation": {},
        "metrics": {
            "user_messages_count": 4,
            "ai_messages_count": 4,
            "questions_asked": 3,
            "questions_answered": 4,
            "topics_discussed": ["training", "caffeine", "nutrition", "recovery"],
            "user_initiated_topics": [],
            "denied_modules": [],
        },
        "created_at": _day(1, 18, 15),
        "updated_at": _day(1, 18, 25),
    })

    # Day 2 — morning call
    docs.append({
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "workout",
        "started_at": _day(2, 8, 0),
        "ended_at": _day(2, 8, 8),
        "duration_minutes": 8.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {"full_text": "", "speech_chunks": [], "total_chunks": 8},
        "pre_conversation_context": {
            "questions_generated": [],
            "conversation_opener": "Morning Vikram!",
        },
        "post_conversation": {},
        "metrics": {
            "user_messages_count": 4,
            "ai_messages_count": 4,
            "questions_asked": 3,
            "questions_answered": 3,
            "topics_discussed": ["training", "sleep", "nutrition", "supplements"],
            "user_initiated_topics": ["competition"],
            "denied_modules": [],
        },
        "created_at": _day(2, 8, 0),
        "updated_at": _day(2, 8, 8),
    })

    # TODAY — NO conversations yet (this is the first call)

    return _insert(db, "Conversation", docs)
