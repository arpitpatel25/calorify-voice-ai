"""
Seed script — creates a triathlete test user with realistic data.

Usage:
    STAGE=dev python -m calorify.voice.tests.interactive.seed_triathlete

Creates (or resets) a test user "tri_test_user_001" with:
- VoiceAIMemory (completed onboarding, triathlon goals)
- Module memories (training, nutrition, sleep, recovery, energy, mental_state, caffeine)
- 14 days of recent events (swim/bike/run sessions, meals, sleep, recovery)
- 2 active patterns
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Optional

from bson import ObjectId
from pymongo.database import Database

TEST_USER_ID = "tri_test_user_001"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Module-level reference time — set by seed_triathlete() to match simulated time
_REFERENCE_TIME: datetime = datetime.now(timezone.utc)


def _utc_now() -> datetime:
    return _REFERENCE_TIME


def _days_ago(n: int, hour: int = 12, minute: int = 0) -> datetime:
    base = _REFERENCE_TIME.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return base - timedelta(days=n)


def _base_event(module: str, event_date: datetime, logged_via: str = "manual") -> dict:
    now = _utc_now()
    return {
        "user_id": TEST_USER_ID,
        "module": module,
        "event_date": event_date,
        "timestamp": event_date,
        "logged_via": logged_via,
        "conversation_id": None,
        "deleted": False,
        "processed": False,
        "created_at": now,
        "updated_at": now,
    }


def _base_memory(module: str) -> dict:
    now = _utc_now()
    return {
        "user_id": TEST_USER_ID,
        "module": module,
        "baselines": {},
        "templates": {},
        "memory_notes": "",
        "metadata": {
            "created_at": now,
            "last_updated": now,
            "last_updated_by": "system",
        },
    }


# ---------------------------------------------------------------------------
# VoiceAIMemory
# ---------------------------------------------------------------------------

def _voice_ai_memory() -> dict:
    now = _utc_now()
    return {
        "user_id": TEST_USER_ID,
        "user_profile": {
            "gender": "male",
            "age": 32,
            "location": "Mumbai, India",
            "timezone": "Asia/Kolkata",
            "occupation": "Software Engineer",
        },
        "preferences": {
            "dietary": {
                "type": "omnivore",
                "restrictions": [],
                "food_preferences": ["high protein", "complex carbs"],
                "eating_style": "structured",
            },
            "training": {
                "training_modality": ["swimming", "cycling", "running", "strength"],
                "environment": "mixed",
                "training_partner": None,
            },
            "lifestyle": {
                "workout_timing_preference": "morning",
                "sleep_routine_preference": ["no screens after 10pm"],
                "typical_schedule": "9_to_5",
            },
            "alcohol": {
                "drinks_alcohol": True,
                "preferred_drinks": ["beer"],
                "typical_frequency": "rarely",
                "typical_amount": "1-2 beers on weekends",
            },
            "contextual": {
                "work_type": "office",
                "stress_management_methods": ["running", "meditation"],
            },
            "communication": {
                "preferred_name": "Arpit",
                "tone_preference": "casual",
                "detail_level": "moderate",
                "asks_follow_up_questions": True,
            },
        },
        "goals": {
            "primary_goal": "improve_performance",
            "specific_goals": [
                {
                    "goal_id": "g_1",
                    "module": "training",
                    "goal_description": "Complete Olympic-distance triathlon in under 2:30",
                    "target_value": 150.0,
                    "target_date": _days_ago(-90),  # 90 days from now
                    "status": "active",
                    "created_at": _days_ago(30),
                },
                {
                    "goal_id": "g_2",
                    "module": "training",
                    "goal_description": "Run a sub-22 min 5K",
                    "target_value": 22.0,
                    "target_date": _days_ago(-60),
                    "status": "active",
                    "created_at": _days_ago(30),
                },
            ],
            "current_focus": ["race preparation", "building run endurance", "open water swimming"],
        },
        "recent_mentions": [
            {
                "mention_id": "m_1",
                "mention": "Left knee feels a bit tight after long runs",
                "category": "injury_update",
                "related_module": "injury",
                "actionable": True,
                "extracted_info": {},
                "first_mentioned": _days_ago(5),
                "last_mentioned": _days_ago(2),
                "mention_count": 2,
                "expires_at": None,
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
            {
                "mention_id": "m_2",
                "mention": "Trying to increase protein intake to 150g daily",
                "category": "experiment",
                "related_module": "nutrition",
                "actionable": True,
                "extracted_info": {"new_value": "150g protein"},
                "first_mentioned": _days_ago(7),
                "last_mentioned": _days_ago(3),
                "mention_count": 3,
                "expires_at": None,
                "status": "active",
                "converted_to_preference": False,
                "converted_date": None,
                "last_validated": None,
            },
        ],
        "module_memory": {},  # Will be populated with ObjectIds after creating memories
        "onboarding": {
            "completed": True,
            "completed_at": _days_ago(60),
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
            "created_at": _days_ago(60),
            "last_updated": _utc_now(),
            "last_conversation": _days_ago(1),
            "last_pattern_detection_run": _days_ago(1),
            "last_memory_update_run": _days_ago(1),
            "memory_version": 1,
            "total_conversations": 15,
            "total_events_logged": 120,
        },
    }


# ---------------------------------------------------------------------------
# Module Memories
# ---------------------------------------------------------------------------

def _training_memory() -> dict:
    mem = _base_memory("training")
    mem["templates"] = {
        "usual_split": "triathlon_block",
        "monday": [{"name": "Morning Swim", "training_type": "cardio", "muscle_groups": ["full_body"], "exercises": [], "typical_time_of_day": "06:00", "typical_duration_minutes": 60, "typical_rpe": 6.0, "status": "established"}],
        "tuesday": [{"name": "Bike Intervals", "training_type": "cardio", "muscle_groups": ["legs"], "exercises": [], "typical_time_of_day": "06:00", "typical_duration_minutes": 75, "typical_rpe": 7.0, "status": "established"}],
        "wednesday": [{"name": "Easy Run + Strength", "training_type": "cardio", "muscle_groups": ["legs", "core"], "exercises": [], "typical_time_of_day": "06:30", "typical_duration_minutes": 50, "typical_rpe": 5.0, "status": "established"}],
        "thursday": [{"name": "Swim Drills", "training_type": "cardio", "muscle_groups": ["full_body"], "exercises": [], "typical_time_of_day": "06:00", "typical_duration_minutes": 45, "typical_rpe": 5.5, "status": "established"}],
        "friday": [{"name": "Tempo Run", "training_type": "cardio", "muscle_groups": ["legs"], "exercises": [], "typical_time_of_day": "06:00", "typical_duration_minutes": 45, "typical_rpe": 7.5, "status": "established"}],
        "saturday": [{"name": "Long Bike", "training_type": "cardio", "muscle_groups": ["legs"], "exercises": [], "typical_time_of_day": "07:00", "typical_duration_minutes": 120, "typical_rpe": 6.5, "status": "established"}],
        "sunday": [{"name": "Long Run", "training_type": "cardio", "muscle_groups": ["legs"], "exercises": [], "typical_time_of_day": "07:00", "typical_duration_minutes": 75, "typical_rpe": 6.0, "status": "established"}],
    }
    mem["memory_notes"] = "Triathlete preparing for Olympic-distance race. Training 6-7 days/week. Swim is weakest discipline. Brick workouts on weekends."
    return mem


def _nutrition_memory() -> dict:
    mem = _base_memory("nutrition")
    mem["baselines"] = {
        "meal_timing": {
            "breakfast_usual": "07:30",
            "lunch_usual": "13:00",
            "dinner_usual": "20:00",
            "late_dinner_threshold": "21:30",
        },
        "last_calculated": _days_ago(1),
    }
    mem["templates"] = {
        "usual_breakfast": {"items": [{"food_name": "Oats with banana and whey protein", "typical_quantity": "1 bowl", "typical_calories": 450}], "frequency_14d": 10, "status": "established"},
        "usual_pre_workout": {"items": [{"food_name": "Banana + coffee", "typical_quantity": "1 each", "typical_calories": 150}], "timing_before_workout": "30-45 min", "frequency_14d": 12, "status": "established"},
        "usual_post_workout": {"items": [{"food_name": "Protein shake with milk", "typical_quantity": "1 shake", "typical_calories": 300}], "frequency_14d": 10, "status": "established"},
    }
    mem["memory_notes"] = "Targeting 2800-3000 cal/day during heavy training blocks. Protein goal 150g. Carb-loads before long sessions."
    return mem


def _sleep_memory() -> dict:
    mem = _base_memory("sleep")
    mem["baselines"] = {
        "bedtime_usual": "22:30",
        "duration_usual": 7.5,
        "naps_frequently": False,
        "last_calculated": _days_ago(1),
    }
    mem["memory_notes"] = "Prioritizes sleep for recovery. Aims for 7.5-8h. Early morning training means early bedtime."
    return mem


def _recovery_memory() -> dict:
    mem = _base_memory("recovery")
    mem["baselines"] = {
        "typical_soreness_duration": 36.0,
        "recovery_by_intensity": {
            "high": {"typical_hours_to_ready": 48.0, "typical_peak_soreness": 6.0, "typical_doms_peak_day": 2, "sample_count": 8},
            "moderate": {"typical_hours_to_ready": 24.0, "typical_peak_soreness": 4.0, "typical_doms_peak_day": 1, "sample_count": 15},
            "low": {"typical_hours_to_ready": 12.0, "typical_peak_soreness": 2.0, "sample_count": 10},
        },
        "frequent_soreness_areas": ["legs", "shoulders"],
        "last_calculated": _days_ago(1),
    }
    mem["templates"] = {
        "post_workout_recovery": {"actions": [{"action_type": "foam_rolling", "typical_duration_minutes": 10, "typical_body_areas": ["legs", "back"]}, {"action_type": "stretching", "typical_duration_minutes": 10, "typical_body_areas": ["legs", "shoulders"]}], "frequency_14d": 8, "status": "established"},
    }
    mem["memory_notes"] = "Responds well to foam rolling. Left knee needs extra attention after long runs."
    return mem


def _energy_memory() -> dict:
    mem = _base_memory("energy")
    mem["baselines"] = {"typical_energy_level": 7.0, "last_calculated": _days_ago(1)}
    mem["memory_notes"] = "Energy dips in afternoon around 3pm. Pre-workout caffeine helps."
    return mem


def _mental_state_memory() -> dict:
    mem = _base_memory("mental_state")
    mem["baselines"] = {"typical_mood": "motivated", "typical_stress_level": "moderate", "last_calculated": _days_ago(1)}
    mem["memory_notes"] = "Generally positive. Work deadlines can spike stress. Training is a stress relief."
    return mem


def _caffeine_memory() -> dict:
    mem = _base_memory("caffeine")
    mem["baselines"] = {"typical_first_caffeine": "05:45", "late_caffeine_threshold": "14:00", "last_calculated": _days_ago(1)}
    mem["templates"] = {
        "morning_caffeine": [{"source": "coffee", "usual_time": "05:45", "frequency_14d": 14, "status": "active"}],
    }
    mem["memory_notes"] = "One coffee pre-workout every morning. Avoids caffeine after 2pm."
    return mem


def _illness_memory() -> dict:
    mem = _base_memory("illness")
    mem["baselines"] = {"illness_frequency": "rarely", "typical_recovery_timeline": 5, "last_calculated": _days_ago(30)}
    return mem


# ---------------------------------------------------------------------------
# Recent Events (last 14 days)
# ---------------------------------------------------------------------------

def _training_events() -> list[dict]:
    events = []
    # Swim sessions (Mon, Thu)
    for day_offset in [1, 4, 8, 11]:
        e = _base_event("training", _days_ago(day_offset, hour=6, minute=0))
        activity = "swimming"
        distance = 2.0 if day_offset % 4 == 0 else 1.5
        e.update({
            "training_type": "cardio",
            "training_name": "Morning Swim",
            "duration_minutes": 60 if distance >= 2.0 else 45,
            "rpe": 6,
            "performance_quality": "good",
            "feel": {"energy": 7, "focus": 7, "strength": "normal", "soreness_areas": [], "notes": None},
            "cardio_data": {
                "segments": [{"activity": activity, "distance_km": distance, "duration_seconds": int(distance * 1800), "avg_heart_rate": 145, "rpe": 6}],
                "total_distance_km": distance,
                "total_duration_seconds": int(distance * 1800),
                "avg_heart_rate": 145,
            },
        })
        events.append(e)

    # Bike sessions (Tue, Sat)
    for day_offset in [2, 6, 9, 13]:
        e = _base_event("training", _days_ago(day_offset, hour=6, minute=0))
        is_long = day_offset % 7 > 4
        distance = 60.0 if is_long else 35.0
        e.update({
            "training_type": "cardio",
            "training_name": "Long Bike" if is_long else "Bike Intervals",
            "duration_minutes": 120 if is_long else 75,
            "rpe": 7,
            "performance_quality": "good",
            "feel": {"energy": 7, "focus": 8, "strength": "normal", "soreness_areas": ["legs"], "notes": None},
            "cardio_data": {
                "segments": [{"activity": "cycling", "distance_km": distance, "duration_seconds": int(distance * 120), "avg_heart_rate": 155, "rpe": 7}],
                "total_distance_km": distance,
                "avg_heart_rate": 155,
            },
        })
        events.append(e)

    # Run sessions (Wed, Fri, Sun) — starts from yesterday, nothing today
    for day_offset in [1, 3, 5, 7, 10, 12]:
        e = _base_event("training", _days_ago(day_offset, hour=6, minute=30))
        is_long = day_offset % 7 == 0
        is_tempo = day_offset % 7 == 5
        distance = 15.0 if is_long else (8.0 if is_tempo else 6.0)
        name = "Long Run" if is_long else ("Tempo Run" if is_tempo else "Easy Run")
        rpe = 7 if is_tempo else (6 if is_long else 5)
        e.update({
            "training_type": "cardio",
            "training_name": name,
            "duration_minutes": int(distance * 6),
            "rpe": rpe,
            "performance_quality": "good" if rpe <= 6 else "great",
            "feel": {"energy": 7, "focus": 7, "strength": "normal", "soreness_areas": ["legs"] if is_long else [], "notes": "Left knee slight tightness" if is_long else None},
            "cardio_data": {
                "segments": [{"activity": "running", "distance_km": distance, "pace_per_km": "5:30" if is_tempo else "6:00", "avg_heart_rate": 165 if is_tempo else 145, "rpe": rpe}],
                "total_distance_km": distance,
                "avg_heart_rate": 165 if is_tempo else 145,
            },
        })
        events.append(e)

    return events


def _nutrition_events() -> list[dict]:
    events = []
    for day_offset in range(1, 8):  # Last 7 days of meals, nothing today
        # Breakfast
        e = _base_event("nutrition", _days_ago(day_offset, hour=7, minute=30))
        e.update({
            "meal_type": "breakfast",
            "meal_time": "07:30",
            "meal_description": "Oats with banana, whey protein, and honey",
            "foods": [
                {"food_name": "Oats", "quantity": "80g", "calories": 300, "protein_g": 10, "carbs_g": 50, "fat_g": 6},
                {"food_name": "Banana", "quantity": "1 medium", "calories": 100, "protein_g": 1, "carbs_g": 27, "fat_g": 0},
                {"food_name": "Whey protein", "quantity": "1 scoop", "calories": 120, "protein_g": 25, "carbs_g": 3, "fat_g": 1},
            ],
            "total_calories": 520,
            "total_protein_g": 36,
            "total_carbs_g": 80,
            "total_fat_g": 7,
            "hunger_before": 7,
            "satiety_after": 8,
        })
        events.append(e)

        # Lunch
        e = _base_event("nutrition", _days_ago(day_offset, hour=13, minute=0))
        e.update({
            "meal_type": "lunch",
            "meal_time": "13:00",
            "meal_description": "Chicken rice bowl with veggies",
            "foods": [
                {"food_name": "Chicken breast", "quantity": "200g", "calories": 330, "protein_g": 62, "carbs_g": 0, "fat_g": 7},
                {"food_name": "Brown rice", "quantity": "1 cup cooked", "calories": 215, "protein_g": 5, "carbs_g": 45, "fat_g": 2},
                {"food_name": "Mixed vegetables", "quantity": "1 cup", "calories": 80, "protein_g": 3, "carbs_g": 15, "fat_g": 1},
            ],
            "total_calories": 625,
            "total_protein_g": 70,
            "total_carbs_g": 60,
            "total_fat_g": 10,
        })
        events.append(e)

        # Dinner
        e = _base_event("nutrition", _days_ago(day_offset, hour=20, minute=0))
        e.update({
            "meal_type": "dinner",
            "meal_time": "20:00",
            "meal_description": "Dal, roti, paneer sabzi",
            "foods": [
                {"food_name": "Dal", "quantity": "1 bowl", "calories": 200, "protein_g": 12, "carbs_g": 30, "fat_g": 4},
                {"food_name": "Roti", "quantity": "2 pieces", "calories": 200, "protein_g": 6, "carbs_g": 40, "fat_g": 2},
                {"food_name": "Paneer sabzi", "quantity": "1 serving", "calories": 300, "protein_g": 18, "carbs_g": 10, "fat_g": 20},
            ],
            "total_calories": 700,
            "total_protein_g": 36,
            "total_carbs_g": 80,
            "total_fat_g": 26,
        })
        events.append(e)

    return events


def _sleep_events() -> list[dict]:
    events = []
    for day_offset in range(1, 11):  # Nothing today
        e = _base_event("sleep", _days_ago(day_offset, hour=6, minute=0))
        quality = 8 if day_offset % 3 != 0 else 6
        duration = 7.5 if quality >= 7 else 6.5
        e.update({
            "bedtime": "22:30" if quality >= 7 else "23:15",
            "wake_time": "05:45",
            "duration_hours": duration,
            "time_to_fall_asleep_minutes": 10 if quality >= 7 else 25,
            "sleep_quality": quality,
            "restfulness": "rested" if quality >= 7 else "tired",
            "disruptions": [] if quality >= 7 else [{"type": "woke_up", "time": "03:00", "duration_minutes": 15}],
            "total_disruptions": 0 if quality >= 7 else 1,
            "environment": {"room_temperature": "comfortable", "darkness": "very_dark", "noise_level": "quiet"},
        })
        events.append(e)
    return events


def _recovery_events() -> list[dict]:
    events = []
    # Recovery check-ins every other day — nothing today
    for day_offset in [1, 2, 4, 6, 8, 10, 12]:
        e = _base_event("recovery", _days_ago(day_offset, hour=7, minute=0))
        soreness = 5 if day_offset % 4 == 0 else 3
        e.update({
            "overall_soreness": soreness,
            "overall_fatigue": soreness + 1,
            "readiness_to_train": 10 - soreness,
            "soreness_areas": [
                {"body_part": "legs", "severity": soreness, "type": "doms"},
            ] + ([{"body_part": "shoulders", "severity": 3, "type": "tightness"}] if day_offset % 3 == 0 else []),
            "hours_since_last_training": 20.0,
        })
        events.append(e)

    # Recovery actions
    for day_offset in [1, 3, 5, 7, 9]:
        e = _base_event("recovery", _days_ago(day_offset, hour=19, minute=0))
        e.update({
            "action_type": "foam_rolling",
            "duration_minutes": 15,
            "body_areas": ["legs", "back"],
            "perceived_benefit": 7,
        })
        events.append(e)

    return events


def _energy_events() -> list[dict]:
    events = []
    for day_offset in range(1, 8):  # Nothing today
        e = _base_event("energy", _days_ago(day_offset, hour=15, minute=0))
        e.update({
            "time_of_day": "afternoon",
            "energy_level": 6 if day_offset % 3 == 0 else 7,
            "trend": "stable" if day_offset % 3 != 0 else "declining",
            "contributing_factors": ["exercise"] if day_offset % 3 != 0 else ["poor_sleep", "stress"],
        })
        events.append(e)
    return events


def _mental_state_events() -> list[dict]:
    events = []
    for day_offset in [1, 3, 5, 7, 10]:  # Nothing today
        e = _base_event("mental_state", _days_ago(day_offset, hour=20, minute=0))
        stressed = day_offset in [3, 7]
        e.update({
            "mood": 6 if stressed else 8,
            "mood_description": "stressed" if stressed else "motivated",
            "stress_level": 7 if stressed else 3,
            "motivation_level": 6 if stressed else 8,
            "contributing_factors": ["work_stress"] if stressed else ["training"],
        })
        events.append(e)
    return events


def _caffeine_events() -> list[dict]:
    events = []
    for day_offset in range(1, 8):  # Nothing today
        e = _base_event("caffeine", _days_ago(day_offset, hour=5, minute=45))
        e.update({
            "source": "coffee",
            "drink_name": "Black coffee",
            "caffeine_mg": 95.0,
            "size": "medium",
            "time_consumed": "05:45",
            "energy_boost": 7,
            "jitters": False,
            "crash_later": False,
        })
        events.append(e)
    return events


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

def _patterns() -> list[dict]:
    now = _utc_now()
    return [
        {
            "user_id": TEST_USER_ID,
            "pattern_id": "late_bed_poor_sleep_001",
            "pattern_type": "simple_direct",
            "pattern_name": "Late bedtime → poor sleep quality",
            "pattern_description": "When bedtime is after 23:00, sleep quality drops to 6 or below and next-day energy is lower.",
            "modules_involved": ["sleep", "energy"],
            "confidence": "confirmed",
            "state": "active",
            "statistics": {
                "times_detected": 8,
                "times_confirmed": 6,
                "times_broken": 2,
                "first_detected": _days_ago(45),
                "last_detected": _days_ago(3),
                "confirmation_rate": 0.75,
            },
            "simple_direct_data": {
                "trigger_module": "sleep",
                "trigger_condition": "bedtime after 23:00",
                "outcome_module": "energy",
                "expected_outcome": "energy_level drops below 6",
                "typical_delay": "next_day",
                "strength": "moderate",
            },
            "warning_text": "Late bedtime detected — your energy tends to dip the next day when you sleep past 11pm.",
            "suggestion_text": "Try to be in bed by 10:30pm tonight for better energy tomorrow.",
            "intervention_type": "warning",
            "impact_level": "medium",
            "actionability": "highly_actionable",
            "when_to_surface": {"timing": "trigger_detected", "channel": "voice_call", "frequency": "every_occurrence", "minimum_confidence": "confirmed"},
            "user_interaction": {"times_surfaced": 3, "user_reactions": [], "user_found_helpful": True},
            "relevance_score": 72.0,
            "related_patterns": [],
            "supporting_evidence": [],
            "invalidation": {"invalidated": False},
            "discovered_at": _days_ago(45),
            "last_validated": _days_ago(3),
            "discovery_job_id": "nightly_001",
            "created_at": _days_ago(45),
            "updated_at": now,
        },
        {
            "user_id": TEST_USER_ID,
            "pattern_id": "long_run_knee_tightness_001",
            "pattern_type": "simple_direct",
            "pattern_name": "Long runs → left knee tightness",
            "pattern_description": "After runs over 12km, left knee tightness reported in recovery check-in the next day.",
            "modules_involved": ["training", "recovery"],
            "confidence": "emerging",
            "state": "active",
            "statistics": {
                "times_detected": 4,
                "times_confirmed": 3,
                "times_broken": 1,
                "first_detected": _days_ago(21),
                "last_detected": _days_ago(1),
                "confirmation_rate": 0.75,
            },
            "simple_direct_data": {
                "trigger_module": "training",
                "trigger_condition": "run distance > 12km",
                "outcome_module": "recovery",
                "expected_outcome": "knee tightness or soreness reported",
                "typical_delay": "next_day",
                "strength": "moderate",
            },
            "warning_text": "Your left knee tends to get tight after long runs. Consider extra stretching.",
            "suggestion_text": "Foam roll your IT band and quads after today's long run.",
            "intervention_type": "suggestion",
            "impact_level": "high",
            "actionability": "highly_actionable",
            "when_to_surface": {"timing": "trigger_detected", "channel": "voice_call", "frequency": "every_occurrence", "minimum_confidence": "emerging"},
            "user_interaction": {"times_surfaced": 2, "user_reactions": [], "user_found_helpful": None},
            "relevance_score": 80.0,
            "related_patterns": [],
            "supporting_evidence": [],
            "invalidation": {"invalidated": False},
            "discovered_at": _days_ago(21),
            "last_validated": _days_ago(1),
            "discovery_job_id": "nightly_002",
            "created_at": _days_ago(21),
            "updated_at": now,
        },
    ]


# ---------------------------------------------------------------------------
# Routines
# ---------------------------------------------------------------------------

def _routines() -> list[dict]:
    """Build routine documents for the test user."""
    now = _utc_now()

    push_day_a = {
        "user_id": TEST_USER_ID,
        "name": "Push Day A",
        "description": "Chest-focused push day with tricep superset",
        "tags": ["push", "chest", "strength"],
        "blocks": [
            {
                "name": "Warm-up",
                "order": 0,
                "steps": [
                    {
                        "step_id": "wu-1",
                        "exercise_name": "Treadmill Walk",
                        "order": 0,
                        "duration": "5 min",
                        "intensity": "easy",
                    },
                    {
                        "step_id": "wu-2",
                        "exercise_name": "Band Pull-Aparts",
                        "order": 1,
                        "sets": 2,
                        "reps": "15",
                        "notes": "Shoulder activation",
                    },
                ],
            },
            {
                "name": "Main",
                "order": 1,
                "steps": [
                    {
                        "step_id": "main-1",
                        "exercise_name": "Bench Press",
                        "order": 0,
                        "sets": 4,
                        "reps": "8",
                        "weight": "80kg",
                        "rest_between_sets": "90s",
                        "rest_after_exercise": "2 min",
                    },
                    {
                        "step_id": "main-2",
                        "exercise_name": "Incline Dumbbell Press",
                        "order": 1,
                        "sets": 3,
                        "reps": "10",
                        "weight": "30kg",
                        "rest_between_sets": "60s",
                        "rest_after_exercise": "90s",
                    },
                    {
                        "step_id": "main-3",
                        "exercise_name": "Cable Flies",
                        "order": 2,
                        "sets": 3,
                        "reps": "12",
                        "rest_between_sets": "0s",
                        "superset_group": "A",
                    },
                    {
                        "step_id": "main-4",
                        "exercise_name": "Tricep Pushdowns",
                        "order": 3,
                        "sets": 3,
                        "reps": "15",
                        "rest_between_sets": "0s",
                        "rest_after_exercise": "60s",
                        "superset_group": "A",
                    },
                ],
            },
            {
                "name": "Cooldown",
                "order": 2,
                "steps": [
                    {
                        "step_id": "cd-1",
                        "exercise_name": "Chest Stretch",
                        "order": 0,
                        "duration": "3 min",
                        "notes": "Hold each side 30s",
                    },
                ],
            },
        ],
        "times_completed": 0,
        "last_used_at": None,
        "is_archived": False,
        "created_at": now,
        "updated_at": now,
    }

    tuesday_swim = {
        "user_id": TEST_USER_ID,
        "name": "Tuesday Endurance Swim",
        "description": "Endurance-focused swim session with sprint and pull sets",
        "tags": ["swimming", "endurance", "tuesday"],
        "blocks": [
            {
                "name": "Warm-up",
                "order": 0,
                "steps": [
                    {
                        "step_id": "wu-1",
                        "exercise_name": "Easy Freestyle",
                        "order": 0,
                        "distance": "400m",
                        "intensity": "easy",
                    },
                ],
            },
            {
                "name": "Main Set",
                "order": 1,
                "steps": [
                    {
                        "step_id": "main-1",
                        "exercise_name": "Sprint Freestyle",
                        "order": 0,
                        "sets": 8,
                        "distance": "50m",
                        "pace": "0:38",
                        "rest_between_sets": "20s",
                    },
                    {
                        "step_id": "main-2",
                        "exercise_name": "Pull with Paddles",
                        "order": 1,
                        "sets": 4,
                        "distance": "100m",
                        "pace": "1:30",
                        "rest_between_sets": "15s",
                    },
                    {
                        "step_id": "main-3",
                        "exercise_name": "IM",
                        "order": 2,
                        "sets": 4,
                        "distance": "200m",
                        "rest_between_sets": "30s",
                    },
                ],
            },
            {
                "name": "Cooldown",
                "order": 2,
                "steps": [
                    {
                        "step_id": "cd-1",
                        "exercise_name": "Easy Backstroke",
                        "order": 0,
                        "distance": "200m",
                        "intensity": "easy",
                    },
                ],
            },
        ],
        "times_completed": 0,
        "last_used_at": None,
        "is_archived": False,
        "created_at": now,
        "updated_at": now,
    }

    return [push_day_a, tuesday_swim]


# ---------------------------------------------------------------------------
# Main seed function
# ---------------------------------------------------------------------------

def seed_triathlete(db: Database, *, reset: bool = True, reference_time: Optional[datetime] = None) -> str:
    """Create or reset the triathlete test user. Returns the user_id.

    Args:
        reference_time: UTC datetime to use as "now" for computing event dates.
                       Pass the simulated time so events align with --time flag.
    """
    global _REFERENCE_TIME
    if reference_time is not None:
        _REFERENCE_TIME = reference_time
    else:
        _REFERENCE_TIME = datetime.now(timezone.utc)

    user_id = TEST_USER_ID

    if reset:
        # Clean up existing data for this user
        collections_to_clean = [
            "VoiceAIMemory",
            "TrainingMemory", "NutritionMemory", "SleepMemory", "RecoveryMemory",
            "EnergyMemory", "MentalStateMemory", "CaffeineMemory", "IllnessMemory",
            "TrainingEvent", "CalorieEvent", "SleepEvent",
            "RecoveryCheckin", "RecoveryAction",
            "EnergyEvent", "MentalStateEvent", "CaffeineEvent",
            "Pattern", "Conversation", "Routine",
        ]
        for coll in collections_to_clean:
            db[coll].delete_many({"user_id": user_id})
        print(f"  Cleaned existing data for {user_id}")

    # 1. Insert module memories and collect their ObjectIds
    memory_ids = {}
    memory_map = {
        "training": ("TrainingMemory", _training_memory()),
        "nutrition": ("NutritionMemory", _nutrition_memory()),
        "sleep": ("SleepMemory", _sleep_memory()),
        "recovery": ("RecoveryMemory", _recovery_memory()),
        "energy": ("EnergyMemory", _energy_memory()),
        "mental_state": ("MentalStateMemory", _mental_state_memory()),
        "caffeine": ("CaffeineMemory", _caffeine_memory()),
        "illness": ("IllnessMemory", _illness_memory()),
    }

    for module, (collection, doc) in memory_map.items():
        result = db[collection].insert_one(doc)
        memory_ids[f"{module}_memory_id"] = str(result.inserted_id)
        print(f"  Inserted {collection}")

    # 2. Insert VoiceAIMemory with memory references
    voice_mem = _voice_ai_memory()
    voice_mem["module_memory"] = memory_ids
    db["VoiceAIMemory"].insert_one(voice_mem)
    print("  Inserted VoiceAIMemory")

    # 3. Insert events
    event_map = {
        "TrainingEvent": _training_events(),
        "CalorieEvent": _nutrition_events(),
        "SleepEvent": _sleep_events(),
        "RecoveryCheckin": [e for e in _recovery_events() if "overall_soreness" in e],
        "RecoveryAction": [e for e in _recovery_events() if "action_type" in e],
        "EnergyEvent": _energy_events(),
        "MentalStateEvent": _mental_state_events(),
        "CaffeineEvent": _caffeine_events(),
    }

    total_events = 0
    for collection, docs in event_map.items():
        if docs:
            db[collection].insert_many(docs)
            total_events += len(docs)
            print(f"  Inserted {len(docs)} {collection} docs")

    # 4. Insert patterns
    patterns = _patterns()
    if patterns:
        db["Pattern"].insert_many(patterns)
        print(f"  Inserted {len(patterns)} Patterns")

    # 5. Insert routines
    routines = _routines()
    if routines:
        db["Routine"].insert_many(routines)
        print(f"  Inserted {len(routines)} Routines")

    print(f"\nSeed complete: {user_id}")
    print(f"  Module memories: {len(memory_ids)}")
    print(f"  Events: {total_events}")
    print(f"  Patterns: {len(patterns)}")
    print(f"  Routines: {len(routines)}")

    return user_id


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Load env vars
    from dotenv import load_dotenv
    env_file = os.path.join(os.path.dirname(__file__), "../../../../.env.dev")
    load_dotenv(env_file)

    # Set STAGE if not set
    os.environ.setdefault("STAGE", "dev")

    from calorify.core.database import get_db
    db = get_db()

    print(f"Seeding triathlete test user into {db.name}...")
    seed_triathlete(db, reset=True)
