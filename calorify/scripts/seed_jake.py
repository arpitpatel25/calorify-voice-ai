"""
Seed Script — Jake, 28, Hybrid Athlete (Strength + Cardio)

Creates 14 days of realistic data for a given Firebase user id by:
1. Inserting raw events day by day (sleep, nutrition, training, caffeine, supplements, etc.)
2. Running nightly pipelines after each day (memory refresh, recovery pre-compute)
3. Running morning assessment each day (recovery score from real data)
4. Running pattern discovery at the end (finds real correlations)

The recovery fingerprint evolves naturally day by day. Every score, baseline,
and pattern is computed by the real engine against real data.

Usage:
    cd <repo-root>
    STAGE=dev SEED_USER_ID=<firebase-uid> python -m calorify.scripts.seed_jake
"""

from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any

# Ensure the project root is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

# Load env
from dotenv import load_dotenv
load_dotenv(".env.dev")
os.environ.setdefault("STAGE", "dev")

from calorify.core.database import get_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

# The user id the seed script writes all data for. Must be an existing
# Firebase UID — there is no dev fallback user anymore.
USER_ID = os.environ.get("SEED_USER_ID")
if not USER_ID:
    raise RuntimeError(
        "SEED_USER_ID environment variable is required. "
        "Set it to the Firebase UID you want to seed data for, e.g. "
        "`SEED_USER_ID=abc123 python -m calorify.scripts.seed_jake`."
    )

# ---------------------------------------------------------------------------
# Jake's Profile
# ---------------------------------------------------------------------------

JAKE_PROFILE = {
    "user_profile": {
        "name": "Jake",
        "age": 28,
        "gender": "male",
        "weight_kg": 82,
        "height_cm": 180,
        "body_fat_percentage": 14,
    },
    "preferences": {
        "workout_time": "afternoon",
        "diet_type": "high_protein",
        "units": "metric",
    },
    "goals": {
        "active_goals": [
            {
                "goal_text": "Build strength while maintaining cardio endurance",
                "created_at": datetime.now(timezone.utc) - timedelta(days=30),
                "status": "active",
            },
            {
                "goal_text": "Hit 150g protein daily",
                "created_at": datetime.now(timezone.utc) - timedelta(days=30),
                "status": "active",
            },
        ],
        "focus_areas": ["strength", "cardio", "nutrition"],
    },
    "recent_mentions": [],
    "onboarding": {"completed": True},
}

# ---------------------------------------------------------------------------
# Jake's 14-Day Schedule
# ---------------------------------------------------------------------------
#
# Day layout (offset from today, 14=oldest, 1=yesterday, 0=today):
#
# Day 14 (Mon): Push Day A — bench, OHP, triceps
# Day 13 (Tue): Easy run 5km
# Day 12 (Wed): Pull Day B — deadlift, rows, biceps
# Day 11 (Thu): Rest
# Day 10 (Fri): Leg Day — squat, RDL, lunges
# Day  9 (Sat): Long run 10km + swim 30min
# Day  8 (Sun): Rest
# Day  7 (Mon): Push Day A — bench, OHP, triceps
# Day  6 (Tue): Easy run 5km + intervals
# Day  5 (Wed): Pull Day B — deadlift, rows, biceps
# Day  4 (Thu): Rest (but had beers with friends)
# Day  3 (Fri): Leg Day — squat, RDL, lunges (slightly hungover)
# Day  2 (Sat): Long run 12km
# Day  1 (Sun): Rest / active recovery swim
# Day  0 (Today): Push Day A (morning, partial — just logged sleep + breakfast)

