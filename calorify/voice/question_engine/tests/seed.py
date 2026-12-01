"""
Seed realistic dummy data for Question Engine pipeline testing.

Persona: "Arjun" — 28M, Bangalore, intermediate lifter (Upper/Lower split, 4 days/week).
Mixed diet (~2200 cal/day), takes whey protein + creatine + multivitamin.
Occasional social drinker. No menstrual cycle tracking.

Timeline: 14 days of data (Day 1 = 14 days ago, Day 14 = yesterday).
Today (Day 0) has partial data — breakfast + coffee logged, simulating a
mid-day call where the question engine should detect remaining gaps.

Realistic state built up over time:
- Module memories reflect 14-day baselines (as nightly recalculation would set)
- Templates show established habits (frequency_14d matches actual event counts)
- VoiceAIMemory recent_mentions trace to actual conversations
- One active pattern found by pattern discovery job
- One active injury (recovering knee, day 6) from a training incident

Day-by-day plan:
  Day 1  (14d ago, Sat): Rest day. Normal eating. Good sleep (8h).
  Day 2  (13d ago, Sun): Rest day. Meal prep. Good sleep.
  Day 3  (12d ago, Mon): Upper body. Normal eating. Good sleep.
  Day 4  (11d ago, Tue): Lower body. Normal eating. Good sleep.
  Day 5  (10d ago, Wed): Rest day. Normal eating. Good sleep.
  Day 6  (9d ago, Thu):  Upper body. Normal eating. Good sleep.
  Day 7  (8d ago, Fri):  Lower body. **KNEE TWEAK** during squats (injury onset).
                          Moderate pain. Stopped workout early.
  Day 8  (7d ago, Sat):  Rest day. Knee still hurts (pain 6/10). Ice + rest.
                          **Alcohol** (friend's birthday, 3 beers).
                          **Late dinner** (11 PM after party).
  Day 9  (6d ago, Sun):  Rest day. **POOR SLEEP** (5h, quality 4 — after alcohol
                          + late dinner). Low energy (3/10). Knee pain 5/10.
                          Stressed about injury.
  Day 10 (5d ago, Mon):  Modified upper body (avoided pressing, knee-friendly).
                          Sleep recovered. Knee improving (pain 4/10).
                          **Work stress** (deadline).
  Day 11 (4d ago, Tue):  Light cardio (stationary bike, knee rehab).
                          Normal eating. Knee 3/10. Recovery checkin.
  Day 12 (3d ago, Wed):  Upper body (full). Normal eating. Good sleep.
                          Knee 2/10. Feels almost ready.
  Day 13 (2d ago, Thu):  **Body composition** weigh-in (78.5 kg).
                          Rest day. Normal eating. Mentioned "trying cold showers
                          for recovery" in conversation.
  Day 14 (1d ago, Fri):  Upper body. Normal eating. Good sleep. Knee 2/10.
                          Mentioned considering lower body tomorrow.

  Today (Day 0, Sat):    PARTIAL — breakfast + coffee logged in morning call.
                          No lunch, dinner, training, supplements yet.
                          This is the state when question engine runs.

Active pattern (simple_direct):
    "Late dinner → poor sleep" — discovered from Day 8→9 + historical data.
    Currently in monitoring phase (no trigger yet today).

Active injury:
    Right knee strain, day 6 of recovery. Status: recovering. Pain 2/10.
    Expected to affect question engine: injury follow-up question.

Recent mention:
    "Trying cold showers for recovery" — mentioned Day 13. Active experiment.
    Expected to affect question engine: memory follow-up question.

Conversations: 2 per day (morning ~10 AM, sometimes evening ~7 PM).
Total conversations over 14 days: ~22.
Today: 1 conversation already (morning, logged breakfast + coffee + sleep).

Usage:
    from calorify.voice.question_engine.tests.seed import seed_all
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
    For simplicity we store as UTC: hour given is IST, converted to UTC.
    """
    base = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    # IST offset: subtract 5h30m to convert IST hour to UTC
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
# Conversation IDs (referenced by events and conversations)
# ===================================================================