TRAINING_SCHEDULE = {
    14: {"type": "strength", "name": "Push Day A", "exercises": [
        {"name": "Bench Press", "sets": [{"reps": 10, "weight": 80}, {"reps": 8, "weight": 85}, {"reps": 8, "weight": 85}, {"reps": 6, "weight": 90}]},
        {"name": "Overhead Press", "sets": [{"reps": 10, "weight": 50}, {"reps": 8, "weight": 55}, {"reps": 8, "weight": 55}]},
        {"name": "Incline Dumbbell Press", "sets": [{"reps": 12, "weight": 30}, {"reps": 10, "weight": 32}, {"reps": 10, "weight": 32}]},
        {"name": "Tricep Pushdowns", "sets": [{"reps": 15, "weight": 25}, {"reps": 12, "weight": 27}, {"reps": 12, "weight": 27}]},
        {"name": "Lateral Raises", "sets": [{"reps": 15, "weight": 10}, {"reps": 15, "weight": 10}, {"reps": 12, "weight": 12}]},
    ]},
    13: {"type": "cardio", "name": "Easy Run", "exercises": [
        {"name": "Running", "sets": [{"distance_km": 5, "duration_min": 28, "pace": "5:36/km"}]},
    ]},
    12: {"type": "strength", "name": "Pull Day B", "exercises": [
        {"name": "Deadlift", "sets": [{"reps": 5, "weight": 140}, {"reps": 5, "weight": 145}, {"reps": 5, "weight": 150}, {"reps": 3, "weight": 155}]},
        {"name": "Barbell Rows", "sets": [{"reps": 10, "weight": 70}, {"reps": 8, "weight": 75}, {"reps": 8, "weight": 75}]},
        {"name": "Lat Pulldowns", "sets": [{"reps": 12, "weight": 60}, {"reps": 10, "weight": 65}, {"reps": 10, "weight": 65}]},
        {"name": "Face Pulls", "sets": [{"reps": 15, "weight": 20}, {"reps": 15, "weight": 20}, {"reps": 15, "weight": 20}]},
        {"name": "Barbell Curls", "sets": [{"reps": 12, "weight": 30}, {"reps": 10, "weight": 32}, {"reps": 10, "weight": 32}]},
    ]},
    10: {"type": "strength", "name": "Leg Day", "exercises": [
        {"name": "Squats", "sets": [{"reps": 8, "weight": 110}, {"reps": 8, "weight": 115}, {"reps": 6, "weight": 120}, {"reps": 6, "weight": 120}]},
        {"name": "Romanian Deadlift", "sets": [{"reps": 10, "weight": 90}, {"reps": 10, "weight": 95}, {"reps": 8, "weight": 100}]},
        {"name": "Leg Press", "sets": [{"reps": 12, "weight": 180}, {"reps": 10, "weight": 200}, {"reps": 10, "weight": 200}]},
        {"name": "Walking Lunges", "sets": [{"reps": 12, "weight": 20}, {"reps": 12, "weight": 20}, {"reps": 12, "weight": 20}]},
        {"name": "Calf Raises", "sets": [{"reps": 15, "weight": 80}, {"reps": 15, "weight": 80}, {"reps": 15, "weight": 80}]},
    ]},
    9: {"type": "cardio", "name": "Long Run + Swim", "exercises": [
        {"name": "Running", "sets": [{"distance_km": 10, "duration_min": 54, "pace": "5:24/km"}]},
        {"name": "Swimming", "sets": [{"duration_min": 30, "distance_m": 800, "style": "freestyle"}]},
    ]},
    7: {"type": "strength", "name": "Push Day A", "exercises": [
        {"name": "Bench Press", "sets": [{"reps": 10, "weight": 80}, {"reps": 8, "weight": 87.5}, {"reps": 7, "weight": 87.5}, {"reps": 6, "weight": 90}]},
        {"name": "Overhead Press", "sets": [{"reps": 10, "weight": 52.5}, {"reps": 8, "weight": 55}, {"reps": 7, "weight": 57.5}]},
        {"name": "Incline Dumbbell Press", "sets": [{"reps": 12, "weight": 32}, {"reps": 10, "weight": 34}, {"reps": 9, "weight": 34}]},
        {"name": "Tricep Pushdowns", "sets": [{"reps": 15, "weight": 27}, {"reps": 12, "weight": 30}, {"reps": 11, "weight": 30}]},
        {"name": "Lateral Raises", "sets": [{"reps": 15, "weight": 10}, {"reps": 15, "weight": 12}, {"reps": 12, "weight": 12}]},
    ]},
    6: {"type": "cardio", "name": "Run with Intervals", "exercises": [
        {"name": "Running", "sets": [{"distance_km": 6, "duration_min": 30, "pace": "5:00/km", "notes": "4x400m intervals at 4:00/km pace"}]},
    ]},
    5: {"type": "strength", "name": "Pull Day B", "exercises": [
        {"name": "Deadlift", "sets": [{"reps": 5, "weight": 142.5}, {"reps": 5, "weight": 147.5}, {"reps": 4, "weight": 152.5}, {"reps": 3, "weight": 157.5}]},
        {"name": "Barbell Rows", "sets": [{"reps": 10, "weight": 72.5}, {"reps": 8, "weight": 77.5}, {"reps": 7, "weight": 77.5}]},
        {"name": "Lat Pulldowns", "sets": [{"reps": 12, "weight": 62.5}, {"reps": 10, "weight": 67.5}, {"reps": 9, "weight": 67.5}]},
        {"name": "Face Pulls", "sets": [{"reps": 15, "weight": 22.5}, {"reps": 15, "weight": 22.5}, {"reps": 15, "weight": 22.5}]},
        {"name": "Barbell Curls", "sets": [{"reps": 12, "weight": 32}, {"reps": 10, "weight": 34}, {"reps": 9, "weight": 34}]},
    ]},
    3: {"type": "strength", "name": "Leg Day", "exercises": [
        {"name": "Squats", "sets": [{"reps": 8, "weight": 110}, {"reps": 6, "weight": 115}, {"reps": 5, "weight": 115}, {"reps": 5, "weight": 115}]},
        {"name": "Romanian Deadlift", "sets": [{"reps": 10, "weight": 90}, {"reps": 8, "weight": 95}, {"reps": 7, "weight": 95}]},
        {"name": "Leg Press", "sets": [{"reps": 12, "weight": 180}, {"reps": 10, "weight": 190}, {"reps": 8, "weight": 190}]},
        {"name": "Walking Lunges", "sets": [{"reps": 12, "weight": 20}, {"reps": 10, "weight": 20}, {"reps": 10, "weight": 20}]},
        {"name": "Calf Raises", "sets": [{"reps": 15, "weight": 80}, {"reps": 15, "weight": 80}, {"reps": 12, "weight": 80}]},
    ]},
    2: {"type": "cardio", "name": "Long Run", "exercises": [
        {"name": "Running", "sets": [{"distance_km": 12, "duration_min": 64, "pace": "5:20/km"}]},
    ]},
    1: {"type": "cardio", "name": "Active Recovery Swim", "exercises": [
        {"name": "Swimming", "sets": [{"duration_min": 25, "distance_m": 600, "style": "mixed"}]},
    ]},
}

# Sleep data per day (offset → {duration, quality, bedtime, wake_time})
SLEEP_DATA = {
    14: {"duration": 7.5, "quality": 7, "bedtime": "11:00 PM", "wake": "6:30 AM", "restfulness": "rested"},
    13: {"duration": 8.0, "quality": 8, "bedtime": "10:30 PM", "wake": "6:30 AM", "restfulness": "very_rested"},
    12: {"duration": 7.0, "quality": 6, "bedtime": "11:30 PM", "wake": "6:30 AM", "restfulness": "okay"},
    11: {"duration": 8.5, "quality": 8, "bedtime": "10:00 PM", "wake": "6:30 AM", "restfulness": "very_rested"},
    10: {"duration": 7.0, "quality": 7, "bedtime": "11:00 PM", "wake": "6:00 AM", "restfulness": "rested"},
    9:  {"duration": 6.5, "quality": 5, "bedtime": "11:30 PM", "wake": "6:00 AM", "restfulness": "tired"},
    8:  {"duration": 9.0, "quality": 9, "bedtime": "10:00 PM", "wake": "7:00 AM", "restfulness": "very_rested"},
    7:  {"duration": 7.5, "quality": 7, "bedtime": "11:00 PM", "wake": "6:30 AM", "restfulness": "rested"},
    6:  {"duration": 7.0, "quality": 7, "bedtime": "11:00 PM", "wake": "6:00 AM", "restfulness": "rested"},
    5:  {"duration": 7.5, "quality": 7, "bedtime": "10:30 PM", "wake": "6:00 AM", "restfulness": "rested"},
    4:  {"duration": 5.5, "quality": 4, "bedtime": "1:00 AM", "wake": "6:30 AM", "restfulness": "tired"},  # Late night drinking
    3:  {"duration": 6.0, "quality": 5, "bedtime": "11:30 PM", "wake": "5:30 AM", "restfulness": "tired"},  # Slightly hungover
    2:  {"duration": 7.5, "quality": 7, "bedtime": "10:30 PM", "wake": "6:00 AM", "restfulness": "rested"},
    1:  {"duration": 8.0, "quality": 8, "bedtime": "10:00 PM", "wake": "6:00 AM", "restfulness": "very_rested"},
    0:  {"duration": 7.0, "quality": 7, "bedtime": "10:30 PM", "wake": "5:30 AM", "restfulness": "rested"},
}

# Meals — simplified templates for each day
MEAL_TEMPLATES = {
    "training_day": [
        {"meal_type": "breakfast", "time": "7:00 AM", "name": "Oatmeal with Protein", "foods": [
            {"food_name": "Oatmeal", "calories": 300, "protein_g": 10, "carbs_g": 50, "fat_g": 6, "quantity_in_grams": 80},
            {"food_name": "Whey Protein Scoop", "calories": 120, "protein_g": 25, "carbs_g": 3, "fat_g": 1, "quantity_in_grams": 30},
            {"food_name": "Banana", "calories": 105, "protein_g": 1.3, "carbs_g": 27, "fat_g": 0.4, "quantity_in_grams": 120},
        ]},
        {"meal_type": "lunch", "time": "12:30 PM", "name": "Grilled Chicken with Rice", "foods": [
            {"food_name": "Grilled Chicken Breast", "calories": 330, "protein_g": 62, "carbs_g": 0, "fat_g": 7, "quantity_in_grams": 200},
            {"food_name": "Brown Rice", "calories": 215, "protein_g": 5, "carbs_g": 45, "fat_g": 1.8, "quantity_in_grams": 190},
            {"food_name": "Steamed Broccoli", "calories": 55, "protein_g": 3.7, "carbs_g": 11, "fat_g": 0.6, "quantity_in_grams": 160},
        ]},
        {"meal_type": "snack", "time": "3:30 PM", "name": "Pre-Workout Snack", "foods": [
            {"food_name": "Greek Yogurt", "calories": 130, "protein_g": 18, "carbs_g": 7, "fat_g": 4, "quantity_in_grams": 170},
            {"food_name": "Almonds", "calories": 170, "protein_g": 6, "carbs_g": 6, "fat_g": 15, "quantity_in_grams": 30},
        ]},
        {"meal_type": "dinner", "time": "7:30 PM", "name": "Salmon with Sweet Potato", "foods": [
            {"food_name": "Grilled Salmon", "calories": 350, "protein_g": 40, "carbs_g": 0, "fat_g": 20, "quantity_in_grams": 200},
            {"food_name": "Sweet Potato", "calories": 180, "protein_g": 4, "carbs_g": 41, "fat_g": 0.2, "quantity_in_grams": 200},
            {"food_name": "Mixed Salad", "calories": 45, "protein_g": 2, "carbs_g": 8, "fat_g": 0.5, "quantity_in_grams": 100},
        ]},
    ],
    "rest_day": [
        {"meal_type": "breakfast", "time": "8:00 AM", "name": "Eggs and Toast", "foods": [
            {"food_name": "Scrambled Eggs", "calories": 220, "protein_g": 18, "carbs_g": 2, "fat_g": 16, "quantity_in_grams": 150},
            {"food_name": "Whole Wheat Toast", "calories": 140, "protein_g": 5, "carbs_g": 24, "fat_g": 2, "quantity_in_grams": 60},
            {"food_name": "Avocado", "calories": 120, "protein_g": 1.5, "carbs_g": 6, "fat_g": 11, "quantity_in_grams": 75},
        ]},
        {"meal_type": "lunch", "time": "1:00 PM", "name": "Turkey Wrap", "foods": [
            {"food_name": "Turkey Breast", "calories": 180, "protein_g": 35, "carbs_g": 0, "fat_g": 4, "quantity_in_grams": 150},
            {"food_name": "Whole Wheat Wrap", "calories": 130, "protein_g": 4, "carbs_g": 22, "fat_g": 3, "quantity_in_grams": 60},
            {"food_name": "Mixed Vegetables", "calories": 40, "protein_g": 2, "carbs_g": 8, "fat_g": 0.3, "quantity_in_grams": 80},
        ]},
        {"meal_type": "dinner", "time": "7:00 PM", "name": "Steak with Vegetables", "foods": [
            {"food_name": "Sirloin Steak", "calories": 320, "protein_g": 46, "carbs_g": 0, "fat_g": 14, "quantity_in_grams": 200},
            {"food_name": "Roasted Vegetables", "calories": 95, "protein_g": 3, "carbs_g": 15, "fat_g": 3.5, "quantity_in_grams": 150},
            {"food_name": "Brown Rice", "calories": 170, "protein_g": 4, "carbs_g": 36, "fat_g": 1.4, "quantity_in_grams": 150},
        ]},
    ],
    "cardio_day": [
        {"meal_type": "breakfast", "time": "6:30 AM", "name": "Banana and Peanut Butter Toast", "foods": [
            {"food_name": "Whole Wheat Toast", "calories": 140, "protein_g": 5, "carbs_g": 24, "fat_g": 2, "quantity_in_grams": 60},
            {"food_name": "Peanut Butter", "calories": 190, "protein_g": 8, "carbs_g": 6, "fat_g": 16, "quantity_in_grams": 32},
            {"food_name": "Banana", "calories": 105, "protein_g": 1.3, "carbs_g": 27, "fat_g": 0.4, "quantity_in_grams": 120},
        ]},
        {"meal_type": "lunch", "time": "12:00 PM", "name": "Chicken Pasta", "foods": [
            {"food_name": "Grilled Chicken", "calories": 250, "protein_g": 47, "carbs_g": 0, "fat_g": 5.5, "quantity_in_grams": 150},
            {"food_name": "Whole Wheat Pasta", "calories": 260, "protein_g": 10, "carbs_g": 52, "fat_g": 2, "quantity_in_grams": 180},
            {"food_name": "Tomato Sauce", "calories": 50, "protein_g": 1.5, "carbs_g": 10, "fat_g": 0.5, "quantity_in_grams": 100},
        ]},
        {"meal_type": "post_workout", "time": "10:00 AM", "name": "Protein Shake", "foods": [
            {"food_name": "Whey Protein Shake", "calories": 150, "protein_g": 30, "carbs_g": 5, "fat_g": 2, "quantity_in_grams": 40},
            {"food_name": "Banana", "calories": 105, "protein_g": 1.3, "carbs_g": 27, "fat_g": 0.4, "quantity_in_grams": 120},
        ]},
        {"meal_type": "dinner", "time": "7:00 PM", "name": "Fish Tacos", "foods": [
            {"food_name": "Grilled White Fish", "calories": 200, "protein_g": 40, "carbs_g": 0, "fat_g": 4, "quantity_in_grams": 200},
            {"food_name": "Corn Tortillas", "calories": 140, "protein_g": 3, "carbs_g": 28, "fat_g": 2, "quantity_in_grams": 60},
            {"food_name": "Coleslaw", "calories": 80, "protein_g": 1, "carbs_g": 10, "fat_g": 4, "quantity_in_grams": 80},
        ]},
    ],
}