def _conv_id(day: int, period: str = "am") -> str:
    """Generate a conversation ID: conv_day{N}_{am|pm}."""
    return f"conv_day{day}_{period}"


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
        "recovery": ObjectId(),
        "illness": ObjectId(),
        "injury": ObjectId(),
        "contextual": ObjectId(),
        "body_composition": ObjectId(),
        "hunger_satiety": ObjectId(),
        "competition": ObjectId(),
    }

    # Core memory
    counts["VoiceAIMemory"] = _seed_voice_ai_memory(db, user_id, mem_ids)

    # Module memories (all 15)
    counts.update(_seed_module_memories(db, user_id, mem_ids))

    # Events (14 days + today partial)
    counts["CalorieEvent"] = _seed_nutrition_events(db, user_id)
    counts["SleepEvent"] = _seed_sleep_events(db, user_id)
    counts["TrainingEvent"] = _seed_training_events(db, user_id)
    counts["CaffeineEvent"] = _seed_caffeine_events(db, user_id)
    counts["SupplementEvent"] = _seed_supplement_events(db, user_id)
    counts["AlcoholEvent"] = _seed_alcohol_events(db, user_id)
    counts["EnergyEvent"] = _seed_energy_events(db, user_id)
    counts["MentalStateEvent"] = _seed_mental_state_events(db, user_id)
    counts["RecoveryCheckin"] = _seed_recovery_checkin_events(db, user_id)
    counts["RecoveryAction"] = _seed_recovery_action_events(db, user_id)
    counts["InjuryEvent"] = _seed_injury_events(db, user_id)
    counts["ContextualEvent"] = _seed_contextual_events(db, user_id)
    counts["BodyCompositionEvent"] = _seed_body_composition_events(db, user_id)
    counts["HungerSatietyEvent"] = _seed_hunger_satiety_events(db, user_id)
    # No illness, menstrual cycle, or competition events (realistic for this persona)
    counts["IllnessEvent"] = 0
    counts["MenstrualCycleEvent"] = 0
    counts["CompetitionEvent"] = 0

    # Patterns
    counts["Pattern"] = _seed_patterns(db, user_id)
    counts["UserActivePatterns"] = _seed_active_patterns(db, user_id)

    # Conversations (including today's morning call)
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
            "age": 28,
            "location": "Bangalore, India",
            "timezone": "Asia/Kolkata",
            "occupation": "Software Engineer",
        },
        "preferences": {
            "dietary": {
                "type": "omnivore",
                "restrictions": [],
                "food_preferences": ["Indian food", "high protein"],
                "eating_style": "structured",
            },
            "training": {
                "training_modality": ["strength", "cardio"],
                "environment": "gym",
                "training_partner": "solo",
            },
            "lifestyle": {
                "workout_timing_preference": "evening",
                "sleep_routine_preference": ["consistent"],
                "typical_schedule": "9_to_5",
            },
            "alcohol": {
                "drinks_alcohol": True,
                "preferred_drinks": ["beer", "whiskey"],
                "typical_frequency": "occasionally",
                "typical_amount": "2-3 drinks",
            },
            "contextual": {
                "work_type": "office",
                "stress_management_methods": ["exercise", "gaming"],
            },
            "communication": {
                "preferred_name": "Arjun",
                "tone_preference": "casual",
                "detail_level": "moderate",
                "asks_follow_up_questions": True,
            },
        },
        "goals": {
            "primary_goal": "gain_muscle",
            "specific_goals": [
                {
                    "goal_id": "goal_bench_press",
                    "module": "training",
                    "goal_description": "Bench press 100kg",
                    "target_value": 100.0,
                    "target_date": None,
                    "status": "active",
                    "created_at": _day(30),
                },
                {
                    "goal_id": "goal_weight",
                    "module": "body_composition",
                    "goal_description": "Reach 80kg lean",
                    "target_value": 80.0,
                    "target_date": None,
                    "status": "active",
                    "created_at": _day(30),
                },
            ],
            "current_focus": ["recovering from knee injury", "maintaining upper body strength"],
        },
        "recent_mentions": [
            {
                "mention_id": "mention_cold_showers",
                "mention": "Trying cold showers after workouts for recovery",
                "category": "experiment",
                "related_module": "recovery",
                "actionable": True,
                "extracted_info": {"experiment": "cold showers", "purpose": "recovery"},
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
                "mention_id": "mention_knee_recovery",
                "mention": "Knee injury from squats, taking it easy on lower body",
                "category": "injury_update",
                "related_module": "injury",
                "actionable": True,
                "extracted_info": {"injury": "knee strain", "cause": "squats"},
                "first_mentioned": _day(8),
                "last_mentioned": _day(1),
                "mention_count": 5,
                "expires_at": _day(8) + timedelta(days=30),
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
            {
                "mention_id": "mention_lower_body_tomorrow",
                "mention": "Thinking about trying lower body again tomorrow",
                "category": "schedule_change",
                "related_module": "training",
                "actionable": True,
                "extracted_info": {"plan": "lower body session", "when": "tomorrow"},
                "first_mentioned": _day(1),
                "last_mentioned": _day(1),
                "mention_count": 1,
                "expires_at": _day(1) + timedelta(days=30),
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
            "completed_at": _day(30),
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
            "created_at": _day(30),
            "last_updated": _day(0, 10, 30),
            "last_conversation": _day(0, 10, 30),
            "last_pattern_detection_run": _day(1, 2, 0),
            "last_memory_update_run": _day(0, 10, 30),
            "memory_version": 14,
            "total_conversations": 22,
            "total_events_logged": 87,
        },
        "created_at": _day(30),
        "updated_at": _day(0, 10, 30),
    }
    return _insert(db, "VoiceAIMemory", [doc])


# ===================================================================
# Module Memories (all 15)
# ===================================================================


def _seed_module_memories(
    db: Database, user_id: str, mem_ids: dict[str, ObjectId]
) -> dict[str, int]:
    counts = {}
    now = datetime.now(timezone.utc)

    # -- Nutrition Memory --
    counts["NutritionMemory"] = _insert(db, "NutritionMemory", [{
        "_id": mem_ids["nutrition"],
        "user_id": user_id,
        "module": "nutrition",
        "baselines": {
            "meal_timing": {
                "breakfast_usual": "8:30 AM",
                "lunch_usual": "1:00 PM",
                "dinner_usual": "7:30 PM",
                "late_dinner_threshold": "9:00 PM",
            },
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "usual_breakfast": {
                "items": [
                    {"food_name": "Eggs and toast", "last_seen": _day(0, 8, 30), "frequency_14d": 10, "status": "established"},
                    {"food_name": "Oats with protein", "last_seen": _day(2, 8, 30), "frequency_14d": 4, "status": "established"},
                ],
            },
            "usual_lunch": {
                "items": [
                    {"food_name": "Rice and chicken curry", "last_seen": _day(1, 13, 0), "frequency_14d": 8, "status": "established"},
                    {"food_name": "Roti and dal", "last_seen": _day(3, 13, 0), "frequency_14d": 5, "status": "established"},
                ],
            },
            "usual_dinner": {
                "items": [
                    {"food_name": "Chicken breast with rice", "last_seen": _day(1, 19, 30), "frequency_14d": 7, "status": "established"},
                    {"food_name": "Paneer with roti", "last_seen": _day(2, 19, 30), "frequency_14d": 5, "status": "established"},
                ],
            },
            "usual_pre_workout": {
                "items": [],
            },
            "usual_post_workout": {
                "items": [
                    {"food_name": "Whey protein shake", "last_seen": _day(1, 18, 30), "frequency_14d": 8, "status": "established"},
                ],
            },
        },
        "memory_notes": "Arjun eats consistently high protein. Mostly home-cooked Indian food. "
                        "Has a post-workout whey shake after every training session. "
                        "Breakfast is usually eggs or oats. Tends to eat dinner between 7-8 PM. "
                        "Late dinners (after 9 PM) are rare and usually social occasions.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Sleep Memory --
    counts["SleepMemory"] = _insert(db, "SleepMemory", [{
        "_id": mem_ids["sleep"],
        "user_id": user_id,
        "module": "sleep",
        "baselines": {
            "bedtime_usual": "11:00 PM",
            "duration_usual": 7.2,
            "typical_nap_time": None,
            "typical_nap_duration": None,
            "naps_frequently": False,
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "usual_bedtime_routine": {
                "activities": ["phone", "reading"],
                "typical_start_time": "10:30 PM",
                "last_done": _day(1, 22, 30),
                "frequency_14d": 12,
                "status": "established",
            },
        },
        "memory_notes": "Arjun sleeps ~7-7.5h on weeknights, sometimes 8h on weekends. "
                        "Quality usually 7-8/10. Sleep drops to 5-6h and quality 4-5 after "
                        "late dinners or alcohol. Consistent 11 PM bedtime.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Training Memory --
    counts["TrainingMemory"] = _insert(db, "TrainingMemory", [{
        "_id": mem_ids["training"],
        "user_id": user_id,
        "module": "training",
        "baselines": {
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "usual_split": "Upper/Lower, 4 days/week",
            "monday": [{"name": "Upper Body", "training_type": "strength",
                        "muscle_groups": ["chest", "shoulders", "triceps", "back", "biceps"],
                        "typical_time_of_day": "6:00 PM", "typical_duration_minutes": 65,
                        "typical_rpe": 7, "last_done": _day(5, 18, 0),
                        "frequency_14d": 2, "status": "established"}],
            "tuesday": [{"name": "Lower Body", "training_type": "strength",
                         "muscle_groups": ["quads", "hamstrings", "glutes", "calves"],
                         "typical_time_of_day": "6:00 PM", "typical_duration_minutes": 60,
                         "typical_rpe": 8, "last_done": _day(11, 18, 0),
                         "frequency_14d": 1, "status": "fading"}],
            "wednesday": [],
            "thursday": [{"name": "Upper Body", "training_type": "strength",
                          "muscle_groups": ["chest", "shoulders", "triceps", "back", "biceps"],
                          "typical_time_of_day": "6:00 PM", "typical_duration_minutes": 65,
                          "typical_rpe": 7, "last_done": _day(3, 18, 0),
                          "frequency_14d": 2, "status": "established"}],
            "friday": [{"name": "Lower Body", "training_type": "strength",
                        "muscle_groups": ["quads", "hamstrings", "glutes", "calves"],
                        "typical_time_of_day": "6:00 PM", "typical_duration_minutes": 60,
                        "typical_rpe": 8, "last_done": _day(8, 18, 0),
                        "frequency_14d": 1, "status": "fading"}],
            "saturday": [],
            "sunday": [],
        },
        "memory_notes": "Arjun follows an Upper/Lower split, training Mon/Tue/Thu/Fri. "
                        "Currently doing modified sessions — upper body only — due to "
                        "right knee injury from squats 8 days ago. Lower body on hold. "
                        "Typical RPE 7-8. Sessions last 55-70 minutes.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Caffeine Memory --
    counts["CaffeineMemory"] = _insert(db, "CaffeineMemory", [{
        "_id": mem_ids["caffeine"],
        "user_id": user_id,
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "8:00 AM",
            "late_caffeine_threshold": "4:00 PM",
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "morning_caffeine": [
                {"source": "coffee", "usual_time": "8:00 AM",
                 "last_consumed": _day(0, 8, 0), "frequency_14d": 14, "status": "active"},
            ],
            "afternoon_caffeine": [
                {"source": "coffee", "usual_time": "2:00 PM",
                 "last_consumed": _day(1, 14, 0), "frequency_14d": 6, "status": "active"},
            ],
            "evening_caffeine": [],
        },
        "memory_notes": "Arjun has one coffee every morning without fail. "
                        "Sometimes a second coffee in the afternoon (~40% of days). "
                        "Never has caffeine after 4 PM.",
        "created_at": _day(30),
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
                 "typical_timing": "morning", "last_taken": _day(1, 8, 0),
                 "frequency_14d": 13, "status": "active"},
                {"supplement_name": "Whey Protein", "typical_dosage": "30g",
                 "typical_timing": "post_workout", "last_taken": _day(1, 18, 30),
                 "frequency_14d": 8, "status": "active"},
                {"supplement_name": "Multivitamin", "typical_dosage": "1 tablet",
                 "typical_timing": "morning", "last_taken": _day(1, 8, 0),
                 "frequency_14d": 12, "status": "active"},
            ],
            "morning_stack": ["Creatine", "Multivitamin"],
            "pre_workout_stack": [],
            "night_stack": [],
        },
        "memory_notes": "Arjun takes creatine + multivitamin every morning. "
                        "Whey protein after every workout. Consistent adherence.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Alcohol Memory --
    counts["AlcoholMemory"] = _insert(db, "AlcoholMemory", [{
        "_id": mem_ids["alcohol"],
        "user_id": user_id,
        "module": "alcohol",
        "baselines": {
            "drinks_alcohol": True,
            "typical_days": ["friday", "saturday"],
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "typical_session": {
                "drink_types": ["beer"],
                "typical_amount": 2.5,
                "last_consumed": _day(7, 21, 0),
                "frequency_30d": 3,
                "status": "active",
            },
        },
        "memory_notes": "Social drinker. Usually on weekends with friends. "
                        "Prefers beer. 2-3 drinks per session. Last session was "
                        "a friend's birthday 7 days ago (3 beers).",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Energy Memory --
    counts["EnergyMemory"] = _insert(db, "EnergyMemory", [{
        "_id": mem_ids["energy"],
        "user_id": user_id,
        "module": "energy",
        "baselines": {
            "typical_energy_level": 7.0,
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Energy usually 7-8/10. Drops to 3-5 after poor sleep. "
                        "Post-workout energy boost noticed. Afternoon dip around 3 PM.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Mental State Memory --
    counts["MentalStateMemory"] = _insert(db, "MentalStateMemory", [{
        "_id": mem_ids["mental_state"],
        "user_id": user_id,
        "module": "mental_state",
        "baselines": {
            "typical_mood": "content",
            "typical_stress_level": "moderate",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Generally positive mood. Stress comes from work deadlines. "
                        "Injury has caused some frustration — eager to get back to "
                        "full training. Exercise is primary stress relief.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Recovery Memory --
    counts["RecoveryMemory"] = _insert(db, "RecoveryMemory", [{
        "_id": mem_ids["recovery"],
        "user_id": user_id,
        "module": "recovery",
        "baselines": {
            "typical_soreness_duration": 36.0,
            "recovery_by_intensity": {
                "high": {"typical_hours_to_ready": 48, "typical_peak_soreness": 6,
                         "typical_doms_peak_day": 2, "sample_count": 8},
                "moderate": {"typical_hours_to_ready": 24, "typical_peak_soreness": 4,
                             "typical_doms_peak_day": 1, "sample_count": 12},
            },
            "frequent_soreness_areas": ["quads", "shoulders"],
            "last_calculated": _day(1, 2, 0),
        },
        "templates": {
            "post_workout_recovery": {
                "actions": [
                    {"action_type": "stretching", "typical_duration_minutes": 10,
                     "typical_body_areas": ["full body"], "perceived_benefit_avg": 7},
                ],
                "last_done": _day(1, 19, 0),
                "frequency_14d": 6,
                "status": "established",
            },
            "rest_day_routine": {
                "actions": [],
            },
        },
        "memory_notes": "Arjun stretches after most workouts. Has been icing "
                        "right knee since the injury. Recently mentioned trying "
                        "cold showers for recovery.",
        "created_at": _day(30),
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
        "memory_notes": "Current active injury: right knee strain from squats "
                        "(Day 7). Pain has improved from 7/10 to 2/10 over 7 days. "
                        "Modified training to upper body only. Considering returning "
                        "to light lower body work.",
        "created_at": _day(30),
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
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Contextual Memory --
    counts["ContextualMemory"] = _insert(db, "ContextualMemory", [{
        "_id": mem_ids["contextual"],
        "user_id": user_id,
        "module": "contextual",
        "baselines": {
            "work_type": "office",
            "typical_schedule": "9-5",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Works as software engineer. 9-5 office schedule. "
                        "Occasional work deadlines cause stress spikes. "
                        "Had a deadline 5 days ago.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Body Composition Memory --
    counts["BodyCompositionMemory"] = _insert(db, "BodyCompositionMemory", [{
        "_id": mem_ids["body_composition"],
        "user_id": user_id,
        "module": "body_composition",
        "baselines": {
            "current_weight": 78.5,
            "weight_unit": "kg",
            "weight_trend": "stable",
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Weight stable around 78-79 kg. Goal is to reach 80 kg lean. "
                        "Last weigh-in 2 days ago: 78.5 kg.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Hunger Satiety Memory --
    counts["HungerSatietyMemory"] = _insert(db, "HungerSatietyMemory", [{
        "_id": mem_ids["hunger_satiety"],
        "user_id": user_id,
        "module": "hunger_satiety",
        "baselines": {
            "typical_satiety_duration": 4.0,
            "last_calculated": _day(1, 2, 0),
        },
        "memory_notes": "Normal hunger patterns. Gets hungrier on training days. "
                        "No unusual cravings.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # -- Competition Memory --
    counts["CompetitionMemory"] = _insert(db, "CompetitionMemory", [{
        "_id": mem_ids["competition"],
        "user_id": user_id,
        "module": "competition",
        "baselines": {
            "sport": None,
            "competition_frequency": None,
            "last_calculated": None,
        },
        "memory_notes": "No competitive events tracked.",
        "created_at": _day(30),
        "updated_at": _day(1, 2, 0),
    }])

    # Note: No MenstrualCycleMemory — male user, not applicable.

    return counts


# ===================================================================
# Nutrition Events (CalorieEvent)
# ===================================================================


def _seed_nutrition_events(db: Database, user_id: str) -> int:
    docs = []

    # Helper for meal events
    def _meal(day: int, meal_type: str, hour: int, minute: int,
              description: str, calories: int, protein: float,
              conv: str | None = None) -> dict:
        evt = _base_event(user_id, "nutrition", _day(day, hour, minute),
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

    # --- Last 3 days + today (question engine only looks at 3 days) ---
    # But we seed more for baselines consistency

    # Day 14 (yesterday) — normal day, upper body
    docs.append(_meal(1, "breakfast", 8, 30, "3 eggs scrambled with toast and butter", 450, 28, _conv_id(1, "am")))
    docs.append(_meal(1, "lunch", 13, 0, "Rice with chicken curry and raita", 650, 42, _conv_id(1, "am")))
    docs.append(_meal(1, "snack", 16, 0, "Banana and handful of almonds", 200, 6, _conv_id(1, "pm")))
    docs.append(_meal(1, "dinner", 19, 30, "Grilled chicken breast with rice and dal", 600, 48, _conv_id(1, "pm")))

    # Day 13 (2 days ago) — rest day, weigh-in
    docs.append(_meal(2, "breakfast", 9, 0, "Oats with whey protein and banana", 420, 32, _conv_id(2, "am")))
    docs.append(_meal(2, "lunch", 13, 0, "Roti with paneer bhurji", 550, 30, _conv_id(2, "am")))
    docs.append(_meal(2, "dinner", 19, 30, "Chicken breast with salad and rice", 580, 45, _conv_id(2, "pm")))

    # Day 12 (3 days ago) — upper body
    docs.append(_meal(3, "breakfast", 8, 30, "3 eggs and toast", 440, 28, _conv_id(3, "am")))
    docs.append(_meal(3, "lunch", 13, 0, "Rice and chicken curry", 640, 40, _conv_id(3, "am")))
    docs.append(_meal(3, "snack", 16, 0, "Protein bar", 220, 20, _conv_id(3, "pm")))
    docs.append(_meal(3, "dinner", 19, 30, "Paneer with roti and dal", 570, 32, _conv_id(3, "pm")))

    # Day 9 (6 days ago) — poor sleep day, low appetite
    docs.append(_meal(6, "breakfast", 10, 0, "Just toast and tea", 200, 5, _conv_id(6, "am")))
    docs.append(_meal(6, "lunch", 13, 30, "Light dal and rice", 400, 18, _conv_id(6, "am")))
    docs.append(_meal(6, "dinner", 19, 0, "Chicken soup with bread", 450, 30, _conv_id(6, "pm")))

    # Day 8 (7 days ago) — party day, LATE DINNER
    docs.append(_meal(7, "breakfast", 8, 30, "Eggs and toast", 440, 28, _conv_id(7, "am")))
    docs.append(_meal(7, "lunch", 13, 0, "Rice and dal", 500, 22, _conv_id(7, "am")))
    docs.append(_meal(7, "dinner", 23, 0, "Pizza and garlic bread at party", 900, 35, _conv_id(7, "pm")))

    # TODAY (Day 0) — PARTIAL: only breakfast logged in morning call
    docs.append(_meal(0, "breakfast", 8, 30, "3 eggs scrambled with toast", 440, 28, _conv_id(0, "am")))

    return _insert(db, "CalorieEvent", docs)


# ===================================================================
# Sleep Events
# ===================================================================


def _seed_sleep_events(db: Database, user_id: str) -> int:
    docs = []

    def _sleep(day: int, bedtime: str, wake: str, duration: float,
               quality: int, notes: str | None = None) -> dict:
        evt = _base_event(user_id, "sleep", _day(day, 7, 0),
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
            "total_disruptions": 0 if quality >= 6 else 1,
            "nap": False,
            "notes": notes,
        })
        return evt

    # Last 3 days + key earlier days
    docs.append(_sleep(1, "11:00 PM", "6:30 AM", 7.5, 8))  # Yesterday — good
    docs.append(_sleep(2, "11:15 PM", "7:00 AM", 7.75, 7))  # 2 days ago — good
    docs.append(_sleep(3, "11:00 PM", "6:30 AM", 7.5, 8))  # 3 days ago — good
    docs.append(_sleep(4, "11:30 PM", "6:45 AM", 7.25, 7))  # 4 days ago
    docs.append(_sleep(5, "11:00 PM", "6:30 AM", 7.5, 7))  # 5 days ago
    docs.append(_sleep(6, "1:30 AM", "6:30 AM", 5.0, 4,  # 6 days ago — POOR (after party)
                        "Went to bed late after friend's birthday"))
    docs.append(_sleep(7, "11:00 PM", "6:30 AM", 7.5, 7))  # 7 days ago

    # TODAY — logged in morning call
    docs.append(_sleep(0, "11:00 PM", "6:45 AM", 7.75, 8, "Slept well"))

    return _insert(db, "SleepEvent", docs)


# ===================================================================
# Training Events
# ===================================================================


def _seed_training_events(db: Database, user_id: str) -> int:
    docs = []

    def _training(day: int, name: str, training_type: str, duration: int,
                  rpe: int, muscle_groups: list[str],
                  notes: str | None = None) -> dict:
        evt = _base_event(user_id, "training", _day(day, 18, 0),
                          conversation_id=_conv_id(day, "pm"))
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

    # Day 14 (yesterday) — Upper body
    docs.append(_training(1, "Upper Body", "strength", 65, 7,
                          ["chest", "shoulders", "triceps", "back", "biceps"]))
    # Day 12 (3 days ago) — Upper body
    docs.append(_training(3, "Upper Body", "strength", 60, 7,
                          ["chest", "shoulders", "triceps", "back", "biceps"]))
    # Day 11 (4 days ago) — Light cardio (knee rehab)
    docs.append(_training(4, "Light Cardio - Stationary Bike", "cardio", 30, 4,
                          [], "Knee rehab session, kept it light"))
    # Day 10 (5 days ago) — Modified upper (avoided pressing)
    docs.append(_training(5, "Modified Upper Body", "strength", 50, 6,
                          ["back", "biceps", "shoulders"],
                          "Avoided heavy pressing, knee still sore"))
    # Day 7 (8 days ago) — Lower body, INJURY
    docs.append(_training(8, "Lower Body", "strength", 25, 9,
                          ["quads", "hamstrings", "glutes"],
                          "Stopped early - felt sharp knee pain during squats at 100kg"))
    # Day 6 (9 days ago) — Upper body (before injury)
    docs.append(_training(9, "Upper Body", "strength", 65, 7,
                          ["chest", "shoulders", "triceps", "back", "biceps"]))

    return _insert(db, "TrainingEvent", docs)


# ===================================================================
# Caffeine Events
# ===================================================================


def _seed_caffeine_events(db: Database, user_id: str) -> int:
    docs = []

    def _coffee(day: int, hour: int, minute: int = 0) -> dict:
        evt = _base_event(user_id, "caffeine", _day(day, hour, minute),
                          conversation_id=_conv_id(day, "am"))
        evt.update({
            "source": "coffee",
            "drink_name": "filter coffee",
            "caffeine_mg": 120.0,
            "size": "medium",
            "time_consumed": f"{hour}:{minute:02d}",
            "notes": None,
        })
        return evt

    # Every day has morning coffee. Some days have afternoon coffee.
    for day in range(8):  # Last 8 days
        docs.append(_coffee(day, 8, 0))
    # Afternoon coffees on some days
    docs.append(_coffee(1, 14, 0))
    docs.append(_coffee(3, 14, 30))
    docs.append(_coffee(5, 14, 0))

    # TODAY — morning coffee logged
    # (day 0 already included in the loop above)

    return _insert(db, "CaffeineEvent", docs)


# ===================================================================
# Supplement Events
# ===================================================================


def _seed_supplement_events(db: Database, user_id: str) -> int:
    docs = []

    def _supplement(day: int, hour: int, name: str, dosage: str,
                    timing: str) -> dict:
        evt = _base_event(user_id, "supplements", _day(day, hour, 0),
                          conversation_id=_conv_id(day, "am"))
        evt.update({
            "supplements_taken": [
                {"supplement_name": name, "dosage": dosage, "timing": timing, "taken": True},
            ],
            "notes": None,
        })
        return evt

    # Creatine + Multivitamin every morning for last 3 days
    for day in range(1, 4):
        docs.append(_supplement(day, 8, "Creatine", "5g", "morning"))
        docs.append(_supplement(day, 8, "Multivitamin", "1 tablet", "morning"))

    # Whey on training days
    docs.append(_supplement(1, 18, "Whey Protein", "30g", "post_workout"))
    docs.append(_supplement(3, 18, "Whey Protein", "30g", "post_workout"))

    # TODAY — NO supplements logged yet (should trigger gap detection)

    return _insert(db, "SupplementEvent", docs)


# ===================================================================
# Alcohol Events
# ===================================================================


def _seed_alcohol_events(db: Database, user_id: str) -> int:
    docs = []

    # Day 8 (7 days ago) — friend's birthday
    evt = _base_event(user_id, "alcohol", _day(7, 21, 0),
                      conversation_id=_conv_id(7, "pm"))
    evt.update({
        "drinks": [
            {"drink_type": "beer", "drink_name": "Kingfisher", "quantity": 3,
             "size": "pint", "abv_percent": 5.0},
        ],
        "total_standard_drinks": 3.0,
        "duration_hours": 3.0,
        "context": "social",
        "location": "restaurant",
        "intoxication_level": "tipsy",
        "next_day_effects": {
            "hangover": False,
            "hangover_severity": None,
            "sleep_impact": "poor sleep",
            "training_impact": "skipped training",
            "notes": "Late night, poor sleep next day",
        },
        "notes": "Friend's birthday dinner",
    })
    docs.append(evt)

    return _insert(db, "AlcoholEvent", docs)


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

    # Yesterday — good energy
    docs.append(_energy(1, 10, 7, "stable"))
    # 2 days ago — good
    docs.append(_energy(2, 10, 7, "stable"))
    # 3 days ago — good
    docs.append(_energy(3, 10, 8, "rising"))
    # 6 days ago — LOW energy (after poor sleep + alcohol)
    docs.append(_energy(6, 10, 3, "crashed", ["poor_sleep"]))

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

    # 5 days ago — stressed (work deadline + injury frustration)
    docs.append(_mental(5, 5, "stressed", 8, 5, ["work_stress", "health"]))
    # 6 days ago — low (poor sleep, hangover, injury)
    docs.append(_mental(6, 4, "frustrated", 6, 3, ["health", "sleep"]))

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

    # Day 11 (4 days ago) — recovery checkin, knee improving
    docs.append(_checkin(4, 3, 3, 6,
                         [{"body_part": "knee", "severity": 3, "type": "injury",
                           "notes": "Right knee, less painful"}],
                         "Knee is improving, did light bike yesterday"))
    # Day 9 (6 days ago) — post-party, fatigued
    docs.append(_checkin(6, 5, 7, 3,
                         [{"body_part": "knee", "severity": 5, "type": "injury",
                           "notes": "Right knee still sore"}],
                         "Tired after last night, knee still hurts"))

    return _insert(db, "RecoveryCheckin", docs)


def _seed_recovery_action_events(db: Database, user_id: str) -> int:
    docs = []

    def _action(day: int, action_type: str, duration: int,
                areas: list[str], benefit: int) -> dict:
        evt = _base_event(user_id, "recovery", _day(day, 19, 0),
                          conversation_id=_conv_id(day, "pm"))
        evt.update({
            "action_type": action_type,
            "duration_minutes": duration,
            "body_areas": areas,
            "perceived_benefit": benefit,
            "notes": None,
        })
        return evt

    # Stretching after workouts
    docs.append(_action(1, "stretching", 10, ["full body"], 7))
    docs.append(_action(3, "stretching", 10, ["full body"], 7))
    # Ice on knee
    docs.append(_action(7, "ice_bath", 15, ["right knee"], 6))
    docs.append(_action(6, "ice_bath", 15, ["right knee"], 6))
    docs.append(_action(5, "ice_bath", 15, ["right knee"], 7))

    return _insert(db, "RecoveryAction", docs)


# ===================================================================
# Injury Events
# ===================================================================


def _seed_injury_events(db: Database, user_id: str) -> int:
    docs = []

    # Initial injury — Day 7 (8 days ago)
    evt = _base_event(user_id, "injury", _day(8, 18, 30),
                      conversation_id=_conv_id(8, "pm"))
    evt.update({
        "body_part": "knee",
        "side": "right",
        "injury_type": "strain",
        "status": "new",
        "pain_level": 7,
        "how_it_happened": "Sharp pain during heavy squats at 100kg",
        "onset_type": "acute",
        "onset_context": "during_training",
        "triggering_exercise": "Barbell Back Squat",
        "related_event_id": None,
        "diagnosed": False,
        "diagnosis": None,
        "treatment": ["rest", "ice"],
        "training_impact": "limited",
        "affected_exercises": ["squats", "lunges", "leg press"],
        "daily_life_impact": "minor",
        "status_history": [
            {"status": "new", "pain_level": 7, "changed_at": _day(8, 18, 30), "notes": "Initial injury during squats"},
        ],
        "notes": "Felt sharp pain in right knee during 3rd set of squats at 100kg",
    })
    docs.append(evt)

    # Follow-up updates (status changes logged as new events in the timeline)
    for day_offset, pain, status, notes in [
        (7, 6, "active", "Still hurts, resting today. Icing regularly."),
        (6, 5, "active", "Slightly better but can't do lower body."),
        (5, 4, "recovering", "Noticeable improvement. Did modified upper only."),
        (4, 3, "recovering", "Did light bike, knee held up. Pain manageable."),
        (3, 2, "recovering", "Almost normal. Minor discomfort on stairs."),
        (1, 2, "recovering", "Feels good. Considering lower body tomorrow."),
    ]:
        follow = _base_event(user_id, "injury", _day(day_offset, 10, 0),
                             conversation_id=_conv_id(day_offset, "am"))
        follow.update({
            "body_part": "knee",
            "side": "right",
            "injury_type": "strain",
            "status": status,
            "pain_level": pain,
            "onset_type": "acute",
            "onset_context": "during_training",
            "triggering_exercise": "Barbell Back Squat",
            "treatment": ["rest", "ice"],
            "training_impact": "modified" if pain >= 3 else "minor",
            "affected_exercises": ["squats", "lunges", "leg press"],
            "daily_life_impact": "minor" if pain >= 3 else "no_impact",
            "status_history": [
                {"status": "new", "pain_level": 7, "changed_at": _day(8, 18, 30), "notes": "Initial"},
                {"status": status, "pain_level": pain, "changed_at": _day(day_offset, 10, 0), "notes": notes},
            ],
            "notes": notes,
        })
        docs.append(follow)

    return _insert(db, "InjuryEvent", docs)


# ===================================================================
# Contextual Events
# ===================================================================


def _seed_contextual_events(db: Database, user_id: str) -> int:
    docs = []

    # Day 10 (5 days ago) — work stress
    evt = _base_event(user_id, "contextual", _day(5, 10, 0),
                      conversation_id=_conv_id(5, "am"))
    evt.update({
        "context_type": "work_stress",
        "description": "Project deadline this week, long hours",
        "severity_impact": 7,
        "work_data": {
            "stress_level": 7,
            "hours_worked": 10,
            "type": "deadline",
        },
        "impacts": ["stress_level", "training_schedule"],
        "notes": "Deadline crunch, less time for gym",
    })
    docs.append(evt)

    return _insert(db, "ContextualEvent", docs)


# ===================================================================
# Body Composition Events
# ===================================================================


def _seed_body_composition_events(db: Database, user_id: str) -> int:
    docs = []

    # Day 13 (2 days ago) — weigh-in
    evt = _base_event(user_id, "body_composition", _day(2, 7, 30),
                      conversation_id=_conv_id(2, "am"))
    evt.update({
        "weight_kg": 78.5,
        "weight_lbs": None,
        "body_fat_percentage": None,
        "measurement_method": "scale",
        "how_feeling_about_body": "okay",
        "notes": "Morning weight, fasted",
    })
    docs.append(evt)

    return _insert(db, "BodyCompositionEvent", docs)


# ===================================================================
# Hunger/Satiety Events
# ===================================================================


def _seed_hunger_satiety_events(db: Database, user_id: str) -> int:
    docs = []

    # Only a few — Arjun doesn't report hunger often
    # Day 6 (after poor sleep) — unusual hunger pattern
    evt = _base_event(user_id, "hunger_satiety", _day(6, 11, 0),
                      conversation_id=_conv_id(6, "am"))
    evt.update({
        "time_of_day": "morning",
        "hunger_level": 3,
        "satiety_level": None,
        "context": "between_meals",
        "craving": None,
        "hours_since_last_meal": 4.0,
        "notes": "Not very hungry after poor sleep",
    })
    docs.append(evt)

    return _insert(db, "HungerSatietyEvent", docs)


# ===================================================================
# Patterns
# ===================================================================


def _seed_patterns(db: Database, user_id: str) -> int:
    """Seed the Pattern collection — discovered patterns for this user."""
    docs = []

    # Pattern 1: Late dinner → poor sleep (simple_direct)
    docs.append({
        "user_id": user_id,
        "pattern_id": "late_dinner_poor_sleep",
        "pattern_type": "simple_direct",
        "pattern_name": "Late Dinner → Poor Sleep",
        "pattern_description": (
            "When Arjun eats dinner after 9 PM, he tends to sleep poorly that night — "
            "shorter duration and lower quality."
        ),
        "modules_involved": ["nutrition", "sleep"],
        "confidence": "emerging",
        "state": "active",
        "statistics": {
            "times_detected": 2,
            "times_confirmed": 2,
            "times_broken": 0,
            "first_detected": _day(6),
            "last_detected": _day(6),
            "average_duration_days": 1,
            "confirmation_rate": 1.0,
        },
        "simple_direct_data": {
            "trigger_module": "nutrition",
            "trigger_condition": "Dinner logged after 9:00 PM",
            "outcome_module": "sleep",
            "expected_outcome": "Sleep quality drops below 5/10, duration under 6 hours",
            "typical_delay": "same night",
            "strength": "moderate",
        },
        "warning_text": "Heads up — eating this late might affect your sleep tonight.",
        "suggestion_text": "Try to have dinner before 9 PM for better sleep.",
        "encouragement_text": None,
        "insight_text": "Your last 2 late dinners both led to poor sleep (under 6 hours).",
        "when_to_surface": {
            "timing": "trigger_detected",
            "channel": "voice_call",
            "frequency": "every_occurrence",
            "minimum_confidence": "emerging",
        },
        "intervention_type": "warning",
        "impact_level": "medium",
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
        "relevance_score": 75.0,
        "priority_rank": 1,
        "related_patterns": [],
        "supporting_evidence": [
            {"date": _day(7), "description": "Late dinner at 11 PM → 5h sleep, quality 4/10",
             "event_ids": []},
        ],
        "discovered_at": _day(6),
        "last_validated": _day(6),
        "discovery_job_id": "discovery_job_test_001",
        "created_at": _day(6),
        "updated_at": _day(6),
    })

    return _insert(db, "Pattern", docs)


def _seed_active_patterns(db: Database, user_id: str) -> int:
    """Seed UserActivePatterns — currently active pattern instances."""
    docs = []

    # The late_dinner_poor_sleep pattern is in monitoring phase
    # No trigger today (dinner hasn't happened yet)
    docs.append({
        "user_id": user_id,
        "pattern_id": "late_dinner_poor_sleep",
        "instance_id": "instance_late_dinner_001",
        "triggered_at": None,  # Not triggered yet today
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
                "notes": "Monitoring for late dinner trigger",
            },
        ],
        "surfacing_history": [],
        "created_at": _day(0, 0, 0),
        "updated_at": _day(0, 0, 0),
    })

    return _insert(db, "UserActivePatterns", docs)


# ===================================================================
# Conversations (including today's morning call)
# ===================================================================


def _seed_conversations(db: Database, user_id: str) -> int:
    """Seed conversation history.

    The question engine checks today's conversations to know:
    - What questions were already asked today
    - What topics were discussed
    - What modules the user declined
    - Call sequence (1st, 2nd, etc.)
    """
    docs = []

    # TODAY'S morning conversation (completed) — this is the key one
    # The question engine will see this and know it's the 2nd call of the day
    today_am = {
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "standard",
        "started_at": _day(0, 10, 0),
        "ended_at": _day(0, 10, 15),
        "duration_minutes": 15.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {
            "full_text": (
                "AI: Good morning Arjun! How did you sleep?\n"
                "User: Slept pretty well, about 7 and a half hours.\n"
                "AI: Nice. What did you have for breakfast?\n"
                "User: Eggs and toast, the usual. Also had my morning coffee.\n"
                "AI: Got it. How's the knee feeling today?\n"
                "User: It's good actually, barely feel it. I was thinking about "
                "trying some light lower body stuff today.\n"
                "AI: That's great progress. Did you take your supplements?\n"
                "User: Oh not yet, I'll take them in a bit.\n"
                "AI: Cool. Anything else?\n"
                "User: Nah that's it, talk later.\n"
            ),
            "speech_chunks": [],
            "total_chunks": 10,
            "total_audio_seconds": 120.0,
        },
        "pre_conversation_context": {
            "questions_generated": [
                {"question_text": "How did you sleep?", "priority": 1, "related_module": "sleep",
                 "was_asked": True, "user_answered": True},
                {"question_text": "What did you have for breakfast?", "priority": 2, "related_module": "nutrition",
                 "was_asked": True, "user_answered": True},
                {"question_text": "How's your knee today?", "priority": 3, "related_module": "injury",
                 "was_asked": True, "user_answered": True},
                {"question_text": "Did you take your supplements?", "priority": 4, "related_module": "supplements",
                 "was_asked": True, "user_answered": True},
                {"question_text": "Any caffeine yet?", "priority": 5, "related_module": "caffeine",
                 "was_asked": False, "user_answered": True},
            ],
            "conversation_opener": "Good morning Arjun!",
            "tone_guidance": "casual, friendly",
            "topics_to_avoid": [],
            "active_pattern_ids": ["late_dinner_poor_sleep"],
            "on_the_fly_insights": [],
        },
        "post_conversation": {},
        "metrics": {
            "user_messages_count": 5,
            "ai_messages_count": 5,
            "questions_asked": 4,
            "questions_answered": 5,
            "topics_discussed": ["sleep", "nutrition", "caffeine", "injury", "supplements"],
            "user_initiated_topics": ["injury", "training"],
            "denied_modules": [],
        },
        "created_at": _day(0, 10, 0),
        "updated_at": _day(0, 10, 15),
    }
    docs.append(today_am)

    # Yesterday's conversations (for context)
    docs.append({
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "standard",
        "started_at": _day(1, 10, 0),
        "ended_at": _day(1, 10, 12),
        "duration_minutes": 12.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {"full_text": "", "speech_chunks": [], "total_chunks": 8},
        "pre_conversation_context": {
            "questions_generated": [],
            "conversation_opener": "Hey Arjun!",
        },
        "metrics": {
            "user_messages_count": 4,
            "ai_messages_count": 4,
            "questions_asked": 3,
            "questions_answered": 3,
            "topics_discussed": ["sleep", "nutrition", "training", "injury"],
            "user_initiated_topics": [],
            "denied_modules": [],
        },
        "created_at": _day(1, 10, 0),
        "updated_at": _day(1, 10, 12),
    })
    docs.append({
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "standard",
        "started_at": _day(1, 19, 0),
        "ended_at": _day(1, 19, 8),
        "duration_minutes": 8.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {"full_text": "", "speech_chunks": [], "total_chunks": 6},
        "pre_conversation_context": {
            "questions_generated": [],
        },
        "metrics": {
            "user_messages_count": 3,
            "ai_messages_count": 3,
            "questions_asked": 2,
            "questions_answered": 2,
            "topics_discussed": ["nutrition", "training", "recovery"],
            "user_initiated_topics": ["cold showers"],
            "denied_modules": [],
        },
        "created_at": _day(1, 19, 0),
        "updated_at": _day(1, 19, 8),
    })

    return _insert(db, "Conversation", docs)