# Energy levels by day
ENERGY_LEVELS = {
    14: 7, 13: 7, 12: 6, 11: 8, 10: 7,
    9: 5, 8: 8, 7: 7, 6: 7, 5: 7,
    4: 4, 3: 5, 2: 7, 1: 8, 0: 7,
}

# Stress levels (not every day)
STRESS_LEVELS = {
    12: 5, 9: 6, 4: 7, 3: 6, 0: 4,
}

# Alcohol days
ALCOHOL_DAYS = {
    4: {"drinks": [
        {"drink_type": "beer", "drink_name": "IPA", "quantity": "3", "abv_percent": 6.5},
        {"drink_type": "spirits", "drink_name": "Whiskey", "quantity": "1", "abv_percent": 40},
    ], "total_standard_drinks": 4.5, "context": "social", "location": "bar", "duration_hours": 3},
    9: {"drinks": [
        {"drink_type": "beer", "drink_name": "Lager", "quantity": "2", "abv_percent": 5},
    ], "total_standard_drinks": 2, "context": "dinner", "location": "restaurant", "duration_hours": 2},
}

# Supplement stack (daily)
SUPPLEMENT_STACK = [
    {"supplement_name": "Creatine", "dosage": "5g", "timing": "morning", "protein_g": None},
    {"supplement_name": "Vitamin D", "dosage": "2000 IU", "timing": "morning", "protein_g": None},
    {"supplement_name": "Fish Oil", "dosage": "1000mg", "timing": "morning", "protein_g": None},
    {"supplement_name": "Magnesium", "dosage": "400mg", "timing": "evening", "protein_g": None},
]

# Routines
ROUTINES = [
    {
        "name": "Push Day A",
        "description": "Chest, shoulders, triceps",
        "tags": ["push", "upper", "strength"],
        "blocks": [
            {"name": "Main", "exercises": [
                {"name": "Bench Press", "target_sets": 4, "target_reps": "6-10", "notes": "Progressive overload"},
                {"name": "Overhead Press", "target_sets": 3, "target_reps": "8-10"},
                {"name": "Incline Dumbbell Press", "target_sets": 3, "target_reps": "10-12"},
            ]},
            {"name": "Accessories", "exercises": [
                {"name": "Tricep Pushdowns", "target_sets": 3, "target_reps": "12-15"},
                {"name": "Lateral Raises", "target_sets": 3, "target_reps": "12-15"},
            ]},
        ],
    },
    {
        "name": "Pull Day B",
        "description": "Back, biceps",
        "tags": ["pull", "upper", "strength"],
        "blocks": [
            {"name": "Main", "exercises": [
                {"name": "Deadlift", "target_sets": 4, "target_reps": "3-5", "notes": "Heavy"},
                {"name": "Barbell Rows", "target_sets": 3, "target_reps": "8-10"},
                {"name": "Lat Pulldowns", "target_sets": 3, "target_reps": "10-12"},
            ]},
            {"name": "Accessories", "exercises": [
                {"name": "Face Pulls", "target_sets": 3, "target_reps": "15"},
                {"name": "Barbell Curls", "target_sets": 3, "target_reps": "10-12"},
            ]},
        ],
    },
    {
        "name": "Leg Day",
        "description": "Quads, hamstrings, glutes, calves",
        "tags": ["legs", "lower", "strength"],
        "blocks": [
            {"name": "Main", "exercises": [
                {"name": "Squats", "target_sets": 4, "target_reps": "6-8", "notes": "ATG"},
                {"name": "Romanian Deadlift", "target_sets": 3, "target_reps": "8-10"},
                {"name": "Leg Press", "target_sets": 3, "target_reps": "10-12"},
            ]},
            {"name": "Accessories", "exercises": [
                {"name": "Walking Lunges", "target_sets": 3, "target_reps": "12 each"},
                {"name": "Calf Raises", "target_sets": 3, "target_reps": "15"},
            ]},
        ],
    },
]


# ---------------------------------------------------------------------------
# Event Insertion Helpers
# ---------------------------------------------------------------------------


def _make_event_date(day: datetime, time_str: str) -> datetime:
    """Combine a day date with a time string like '7:00 AM'."""
    from datetime import datetime as dt
    t = dt.strptime(time_str, "%I:%M %p")
    return day.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)


def insert_sleep(db: Any, day: datetime, data: dict) -> str:
    """Insert a SleepEvent."""
    wake_time = _make_event_date(day, data["wake"])
    doc = {
        "user_id": USER_ID,
        "module": "sleep",
        "event_date": wake_time,
        "timestamp": wake_time,
        "logged_via": "voice_conversation",
        "deleted": False,
        "processed": False,
        "created_at": wake_time,
        "updated_at": wake_time,
        "duration_hours": data["duration"],
        "sleep_quality": data["quality"],
        "bedtime": data["bedtime"],
        "wake_time": data["wake"],
        "restfulness": data["restfulness"],
        "disruptions": [],
        "nap": False,
    }
    result = db["SleepEvent"].insert_one(doc)
    return str(result.inserted_id)


def insert_nutrition(db: Any, day: datetime, meals: list[dict]) -> list[str]:
    """Insert CalorieEvents for a day's meals."""
    ids = []
    for meal in meals:
        event_time = _make_event_date(day, meal["time"])
        total_cal = sum(f["calories"] for f in meal["foods"])
        total_protein = sum(f["protein_g"] for f in meal["foods"])
        total_carbs = sum(f["carbs_g"] for f in meal["foods"])
        total_fat = sum(f["fat_g"] for f in meal["foods"])

        foods = []
        for f in meal["foods"]:
            foods.append({
                "food_name": f["food_name"],
                "calories": f["calories"],
                "protein_g": f["protein_g"],
                "carbs_g": f["carbs_g"],
                "fat_g": f["fat_g"],
                "quantity_in_grams": f.get("quantity_in_grams"),
                "calories_per_100g": round(f["calories"] / f["quantity_in_grams"] * 100, 1) if f.get("quantity_in_grams") else None,
            })

        doc = {
            "user_id": USER_ID,
            "module": "nutrition",
            "event_date": event_time,
            "timestamp": event_time,
            "logged_via": "voice_conversation",
            "deleted": False,
            "processed": False,
            "created_at": event_time,
            "updated_at": event_time,
            "meal_type": meal["meal_type"],
            "meal_time": meal["time"],
            "meal_name": meal["name"],
            "foods": foods,
            "total_calories": round(total_cal, 1),
            "total_protein_g": round(total_protein, 1),
            "total_carbs_g": round(total_carbs, 1),
            "total_fat_g": round(total_fat, 1),
            "processing_status": "completed",
            "is_food": True,
            "images": [],
        }
        result = db["CalorieEvent"].insert_one(doc)
        ids.append(str(result.inserted_id))
    return ids


def insert_training(db: Any, day: datetime, workout: dict) -> str:
    """Insert a TrainingEvent."""
    event_time = _make_event_date(day, "4:30 PM") if workout["type"] == "strength" else _make_event_date(day, "7:00 AM")

    exercises = []
    for ex in workout["exercises"]:
        entries = []
        for s in ex["sets"]:
            entry = {}
            if "reps" in s:
                entry["reps"] = s["reps"]
            if "weight" in s:
                entry["weight_kg"] = s["weight"]
            if "distance_km" in s:
                entry["distance_km"] = s["distance_km"]
            if "duration_min" in s:
                entry["duration_minutes"] = s["duration_min"]
            if "pace" in s:
                entry["pace"] = s["pace"]
            entries.append(entry)
        exercises.append({
            "exercise_name": ex["name"],
            "entries": entries,
        })

    doc = {
        "user_id": USER_ID,
        "module": "training",
        "event_date": event_time,
        "timestamp": event_time,
        "logged_via": "workout_mode",
        "deleted": False,
        "processed": False,
        "created_at": event_time,
        "updated_at": event_time,
        "training_name": workout["name"],
        "training_type": workout["type"],
        "exercises": exercises,
        "duration_minutes": 60 if workout["type"] == "strength" else sum(
            s.get("duration_min", 0) for ex in workout["exercises"] for s in ex["sets"]
        ),
    }
    result = db["TrainingEvent"].insert_one(doc)
    return str(result.inserted_id)


def insert_caffeine(db: Any, day: datetime) -> list[str]:
    """Insert 2 coffee events for the day."""
    ids = []
    for time_str, source in [("7:00 AM", "coffee"), ("1:30 PM", "coffee")]:
        event_time = _make_event_date(day, time_str)
        doc = {
            "user_id": USER_ID,
            "module": "caffeine",
            "event_date": event_time,
            "timestamp": event_time,
            "logged_via": "voice_conversation",
            "deleted": False,
            "processed": False,
            "created_at": event_time,
            "updated_at": event_time,
            "source": source,
            "drink_name": "Americano" if time_str == "7:00 AM" else "Flat White",
            "caffeine_mg": 150 if time_str == "7:00 AM" else 120,
            "size": "medium",
            "time_consumed": time_str,
        }
        result = db["CaffeineEvent"].insert_one(doc)
        ids.append(str(result.inserted_id))
    return ids


def insert_supplements(db: Any, day: datetime) -> str:
    """Insert a SupplementEvent for the day."""
    event_time = _make_event_date(day, "7:15 AM")
    doc = {
        "user_id": USER_ID,
        "module": "supplements",
        "event_date": event_time,
        "timestamp": event_time,
        "logged_via": "voice_conversation",
        "deleted": False,
        "processed": False,
        "created_at": event_time,
        "updated_at": event_time,
        "supplements_taken": [
            {**s, "taken": True} for s in SUPPLEMENT_STACK
        ],
    }
    result = db["SupplementEvent"].insert_one(doc)
    return str(result.inserted_id)


def insert_energy(db: Any, day: datetime, level: int) -> str:
    """Insert an EnergyEvent."""
    event_time = _make_event_date(day, "8:00 AM")
    doc = {
        "user_id": USER_ID,
        "module": "energy",
        "event_date": event_time,
        "timestamp": event_time,
        "logged_via": "voice_conversation",
        "deleted": False,
        "processed": False,
        "created_at": event_time,
        "updated_at": event_time,
        "energy_level": level,
        "time_of_day": "morning",
    }
    result = db["EnergyEvent"].insert_one(doc)
    return str(result.inserted_id)


def insert_stress(db: Any, day: datetime, level: int) -> str:
    """Insert a MentalStateEvent with stress."""
    event_time = _make_event_date(day, "9:00 AM")
    doc = {
        "user_id": USER_ID,
        "module": "mental_state",
        "event_date": event_time,
        "timestamp": event_time,
        "logged_via": "voice_conversation",
        "deleted": False,
        "processed": False,
        "created_at": event_time,
        "updated_at": event_time,
        "stress_level": level,
        "mood": level,
        "mood_description": "stressed" if level >= 6 else "neutral",
    }
    result = db["MentalStateEvent"].insert_one(doc)
    return str(result.inserted_id)


def insert_alcohol(db: Any, day: datetime, data: dict) -> str:
    """Insert an AlcoholEvent."""
    event_time = _make_event_date(day, "8:30 PM")
    doc = {
        "user_id": USER_ID,
        "module": "alcohol",
        "event_date": event_time,
        "timestamp": event_time,
        "logged_via": "voice_conversation",
        "deleted": False,
        "processed": False,
        "created_at": event_time,
        "updated_at": event_time,
        "drinks": data["drinks"],
        "total_standard_drinks": data["total_standard_drinks"],
        "context": data["context"],
        "location": data["location"],
        "duration_hours": data["duration_hours"],
    }
    result = db["AlcoholEvent"].insert_one(doc)
    return str(result.inserted_id)


def insert_protein_tracking(db: Any, day: datetime, protein_g: float) -> None:
    """Insert or update DailyProteinTracking for a day."""
    date_str = day.strftime("%Y-%m-%d")
    db["DailyProteinTracking"].update_one(
        {"user_id": USER_ID, "date": date_str},
        {
            "$set": {
                "total_protein_g": protein_g,
                "target_protein_g": 150.0,
                "target_met": protein_g >= 150.0,
                "updated_at": day,
            },
            "$setOnInsert": {
                "user_id": USER_ID,
                "date": date_str,
                "meal_entries": [],
                "created_at": day,
            },
        },
        upsert=True,
    )


def insert_protein_target(db: Any) -> None:
    """Set Jake's protein target."""
    db["UserProteinTarget"].update_one(
        {"user_id": USER_ID},
        {"$set": {"target_protein_g": 150.0, "updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


# ---------------------------------------------------------------------------
# Foundation Setup
# ---------------------------------------------------------------------------


def setup_foundation(db: Any) -> None:
    """Insert onboarding, VoiceAIMemory, and initial RecoveryEngineBaseline."""
    now = datetime.now(timezone.utc)

    # Onboarding — completed
    db["OnboardingState"].update_one(
        {"user_id": USER_ID},
        {"$set": {
            "user_id": USER_ID,
            "general_complete": True,
            "recovery_complete": True,
            "all_complete": True,
            "onboarding_mode_completed": True,
            "conversations_used": 1,
            "topics": [
                {"topic_id": "name", "category": "general", "status": "completed", "captured_value": {"value": "Jake"}, "raw_user_response": "My name is Jake", "confidence": "high", "captured_at": now},
                {"topic_id": "age", "category": "general", "status": "completed", "captured_value": {"value": 28, "unit": "years"}, "raw_user_response": "I am 28", "confidence": "high", "captured_at": now},
                {"topic_id": "gender", "category": "general", "status": "completed", "captured_value": {"value": "male"}, "raw_user_response": "Male", "confidence": "high", "captured_at": now},
                {"topic_id": "sport_type", "category": "recovery", "status": "completed", "captured_value": {"value": "hybrid", "details": "strength training 4x/week + running/swimming 2-3x/week"}, "raw_user_response": "I do strength training 4 times a week and running and swimming 2-3 times", "confidence": "high", "captured_at": now},
                {"topic_id": "training_experience", "category": "recovery", "status": "completed", "captured_value": {"value": "3 years", "level": "intermediate"}, "raw_user_response": "3 years consistent training", "confidence": "high", "captured_at": now},
                {"topic_id": "training_frequency", "category": "recovery", "status": "completed", "captured_value": {"value": "5-6 days per week"}, "raw_user_response": "I train 5 to 6 days a week", "confidence": "high", "captured_at": now},
                {"topic_id": "training_intensity", "category": "recovery", "status": "completed", "captured_value": {"value": "moderate to high", "details": "progressive overload on compounds"}, "raw_user_response": "Moderate to high intensity, progressive overload on all compound lifts", "confidence": "high", "captured_at": now},
                {"topic_id": "sleep_habits", "category": "recovery", "status": "completed", "captured_value": {"value": "7-8 hours", "bedtime": "10:30-11pm", "wake_time": "6-6:30am"}, "raw_user_response": "I sleep 7 to 8 hours, bed around 10:30 to 11pm, wake up at 6 to 6:30am", "confidence": "high", "captured_at": now},
                {"topic_id": "recovery_speed", "category": "recovery", "status": "completed", "captured_value": {"value": "normal", "details": "needs 48h for heavy leg days, upper body recovers in 24-36h"}, "raw_user_response": "Normal recovery, need about 48 hours after heavy leg days but upper body is fine in a day or so", "confidence": "high", "captured_at": now},
            ],
            "updated_at": now,
        }},
        upsert=True,
    )

    # VoiceAIMemory
    db["VoiceAIMemory"].update_one(
        {"user_id": USER_ID},
        {"$set": {
            "user_id": USER_ID,
            **JAKE_PROFILE,
            "created_at": now - timedelta(days=30),
            "updated_at": now,
        }},
        upsert=True,
    )

    # RecoveryEngineBaseline (initial)
    db["RecoveryEngineBaseline"].update_one(
        {"user_id": USER_ID},
        {"$set": {
            "user_id": USER_ID,
            "onboarding_complete": True,
            "fingerprint": {
                "deposit_rate": "normal",
                "debt_tolerance": "moderate",
                "recovery_curve_shape": "standard",
                "sleep_sensitivity": "moderate",
                "systemic_bleed_rate": "normal",
                "bank_strength": "moderate",
                "training_age": "intermediate",
                "stress_sensitivity": "moderate",
                "plateau_threshold_weeks": 6,
            },
            "pre_computed": {},
            "created_at": now - timedelta(days=14),
            "updated_at": now,
        }},
        upsert=True,
    )

    # Supplement memory (plan)
    db["SupplementsMemory"].update_one(
        {"user_id": USER_ID},
        {"$set": {
            "user_id": USER_ID,
            "module": "supplements",
            "templates": {
                "usual_supplements": [
                    {"supplement_name": "Creatine", "typical_dosage": "5g", "typical_timing": "morning", "frequency_14d": 14, "status": "active"},
                    {"supplement_name": "Vitamin D", "typical_dosage": "2000 IU", "typical_timing": "morning", "frequency_14d": 14, "status": "active"},
                    {"supplement_name": "Fish Oil", "typical_dosage": "1000mg", "typical_timing": "morning", "frequency_14d": 14, "status": "active"},
                    {"supplement_name": "Magnesium", "typical_dosage": "400mg", "typical_timing": "evening", "frequency_14d": 13, "status": "active"},
                ],
                "morning_stack": ["Creatine", "Vitamin D", "Fish Oil"],
                "pre_workout_stack": [],
                "night_stack": ["Magnesium"],
            },
            "updated_at": now,
        }},
        upsert=True,
    )

    # Protein target
    insert_protein_target(db)

    logger.info("[SEED] Foundation setup complete: onboarding, memory, baseline, supplement plan")


# ---------------------------------------------------------------------------
# Insert Routines
# ---------------------------------------------------------------------------


def insert_routines(db: Any) -> None:
    """Insert Jake's workout routines."""
    now = datetime.now(timezone.utc)
    for routine in ROUTINES:
        db["Routine"].update_one(
            {"user_id": USER_ID, "name": routine["name"]},
            {"$set": {
                "user_id": USER_ID,
                **routine,
                "times_completed": 2,
                "is_archived": False,
                "created_at": now - timedelta(days=30),
                "updated_at": now,
            }},
            upsert=True,
        )
    logger.info("[SEED] Inserted %d routines", len(ROUTINES))


# ---------------------------------------------------------------------------
# Main Seed Function
# ---------------------------------------------------------------------------


def seed_jake():
    """Seed 14 days of realistic data for Jake."""
    db = get_db()
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    # Step 0: Clean existing data for this user
    logger.info("[SEED] Cleaning existing data for user %s...", USER_ID)
    collections_to_clean = [
        "SleepEvent", "CalorieEvent", "TrainingEvent", "CaffeineEvent",
        "SupplementEvent", "AlcoholEvent", "EnergyEvent", "MentalStateEvent",
        "RecoveryAssessment", "RecoveryEngineBaseline", "DailyProteinTracking",
        "UserProteinTarget", "VoiceAIMemory", "OnboardingState",
        "SupplementsMemory", "NutritionMemory", "TrainingMemory", "SleepMemory",
        "CaffeineMemory", "AlcoholMemory", "EnergyMemory", "MentalStateMemory",
        "Pattern", "UserActivePatterns", "Routine",
    ]
    for coll in collections_to_clean:
        deleted = db[coll].delete_many({"user_id": USER_ID})
        if deleted.deleted_count > 0:
            logger.info("[SEED] Cleaned %d docs from %s", deleted.deleted_count, coll)

    # Step 1: Foundation
    logger.info("[SEED] Setting up foundation...")
    setup_foundation(db)
    insert_routines(db)

    # Step 2: Insert events day by day + run pipelines
    for day_offset in range(14, -1, -1):
        day = today - timedelta(days=day_offset)
        day_str = day.strftime("%Y-%m-%d (%a)")
        night = day.replace(hour=22)  # 10 PM for nightly jobs
        morning = day.replace(hour=8)  # 8 AM for morning assessment

        logger.info("[SEED] === Day %d: %s ===", day_offset, day_str)

        # --- Insert raw events ---

        # Sleep (every day)
        sleep_data = SLEEP_DATA.get(day_offset)
        if sleep_data:
            insert_sleep(db, day, sleep_data)

        # Nutrition
        is_training = day_offset in TRAINING_SCHEDULE
        training = TRAINING_SCHEDULE.get(day_offset)
        if is_training and training["type"] == "strength":
            meals = MEAL_TEMPLATES["training_day"]
        elif is_training and training["type"] == "cardio":
            meals = MEAL_TEMPLATES["cardio_day"]
        else:
            meals = MEAL_TEMPLATES["rest_day"]

        # Only insert partial meals for today
        if day_offset == 0:
            meals = meals[:1]  # breakfast only

        insert_nutrition(db, day, meals)

        # Training
        if training:
            insert_training(db, day, training)

        # Caffeine (every day)
        insert_caffeine(db, day)

        # Supplements (every day)
        insert_supplements(db, day)

        # Energy (every day)
        energy = ENERGY_LEVELS.get(day_offset, 7)
        insert_energy(db, day, energy)

        # Stress (some days)
        if day_offset in STRESS_LEVELS:
            insert_stress(db, day, STRESS_LEVELS[day_offset])

        # Alcohol (specific days)
        if day_offset in ALCOHOL_DAYS:
            insert_alcohol(db, day, ALCOHOL_DAYS[day_offset])

        # Protein tracking
        day_protein = sum(
            sum(f["protein_g"] for f in meal["foods"])
            for meal in (meals if day_offset > 0 else meals[:1])
        )
        insert_protein_tracking(db, day, round(day_protein, 1))

        # --- Run pipelines (skip for today — today is "in progress") ---
        if day_offset > 0:
            logger.info("[SEED] Running nightly pipelines for day %d...", day_offset)

            # Nightly: Memory refresh
            try:
                from calorify.pipeline.nightly_memory_refresh import run_memory_refresh
                run_memory_refresh(USER_ID, db, now=night)
                logger.info("[SEED]   Memory refresh: done")
            except Exception as e:
                logger.warning("[SEED]   Memory refresh failed: %s", e)

            # Nightly: Recovery pre-compute
            try:
                from calorify.pipeline.nightly_recovery_precompute import run_recovery_precompute
                result = run_recovery_precompute(USER_ID, db, now=night)
                logger.info("[SEED]   Recovery pre-compute: %s", result.status)
            except Exception as e:
                logger.warning("[SEED]   Recovery pre-compute failed: %s", e)

            # Morning: Recovery assessment (next day's morning, using this night's sleep)
            # Only run if not the last day (today's assessment runs separately)
            if day_offset > 1:
                try:
                    next_morning = (day + timedelta(days=1)).replace(hour=8)
                    from calorify.app.recovery_engine.service import run_morning_assessment
                    assessment = run_morning_assessment(USER_ID, db, now=next_morning)
                    if assessment:
                        logger.info("[SEED]   Morning assessment: bank=%s (%s)",
                                    assessment.bank.balance, assessment.bank.state)
                    else:
                        logger.info("[SEED]   Morning assessment: skipped (prerequisites not met)")
                except Exception as e:
                    logger.warning("[SEED]   Morning assessment failed: %s", e)

    # Step 3: Run today's morning assessment
    logger.info("[SEED] Running today's morning assessment...")
    try:
        from calorify.pipeline.nightly_recovery_precompute import run_recovery_precompute
        run_recovery_precompute(USER_ID, db, now=today.replace(hour=6))

        from calorify.app.recovery_engine.service import run_morning_assessment
        assessment = run_morning_assessment(USER_ID, db, now=today.replace(hour=8))
        if assessment:
            logger.info("[SEED] Today's recovery: bank=%s (%s), readiness=%s",
                        assessment.bank.balance, assessment.bank.state,
                        assessment.readiness.recommendation[:80])
    except Exception as e:
        logger.warning("[SEED] Today's assessment failed: %s", e)

    # Step 4: Pattern discovery
    logger.info("[SEED] Running pattern discovery...")
    try:
        from calorify.workers.pattern_worker import run_pattern_discovery
        pattern_result = run_pattern_discovery(USER_ID, "seed_jake")
        logger.info("[SEED] Pattern discovery: %d discovered, %d inserted",
                    pattern_result.get("discovery", {}).get("patterns_discovered_by_llm", 0),
                    pattern_result.get("discovery", {}).get("patterns_inserted", 0))
    except Exception as e:
        logger.warning("[SEED] Pattern discovery failed: %s", e)

    # Done
    logger.info("[SEED] ===================================")
    logger.info("[SEED] Seeding complete for user: %s", USER_ID)
    logger.info("[SEED] Database: calorify_ai_v2_dev")
    logger.info("[SEED] ===================================")

    # Print summary
    for coll in ["SleepEvent", "CalorieEvent", "TrainingEvent", "CaffeineEvent",
                  "SupplementEvent", "AlcoholEvent", "EnergyEvent", "MentalStateEvent",
                  "RecoveryAssessment", "DailyProteinTracking", "Pattern", "Routine"]:
        count = db[coll].count_documents({"user_id": USER_ID})
        logger.info("[SEED] %s: %d documents", coll, count)


if __name__ == "__main__":
    seed_jake()
