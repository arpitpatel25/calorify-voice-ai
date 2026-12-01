"""
Seed deterministic test data for Post-Conversation pipeline testing.

Persona: "Priya" — 27F, Mumbai, gym-goer (PPL split), intermediate lifter.
Software engineer, 3 years training experience. Non-vegetarian, takes
creatine + vitamin D daily.

Seeds:
    A) VoiceAIMemory (core memory hub)
    B) 6 module memories (nutrition, training, sleep, energy, caffeine, supplements)
    C) 5 pattern definitions (late_dinner, caffeine, training_seq, alcohol, cycle)
    D) 2 active tracking instances (caffeine + training_seq from yesterday)
    E) 2 Conversation documents (standard + workout)

All datetimes are fixed and timezone-aware (UTC). No datetime.now() anywhere.

Timeline:
    CONVERSATION_1_TIME = 2026-03-19 03:30 UTC (9:00 AM IST)
    CONVERSATION_2_TIME = 2026-03-19 11:30 UTC (5:00 PM IST)
    Yesterday           = 2026-03-18
    Two days ago         = 2026-03-17

Expected test results after pipeline runs:

    Conv 1 Flow 1: Extract events — sleep (5.5h), nutrition (butter chicken 10pm),
        supplements (creatine + vit D), energy (4/10), caffeine (4:30pm coffee),
        training (bench press 50kg 4x8), contextual (Delhi trip), recovery (shoulder 3/10)
    Conv 1 Flow 2: late_dinner pattern TRIGGERS (dinner at 10pm).
        Caffeine + training_seq already tracking — NOT re-activated.
        Alcohol + cycle — no matching events, NOT triggered.
    Conv 1 Flow 3: Caffeine instance — add day 2 log with sleep data (5.5h),
        surfacing detected (pre-conv question referenced pattern).
        Training_seq instance — add day 2 log, steps 2 (5.5h sleep) + 3 (energy 4/10) confirmed.
    Conv 1 Flow 4: Bench press goal -> achieved. IF preference. Delhi trip. Shoulder. Memories updated.
    Conv 2 Flow 1: sleep (7h), injury (shoulder 2/10), training (from workout_state), nutrition (shake)
    Conv 2 Flow 4: Module memories updated.
    Conv 2 Workout summary: 4 exercises, 11 sets.

Usage:
    from calorify.workers.tests.post_conversation.seed import seed_all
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
# Fixed timestamps — NO datetime.now()
# ---------------------------------------------------------------------------

CONVERSATION_1_TIME = datetime(2026, 3, 19, 3, 30, 0, tzinfo=timezone.utc)   # 9:00 AM IST
CONVERSATION_2_TIME = datetime(2026, 3, 19, 11, 30, 0, tzinfo=timezone.utc)  # 5:00 PM IST

YESTERDAY = datetime(2026, 3, 18, 0, 0, 0, tzinfo=timezone.utc)
TWO_DAYS_AGO = datetime(2026, 3, 17, 0, 0, 0, tzinfo=timezone.utc)
THIRTY_DAYS_AGO = datetime(2026, 2, 17, 0, 0, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Deterministic ObjectIds (generated once, stored for cross-linking)
# ---------------------------------------------------------------------------

# Pattern definition ObjectIds
LATE_DINNER_PATTERN_OID = ObjectId()
CAFFEINE_PATTERN_OID = ObjectId()
TRAINING_SEQ_PATTERN_OID = ObjectId()
ALCOHOL_PATTERN_OID = ObjectId()
CYCLE_PATTERN_OID = ObjectId()

# Conversation ObjectIds
CONV1_OID = ObjectId()
CONV2_OID = ObjectId()

# Goal ObjectIds
BENCH_GOAL_OID = ObjectId()
WEIGHT_GOAL_OID = ObjectId()

# Mention ObjectIds
STRESS_MENTION_OID = ObjectId()

# Triggering event ObjectIds (for active pattern instances)
CAFFEINE_TRIGGER_EVENT_OID = ObjectId()
CAFFEINE_DAY1_EVENT_OID = ObjectId()
TRAINING_TRIGGER_EVENT_OID = ObjectId()
TRAINING_DAY1_EVENT_OID = ObjectId()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _insert(db: Database, collection: str, docs: list[dict]) -> int:
    """Insert docs into a collection and return count."""
    if not docs:
        return 0
    db[collection].insert_many(docs)
    logger.info("Inserted %d docs into %s", len(docs), collection)
    return len(docs)


def _build_full_text(chunks: list[dict]) -> str:
    """Build a full_text transcript from speech chunks."""
    lines = []
    for c in chunks:
        role = "AI" if c["speaker"] == "ai" else "User"
        lines.append(f"{role}: {c['text']}")
    return "\n".join(lines)


def _base_pattern(
    *,
    oid: ObjectId,
    user_id: str,
    pattern_id: str,
    pattern_type: str,
    pattern_name: str,
    pattern_description: str,
    modules_involved: list[str],
    confidence: str,
    warning_text: str,
    suggestion_text: str,
    impact_level: str,
    actionability: str,
    times_detected: int,
    times_confirmed: int,
    relevance_score: float,
    discovered_days_ago: int,
    last_validated_days_ago: int,
) -> dict:
    """Return common pattern fields. Type-specific data is merged by caller."""
    discovered_at = CONVERSATION_1_TIME - timedelta(days=discovered_days_ago)
    last_validated = CONVERSATION_1_TIME - timedelta(days=last_validated_days_ago)
    confirmation_rate = times_confirmed / times_detected if times_detected > 0 else 0.0

    return {
        "_id": oid,
        "user_id": user_id,
        "pattern_id": pattern_id,
        "pattern_type": pattern_type,
        "pattern_name": pattern_name,
        "pattern_description": pattern_description,
        "modules_involved": modules_involved,
        "confidence": confidence,
        "state": "active",
        "statistics": {
            "times_detected": times_detected,
            "times_confirmed": times_confirmed,
            "confirmation_rate": confirmation_rate,
        },
        "warning_text": warning_text,
        "suggestion_text": suggestion_text,
        "intervention_type": "warning",
        "impact_level": impact_level,
        "actionability": actionability,
        "when_to_surface": {
            "timing": "trigger_detected",
            "channel": "voice_call",
            "frequency": "every_occurrence",
            "minimum_confidence": "emerging",
        },
        "invalidation": {"invalidated": False},
        "relevance_score": relevance_score,
        "discovered_at": discovered_at,
        "last_validated": last_validated,
        "created_at": discovered_at,
        "updated_at": last_validated,
    }


# ===================================================================
# Main entry point
# ===================================================================


def seed_all(db: Database, user_id: str) -> dict[str, Any]:
    """Seed all test data. Returns dict with IDs and counts."""
    counts: dict[str, int] = {}

    # --- A) VoiceAIMemory ---
    counts["VoiceAIMemory"] = _seed_voice_ai_memory(db, user_id)

    # --- B) Module memories ---
    counts.update(_seed_module_memories(db, user_id))

    # --- C) Pattern definitions ---
    _seed_patterns(db, user_id)
    counts["Pattern"] = 5

    # --- D) Active tracking instances ---
    counts["UserActivePatterns"] = _seed_active_patterns(db, user_id)

    # --- E) Conversations ---
    _seed_conversation_standard(db, user_id)
    _seed_conversation_workout(db, user_id)
    counts["Conversation"] = 2

    result = {
        "conversation_ids": {
            "standard": str(CONV1_OID),
            "workout": str(CONV2_OID),
        },
        "pattern_ids": {
            "late_dinner": str(LATE_DINNER_PATTERN_OID),
            "caffeine": str(CAFFEINE_PATTERN_OID),
            "training_seq": str(TRAINING_SEQ_PATTERN_OID),
            "alcohol": str(ALCOHOL_PATTERN_OID),
            "cycle": str(CYCLE_PATTERN_OID),
        },
        "counts": counts,
    }

    total = sum(counts.values())
    logger.info("Seeded %d total documents: %s", total, counts)
    return result


# ===================================================================
# A) VoiceAIMemory
# ===================================================================


def _seed_voice_ai_memory(db: Database, user_id: str) -> int:
    doc = {
        "user_id": user_id,
        "user_profile": {
            "name": "Priya",
            "preferred_name": "Priya",
            "age": 27,
            "gender": "female",
            "location": "Mumbai",
            "occupation": "Software Engineer",
            "fitness_level": "intermediate",
            "training_experience_years": 3,
        },
        "preferences": {
            "training": {
                "preferred_time": "morning",
                "preferred_environment": "gym",
                "training_style": "PPL split",
            },
            "dietary": {
                "diet_type": "non-vegetarian",
                "allergies": [],
            },
            "communication": {
                "tone": "casual",
                "verbosity": "concise",
            },
        },
        "goals": {
            "specific_goals": [
                {
                    "goal_id": str(BENCH_GOAL_OID),
                    "module": "training",
                    "description": "Bench press 50kg for 4x8",
                    "target_value": "50kg",
                    "status": "active",
                    "created_at": THIRTY_DAYS_AGO,
                },
                {
                    "goal_id": str(WEIGHT_GOAL_OID),
                    "module": "body_composition",
                    "description": "Reach 60kg body weight",
                    "target_value": "60kg",
                    "status": "active",
                    "created_at": THIRTY_DAYS_AGO,
                },
            ],
            "current_focus": ["strength", "consistency"],
        },
        "recent_mentions": [
            {
                "mention_id": str(STRESS_MENTION_OID),
                "mention": "work has been stressful lately",
                "category": "life_event",
                "related_module": "mental_state",
                "mention_count": 2,
                "status": "active",
                "first_mentioned": CONVERSATION_1_TIME - timedelta(days=5),
                "last_mentioned": CONVERSATION_1_TIME - timedelta(days=2),
                "expires_at": CONVERSATION_1_TIME + timedelta(days=20),
            },
        ],
        "onboarding_status": {
            "completed": True,
            "completed_at": THIRTY_DAYS_AGO,
        },
        "metadata": {
            "last_updated": CONVERSATION_1_TIME - timedelta(hours=12),
            "total_conversations": 12,
            "total_events_logged": 45,
        },
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": CONVERSATION_1_TIME - timedelta(hours=12),
    }
    db["VoiceAIMemory"].insert_one(doc)
    return 1


# ===================================================================
# B) Module memories (6 modules)
# ===================================================================


def _seed_module_memories(db: Database, user_id: str) -> dict[str, int]:
    """Seed module memory documents. All timestamps are fixed."""
    last_updated = CONVERSATION_1_TIME - timedelta(hours=12)
    counts: dict[str, int] = {}

    # --- NutritionMemory ---
    db["NutritionMemory"].insert_one({
        "user_id": user_id,
        "module": "nutrition",
        "baselines": {
            "avg_daily_calories": 1800,
            "dinner_usual_time": "8:00pm",
            "late_dinner_threshold": "9:00pm",
            "last_calculated": last_updated,
        },
        "memory_notes": {
            "cooking_preference": "Priya prefers home-cooked meals, mostly Indian food.",
            "typical_dinner_time": "Usually eats dinner around 8pm.",
            "protein_focus": "Targets high protein, uses whey protein post-workout.",
            "eating_out": "Occasionally eats out on weekends, tends to eat later when dining out.",
        },
        "metadata": {"created_at": THIRTY_DAYS_AGO, "last_updated": last_updated, "last_updated_by": "nightly_job"},
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": last_updated,
    })
    counts["NutritionMemory"] = 1

    # --- TrainingMemory ---
    db["TrainingMemory"].insert_one({
        "user_id": user_id,
        "module": "training",
        "baselines": {
            "sessions_per_week": 4,
            "preferred_split": "PPL",
            "avg_session_duration_minutes": 60,
            "last_calculated": last_updated,
        },
        "memory_notes": {
            "split_type": "Follows a PPL (push/pull/legs) split.",
            "bench_progress": "Bench press has been improving, working towards 50kg for 4x8.",
            "training_time": "Prefers morning sessions before work.",
            "experience": "Intermediate lifter, 3 years of consistent training.",
        },
        "metadata": {"created_at": THIRTY_DAYS_AGO, "last_updated": last_updated, "last_updated_by": "nightly_job"},
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": last_updated,
    })
    counts["TrainingMemory"] = 1

    # --- SleepMemory ---
    db["SleepMemory"].insert_one({
        "user_id": user_id,
        "module": "sleep",
        "baselines": {
            "avg_duration_hours": 7.0,
            "usual_bedtime": "11:00pm",
            "usual_wake_time": "6:00am",
            "last_calculated": last_updated,
        },
        "memory_notes": {
            "sleep_quality": "Generally a good sleeper, averages 7 hours.",
            "late_meal_impact": "Sleep quality is affected by eating late — especially heavy meals after 9pm.",
            "consistency": "Tries to maintain a consistent sleep schedule on weekdays.",
        },
        "metadata": {"created_at": THIRTY_DAYS_AGO, "last_updated": last_updated, "last_updated_by": "nightly_job"},
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": last_updated,
    })
    counts["SleepMemory"] = 1

    # --- EnergyMemory ---
    db["EnergyMemory"].insert_one({
        "user_id": user_id,
        "module": "energy",
        "baselines": {
            "avg_energy_level": 6.5,
            "last_calculated": last_updated,
        },
        "memory_notes": {
            "sleep_correlation": "Energy drops significantly with poor sleep.",
            "post_workout": "Energy usually high after training sessions.",
            "afternoon_dip": "Sometimes experiences an afternoon energy dip around 3pm.",
        },
        "metadata": {"created_at": THIRTY_DAYS_AGO, "last_updated": last_updated, "last_updated_by": "nightly_job"},
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": last_updated,
    })
    counts["EnergyMemory"] = 1

    # --- CaffeineMemory ---
    db["CaffeineMemory"].insert_one({
        "user_id": user_id,
        "module": "caffeine",
        "baselines": {
            "typical_first_caffeine": "8:00am",
            "usual_source": "coffee",
            "late_caffeine_threshold": "2:00pm",
            "last_calculated": last_updated,
        },
        "memory_notes": {
            "morning_coffee": "Has one coffee every morning around 8am.",
            "sensitivity": "Sensitive to late caffeine — anything after 2pm can affect sleep.",
            "no_pre_workout": "Does not use caffeine-based pre-workout supplements.",
        },
        "metadata": {"created_at": THIRTY_DAYS_AGO, "last_updated": last_updated, "last_updated_by": "nightly_job"},
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": last_updated,
    })
    counts["CaffeineMemory"] = 1

    # --- SupplementsMemory ---
    db["SupplementsMemory"].insert_one({
        "user_id": user_id,
        "module": "supplements",
        "baselines": {
            "daily_supplements": ["creatine", "vitamin_d"],
            "last_calculated": last_updated,
        },
        "memory_notes": {
            "creatine": "Takes creatine monohydrate 5g daily with breakfast.",
            "vitamin_d": "Takes vitamin D 2000 IU daily with breakfast.",
            "consistency": "Very consistent with daily supplements, rarely misses.",
        },
        "metadata": {"created_at": THIRTY_DAYS_AGO, "last_updated": last_updated, "last_updated_by": "nightly_job"},
        "created_at": THIRTY_DAYS_AGO,
        "updated_at": last_updated,
    })
    counts["SupplementsMemory"] = 1

    return counts


# ===================================================================
# C) Pattern definitions (5 patterns)
# ===================================================================


def _seed_patterns(db: Database, user_id: str) -> None:
    """Seed 5 pattern definitions."""

    # ------------------------------------------------------------------
    # Pattern 1 — Late Dinner -> Poor Sleep (simple_direct)
    # SHOULD TRIGGER from Conv 1 (Priya had dinner at 10pm)
    # ------------------------------------------------------------------
    p1 = _base_pattern(
        oid=LATE_DINNER_PATTERN_OID,
        user_id=user_id,
        pattern_id="late_dinner_poor_sleep_test01",
        pattern_type="simple_direct",
        pattern_name="Late Dinner \u2192 Poor Sleep",
        pattern_description="Eating dinner after 9pm tends to cause poor sleep quality",
        modules_involved=["nutrition", "sleep"],
        confidence="emerging",
        warning_text="You're eating late again. This usually affects your sleep quality.",
        suggestion_text="Try to finish dinner by 8:30 PM for better sleep.",
        impact_level="high",
        actionability="highly_actionable",
        times_detected=3,
        times_confirmed=2,
        relevance_score=75.0,
        discovered_days_ago=14,
        last_validated_days_ago=3,
    )
    p1["simple_direct_data"] = {
        "trigger_module": "nutrition",
        "trigger_condition": "Dinner or large meal consumed after 9:00 PM",
        "outcome_module": "sleep",
        "expected_outcome": "Sleep quality below baseline or duration under 6 hours",
        "typical_delay": "same_night",
        "strength": "moderate",
    }
    db["Pattern"].insert_one(p1)

    # ------------------------------------------------------------------
    # Pattern 2 — Caffeine After 4PM -> Sleep Disruption (simple_direct)
    # Already has a TRACKING instance (triggered yesterday) — should NOT re-activate
    # Flow 3 should UPDATE it with today's sleep data
    # ------------------------------------------------------------------
    p2 = _base_pattern(
        oid=CAFFEINE_PATTERN_OID,
        user_id=user_id,
        pattern_id="caffeine_late_sleep_test01",
        pattern_type="simple_direct",
        pattern_name="Late Caffeine \u2192 Sleep Disruption",
        pattern_description="Consuming caffeine after 4pm disrupts sleep quality and duration",
        modules_involved=["caffeine", "sleep"],
        confidence="emerging",
        warning_text="Late caffeine usually messes with your sleep.",
        suggestion_text="Try to keep caffeine before 2 PM.",
        impact_level="medium",
        actionability="highly_actionable",
        times_detected=2,
        times_confirmed=1,
        relevance_score=65.0,
        discovered_days_ago=10,
        last_validated_days_ago=2,
    )
    p2["simple_direct_data"] = {
        "trigger_module": "caffeine",
        "trigger_condition": "Caffeine consumed after 4:00 PM",
        "outcome_module": "sleep",
        "expected_outcome": "Difficulty falling asleep or sleep disruption",
        "typical_delay": "same_night",
        "strength": "moderate",
    }
    db["Pattern"].insert_one(p2)

    # ------------------------------------------------------------------
    # Pattern 3 — Hard Training + Poor Sleep -> Low Energy (multi_day_sequence)
    # Already has a TRACKING instance (triggered yesterday — hard push day)
    # Flow 3 should UPDATE: today Priya reports 5.5h sleep + energy 4/10
    #   -> steps 2 & 3 confirmed, sequence progressing
    # ------------------------------------------------------------------
    p3 = _base_pattern(
        oid=TRAINING_SEQ_PATTERN_OID,
        user_id=user_id,
        pattern_id="training_sleep_energy_seq_test01",
        pattern_type="multi_day_sequence",
        pattern_name="Hard Training + Poor Sleep \u2192 Low Energy",
        pattern_description=(
            "Intense training followed by poor sleep leads to low energy the next day"
        ),
        modules_involved=["training", "sleep", "energy"],
        confidence="observing",
        warning_text="You trained hard and didn't sleep well — expect lower energy today.",
        suggestion_text="Prioritize sleep after intense sessions. Consider a lighter day.",
        impact_level="high",
        actionability="moderately_actionable",
        times_detected=2,
        times_confirmed=1,
        relevance_score=70.0,
        discovered_days_ago=21,
        last_validated_days_ago=7,
    )
    p3["multi_day_sequence_data"] = {
        "sequence_steps": [
            {
                "day": 1,
                "module": "training",
                "expected_event": "Intense training session (RPE >= 7)",
                "is_trigger": True,
            },
            {
                "day": 1,
                "module": "sleep",
                "expected_event": "Poor sleep (< 6.5 hours or quality < 6)",
                "is_trigger": False,
            },
            {
                "day": 2,
                "module": "energy",
                "expected_event": "Low energy report (< 5/10)",
                "is_trigger": False,
            },
        ],
        "total_days": 2,
        "cascade_probability": 0.7,
        "strength": "moderate",
    }
    db["Pattern"].insert_one(p3)

    # ------------------------------------------------------------------
    # Pattern 4 — Weekend Alcohol -> Recovery Impact (multi_day_sequence)
    # Should NOT trigger (no alcohol in Conv 1 or Conv 2)
    # ------------------------------------------------------------------
    p4 = _base_pattern(
        oid=ALCOHOL_PATTERN_OID,
        user_id=user_id,
        pattern_id="weekend_alcohol_recovery_test01",
        pattern_type="multi_day_sequence",
        pattern_name="Weekend Alcohol \u2192 Recovery Impact",
        pattern_description=(
            "Alcohol consumed on weekends leads to poor sleep, low energy, "
            "and often a skipped training session the next day"
        ),
        modules_involved=["alcohol", "sleep", "energy", "training"],
        confidence="emerging",
        warning_text="Heads up — alcohol usually throws off your next day.",
        suggestion_text="If you're going to drink, plan a lighter training day the next day.",
        impact_level="high",
        actionability="moderately_actionable",
        times_detected=1,
        times_confirmed=1,
        relevance_score=60.0,
        discovered_days_ago=7,
        last_validated_days_ago=5,
    )
    p4["multi_day_sequence_data"] = {
        "sequence_steps": [
            {
                "day": 1,
                "module": "alcohol",
                "expected_event": "Alcohol consumed (2+ standard drinks)",
                "is_trigger": True,
            },
            {
                "day": 1,
                "module": "sleep",
                "expected_event": "Poor sleep that night (< 6h or quality < 5)",
                "is_trigger": False,
            },
            {
                "day": 2,
                "module": "energy",
                "expected_event": "Low energy (< 5/10)",
                "is_trigger": False,
            },
            {
                "day": 2,
                "module": "training",
                "expected_event": "Training skipped or performance degraded",
                "is_trigger": False,
            },
        ],
        "total_days": 2,
        "cascade_probability": 0.6,
        "strength": "moderate",
    }
    db["Pattern"].insert_one(p4)

    # ------------------------------------------------------------------
    # Pattern 5 — Menstrual Cycle Energy Dip (cyclical)
    # Should NOT trigger (no menstrual cycle events in conversations)
    # ------------------------------------------------------------------
    p5 = _base_pattern(
        oid=CYCLE_PATTERN_OID,
        user_id=user_id,
        pattern_id="cycle_energy_dip_test01",
        pattern_type="cyclical",
        pattern_name="Menstrual Cycle Energy Dip",
        pattern_description="Energy level tends to drop during the luteal phase of menstrual cycle",
        modules_involved=["menstrual_cycle", "energy"],
        confidence="observing",
        warning_text="You're in your luteal phase — energy dips are normal right now.",
        suggestion_text="Consider lower-intensity training during this phase.",
        impact_level="medium",
        actionability="moderately_actionable",
        times_detected=2,
        times_confirmed=2,
        relevance_score=55.0,
        discovered_days_ago=60,
        last_validated_days_ago=28,
    )
    p5["cyclical_data"] = {
        "cycle_type": "menstrual",
        "phase_or_period": "luteal",
        "expected_pattern": "Energy level drops during luteal phase",
        "cycle_day_range": {"start": 15, "end": 28},
        "recurrence_rate": 0.7,
    }
    db["Pattern"].insert_one(p5)

    logger.info("Inserted 5 pattern definitions")


# ===================================================================
# D) UserActivePatterns (2 tracking instances)
# ===================================================================


def _seed_active_patterns(db: Database, user_id: str) -> int:
    """Seed 2 existing tracking instances.

    Instance 1: Caffeine pattern triggered yesterday (coffee at 5pm).
        Day 1 logged. Flow 3 should add day 2 with sleep data.
    Instance 2: Training-sleep-energy sequence triggered yesterday (hard push day).
        Day 1 logged (step 1 = hard training). Flow 3 should add day 2
        with steps 2 (poor sleep) and 3 (low energy) confirmed.
    """
    yesterday_noon = datetime(2026, 3, 18, 12, 0, 0, tzinfo=timezone.utc)
    yesterday_10am = datetime(2026, 3, 18, 10, 0, 0, tzinfo=timezone.utc)

    caffeine_instance = {
        "pattern_id": "caffeine_late_sleep_test01",
        "pattern_object_id": str(CAFFEINE_PATTERN_OID),
        "instance_id": "caffeine_late_sleep_test01_20260318",
        "triggered_at": yesterday_noon,
        "triggering_events": [str(CAFFEINE_TRIGGER_EVENT_OID)],
        "status": "tracking",
        "daily_logs": [
            {
                "day_number": 1,
                "calendar_date": yesterday_noon,
                "relevant_event_ids": [str(CAFFEINE_DAY1_EVENT_OID)],
                "day_status": "on_track",
                "notes": "Coffee at 5pm yesterday",
            },
        ],
        "relevance_window": {
            "start_date": datetime(2026, 3, 18, 0, 0, 0, tzinfo=timezone.utc),
            "end_date": datetime(2026, 3, 21, 0, 0, 0, tzinfo=timezone.utc),
            "total_days": 3,
            "current_day": 1,
        },
        "outcome_status": "pending",
        "surfacing_history": [],
        "total_times_surfaced": 0,
        "user_followed_guidance": None,
        "contributes_to_validation": True,
        "validation_result": "pending",
        "created_at": yesterday_noon,
        "last_updated": yesterday_noon,
        "expires_at": datetime(2026, 3, 23, 0, 0, 0, tzinfo=timezone.utc),
    }

    training_seq_instance = {
        "pattern_id": "training_sleep_energy_seq_test01",
        "pattern_object_id": str(TRAINING_SEQ_PATTERN_OID),
        "instance_id": "training_sleep_energy_seq_test01_20260318",
        "triggered_at": yesterday_10am,
        "triggering_events": [str(TRAINING_TRIGGER_EVENT_OID)],
        "status": "tracking",
        "daily_logs": [
            {
                "day_number": 1,
                "calendar_date": yesterday_10am,
                "relevant_event_ids": [str(TRAINING_DAY1_EVENT_OID)],
                "day_status": "on_track",
                "notes": "Hard push day session, RPE 8",
            },
        ],
        "relevance_window": {
            "start_date": datetime(2026, 3, 18, 0, 0, 0, tzinfo=timezone.utc),
            "end_date": datetime(2026, 3, 22, 0, 0, 0, tzinfo=timezone.utc),
            "total_days": 4,
            "current_day": 1,
        },
        "sequence_progress": {
            "steps_total": 3,
            "steps_completed": 1,
            "current_step": 1,
            "sequence_intact": True,
            "deviation_reason": None,
        },
        "outcome_status": "pending",
        "surfacing_history": [],
        "total_times_surfaced": 0,
        "user_followed_guidance": None,
        "contributes_to_validation": True,
        "validation_result": "pending",
        "created_at": yesterday_10am,
        "last_updated": yesterday_10am,
        "expires_at": datetime(2026, 3, 23, 0, 0, 0, tzinfo=timezone.utc),
    }

    doc = {
        "user_id": user_id,
        "active_patterns": [caffeine_instance, training_seq_instance],
        "metadata": {
            "total_active_patterns": 2,
            "last_updated": yesterday_noon,
        },
        "created_at": yesterday_10am,
        "updated_at": yesterday_noon,
    }
    db["UserActivePatterns"].insert_one(doc)
    logger.info("Inserted 1 UserActivePatterns document (caffeine + training_seq tracking)")
    return 1


# ===================================================================
# E) Conversation 1 — Standard Quick Call
# ===================================================================


def _build_speech_chunks_standard() -> list[dict]:
    """Build realistic transcript speech chunks for the standard conversation.

    20+ turns covering: sleep (5.5h), caffeine (4:30pm coffee yesterday),
    supplements (creatine + vit D), energy (4/10), nutrition (butter chicken 10pm),
    IF preference, bench press goal achieved, Delhi trip, shoulder soreness.
    """
    base_time = CONVERSATION_1_TIME
    chunks = []
    seq = 0

    turns = [
        ("ai", "Hey Priya! How did you sleep last night?"),
        ("user", "Honestly not great, maybe like 5 and a half hours. Woke up around 3am and couldn't fall back asleep."),
        ("ai", "That's below your usual. How's your caffeine intake been? You had coffee late yesterday."),
        ("user", "Yeah I know, I had another coffee at like 4:30 in the afternoon yesterday. Probably didn't help. I should stop doing that."),
        ("ai", "Makes sense. Did you take your supplements today?"),
        ("user", "Yeah took my creatine and vitamin D this morning as usual."),
        ("ai", "How's your energy been?"),
        ("user", "Pretty low today honestly. Like a 4 out of 10. Probably because of the bad sleep."),
        ("ai", "Got it. Anything else going on?"),
        ("user", "Yeah so I had dinner really late last night, around 10pm. Had butter chicken and rice, was about 800 calories I think. Was starving because I skipped lunch."),
        ("ai", "Late dinner noted. Anything else?"),
        ("user", "Oh and I've been trying intermittent fasting this week, eating only between 12 and 8pm. Well, except last night obviously."),
        ("ai", "Interesting! How's that been going?"),
        ("user", "Pretty good actually, I feel less bloated in the mornings. But it's only been like 4 days."),
        ("ai", "Good to hear. Anything else?"),
        ("user", "Also I finally hit my bench press goal! Did 50kg for 4 sets of 8 yesterday. Pretty happy about that."),
        ("ai", "That's great! Congratulations on the bench press goal!"),
        ("user", "Thanks! Oh also I'm traveling to Delhi next week for a work conference, Tuesday to Thursday."),
        ("ai", "Nice! I'll keep that in mind for your training schedule."),
        ("user", "And my shoulder has been a bit sore since Monday's push day. Not bad, just noticeable on pressing movements. Like a 3 out of 10."),
        ("ai", "I'll note the shoulder soreness. Keep an eye on it. Anything else?"),
        ("user", "No that's it for now."),
        ("ai", "Great chat Priya! Have a good rest of your day."),
    ]

    for speaker, text in turns:
        chunks.append({
            "sequence_number": seq,
            "speaker": speaker,
            "text": text,
            "timestamp": base_time + timedelta(seconds=seq * 22),
            "duration_seconds": 3.0 if speaker == "ai" else 5.0,
            "classification": None if speaker == "ai" else "needs_llm",
        })
        seq += 1

    return chunks


def _seed_conversation_standard(db: Database, user_id: str) -> None:
    """Seed Conversation 1: standard quick call (9:00 AM IST / 03:30 UTC)."""
    chunks = _build_speech_chunks_standard()
    full_text = _build_full_text(chunks)

    started_at = CONVERSATION_1_TIME
    ended_at = CONVERSATION_1_TIME + timedelta(minutes=8)

    doc = {
        "_id": CONV1_OID,
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "standard",
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_minutes": 8.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {
            "full_text": full_text,
            "speech_chunks": chunks,
            "total_chunks": len(chunks),
            "total_audio_seconds": len(chunks) * 4.0,
        },
        "pre_conversation_context": {
            "questions_generated": [
                {
                    "question_text": "How did you sleep last night?",
                    "priority": 1,
                    "related_module": "sleep",
                    "related_pattern_id": None,
                    "was_asked": True,
                    "user_answered": True,
                },
                {
                    "question_text": "How's your caffeine intake been? You had coffee late yesterday.",
                    "priority": 2,
                    "related_module": "caffeine",
                    "related_pattern_id": "caffeine_late_sleep_test01",
                    "was_asked": True,
                    "user_answered": True,
                },
                {
                    "question_text": "Did you take your supplements today?",
                    "priority": 3,
                    "related_module": "supplements",
                    "related_pattern_id": None,
                    "was_asked": True,
                    "user_answered": True,
                },
                {
                    "question_text": "How's your energy been?",
                    "priority": 4,
                    "related_module": "energy",
                    "related_pattern_id": None,
                    "was_asked": True,
                    "user_answered": True,
                },
            ],
            "conversation_opener": "Hey Priya! How did you sleep last night?",
            "tone_guidance": "casual",
            "topics_to_avoid": [],
            "active_pattern_ids": [
                "caffeine_late_sleep_test01",
                "training_sleep_energy_seq_test01",
            ],
            "on_the_fly_insights": [],
        },
        "post_conversation": {
            "event_storage": {"status": "pending", "completed_at": None, "events_extracted": 0, "events_stored": 0, "event_ids": [], "modules_with_events": [], "errors": []},
            "pattern_activation": {"status": "pending", "completed_at": None, "patterns_checked": 0, "patterns_triggered": 0, "triggered_pattern_ids": [], "errors": []},
            "pattern_update": {"status": "pending", "completed_at": None, "patterns_surfaced": 0, "user_reactions": [], "errors": []},
            "memory_update": {"status": "pending", "completed_at": None, "modules_updated": [], "new_mentions_extracted": 0, "preferences_changed": [], "errors": []},
        },
        "metrics": {
            "user_messages_count": sum(1 for c in chunks if c["speaker"] == "user"),
            "ai_messages_count": sum(1 for c in chunks if c["speaker"] == "ai"),
            "questions_asked": 4,
            "questions_answered": 4,
            "topics_discussed": ["sleep", "caffeine", "supplements", "energy", "nutrition", "training", "injury", "contextual"],
            "user_initiated_topics": ["intermittent_fasting", "bench_press_goal", "delhi_trip", "shoulder_soreness"],
            "denied_modules": [],
        },
        "workout_state": None,
        "created_at": started_at,
        "updated_at": ended_at,
    }

    db["Conversation"].insert_one(doc)
    logger.info("Inserted Conversation 1 (standard): %s", str(CONV1_OID))


# ===================================================================
# E) Conversation 2 — Workout Session
# ===================================================================


def _build_speech_chunks_workout() -> list[dict]:
    """Build realistic transcript for a workout conversation (30+ turns).

    Pre-workout chat + full push day logging with set-by-set tracking.
    """
    base_time = CONVERSATION_2_TIME
    chunks = []
    seq = 0

    turns = [
        ("ai", "Hey Priya! How are you feeling for today's push day?"),
        ("user", "Feeling pretty good actually, had a decent sleep last night, about 7 hours."),
        ("ai", "Nice! How's your shoulder doing?"),
        ("user", "It's actually better today, barely notice it. Maybe a 2 out of 10."),
        ("ai", "Great to hear. Ready to start?"),
        ("user", "Yeah let's go."),
        ("ai", "Let's do it! What are you starting with?"),
        ("user", "Starting the treadmill."),
        ("ai", "Got it, treadmill started. Let me know when you're done."),
        ("user", "Done with the treadmill, did about 8 minutes."),
        ("ai", "Nice warmup. What's next?"),
        ("user", "Starting bench press."),
        ("ai", "Bench press, let's go. Tell me when you finish each set."),
        ("user", "Done with the first set, 8 reps at 50 kilos."),
        ("ai", "Solid. Set 1 logged."),
        ("user", "Done, 8 at 50."),
        ("ai", "Set 2 logged. How are you feeling?"),
        ("user", "Good. Done, 8 at 50."),
        ("ai", "Set 3 done. One more?"),
        ("user", "Last set, got 7 reps at 50."),
        ("ai", "Set 4 logged. 7 reps on the last set, still strong. What's next?"),
        ("user", "Starting incline dumbbell press."),
        ("ai", "Incline DB press, go for it."),
        ("user", "Done, 10 at 15 kilos."),
        ("ai", "Set 1 logged."),
        ("user", "Done, 10 at 15."),
        ("ai", "Set 2."),
        ("user", "Done, 10 at 15."),
        ("ai", "Set 3 done. Nice consistency."),
        ("user", "Had a protein shake between sets by the way."),
        ("ai", "Noted! Good to get that in during the session."),
        ("user", "Starting tricep pushdowns."),
        ("ai", "Tricep pushdowns, let's finish strong."),
        ("user", "Done, 15 reps."),
        ("ai", "Set 1 logged."),
        ("user", "Done, 15 reps."),
        ("ai", "Set 2."),
        ("user", "Done, 12 reps."),
        ("ai", "Set 3 logged. Anything else?"),
        ("user", "That's it, I'm done."),
        ("ai", "Great push day Priya! All logged. Have a good one."),
    ]

    for speaker, text in turns:
        chunks.append({
            "sequence_number": seq,
            "speaker": speaker,
            "text": text,
            "timestamp": base_time + timedelta(seconds=seq * 60),
            "duration_seconds": 2.5 if speaker == "ai" else 4.0,
            "classification": None if speaker == "ai" else "needs_llm",
        })
        seq += 1

    return chunks


def _seed_conversation_workout(db: Database, user_id: str) -> None:
    """Seed Conversation 2: workout session (5:00 PM IST / 11:30 UTC)."""
    chunks = _build_speech_chunks_workout()
    full_text = _build_full_text(chunks)

    started_at = CONVERSATION_2_TIME
    ended_at = CONVERSATION_2_TIME + timedelta(minutes=35)

    workout_state_text = (
        "CURRENT EXERCISE: (finished)\n\n"
        "COMPLETED:\n"
        "  - Treadmill Walk (8 min)\n"
        "  - Bench Press (set 1: 8 reps @ 50kg, set 2: 8 reps @ 50kg, "
        "set 3: 8 reps @ 50kg, set 4: 7 reps @ 50kg)\n"
        "  - Incline Dumbbell Press (set 1: 10 reps @ 15kg, set 2: 10 reps @ 15kg, "
        "set 3: 10 reps @ 15kg)\n"
        "  - Tricep Pushdowns (set 1: 15 reps, set 2: 15 reps, set 3: 12 reps)\n\n"
        "IN PROGRESS: (none)\n\n"
        "PENDING: (none)"
    )

    workout_state = {
        "phase": "ambient",
        "workout_mode": "ambient",
        "training_type_hint": "push",
        "routine_id": None,
        "current_block_index": 0,
        "current_exercise_index": 3,
        "blocks": [
            {
                "name": "Push Day",
                "status": "completed",
                "exercises": [
                    {
                        "name": "Treadmill Walk",
                        "started_at": started_at + timedelta(minutes=3),
                        "entries": [
                            {
                                "detail": "8 minutes",
                                "duration_seconds": 480.0,
                                "timestamp": started_at + timedelta(minutes=11),
                            },
                        ],
                        "notes": None,
                        "status": "completed",
                        "routine_step_id": None,
                        "is_planned": True,
                        "skipped": False,
                        "superset_group": None,
                        "target_description": None,
                    },
                    {
                        "name": "Bench Press",
                        "started_at": started_at + timedelta(minutes=12),
                        "entries": [
                            {"reps": 8, "weight": "50kg", "timestamp": started_at + timedelta(minutes=15)},
                            {"reps": 8, "weight": "50kg", "timestamp": started_at + timedelta(minutes=19)},
                            {"reps": 8, "weight": "50kg", "timestamp": started_at + timedelta(minutes=23)},
                            {"reps": 7, "weight": "50kg", "timestamp": started_at + timedelta(minutes=27)},
                        ],
                        "notes": None,
                        "status": "completed",
                        "routine_step_id": None,
                        "is_planned": True,
                        "skipped": False,
                        "superset_group": None,
                        "target_description": None,
                    },
                    {
                        "name": "Incline Dumbbell Press",
                        "started_at": started_at + timedelta(minutes=30),
                        "entries": [
                            {"reps": 10, "weight": "15kg", "timestamp": started_at + timedelta(minutes=33)},
                            {"reps": 10, "weight": "15kg", "timestamp": started_at + timedelta(minutes=37)},
                            {"reps": 10, "weight": "15kg", "timestamp": started_at + timedelta(minutes=41)},
                        ],
                        "notes": None,
                        "status": "completed",
                        "routine_step_id": None,
                        "is_planned": True,
                        "skipped": False,
                        "superset_group": None,
                        "target_description": None,
                    },
                    {
                        "name": "Tricep Pushdowns",
                        "started_at": started_at + timedelta(minutes=45),
                        "entries": [
                            {"reps": 15, "timestamp": started_at + timedelta(minutes=48)},
                            {"reps": 15, "timestamp": started_at + timedelta(minutes=52)},
                            {"reps": 12, "timestamp": started_at + timedelta(minutes=56)},
                        ],
                        "notes": None,
                        "status": "completed",
                        "routine_step_id": None,
                        "is_planned": True,
                        "skipped": False,
                        "superset_group": None,
                        "target_description": None,
                    },
                ],
            },
        ],
        "current_exercise": None,
        "total_entries": 11,
        "total_exercises": 4,
        "plans": [],
        "instructions": [],
        "rpe_education_done": False,
        "rpe_nudge_count": 0,
        "active_timer": None,
        "active_stopwatch": None,
        "tool_log": [],
        "end_trigger": "voice_command",
    }

    conversation_summary = (
        "User completed Push Day: Treadmill 8 min, Bench Press 4x8@50kg "
        "(last set 7 reps), Incline Dumbbell Press 3x10@15kg, Tricep "
        "Pushdowns 15/15/12 reps. Had a protein shake. Shoulder feeling "
        "better (2/10)."
    )

    doc = {
        "_id": CONV2_OID,
        "user_id": user_id,
        "status": "completed",
        "channel": "workout_session",
        "mode": "workout",
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_minutes": 35.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {
            "full_text": full_text,
            "speech_chunks": chunks,
            "total_chunks": len(chunks),
            "total_audio_seconds": len(chunks) * 3.25,
        },
        "pre_conversation_context": {
            "questions_generated": [
                {
                    "question_text": "How are you feeling for today's push day?",
                    "priority": 1,
                    "related_module": "training",
                    "related_pattern_id": None,
                    "was_asked": True,
                    "user_answered": True,
                },
                {
                    "question_text": "How's your shoulder doing?",
                    "priority": 2,
                    "related_module": "injury",
                    "related_pattern_id": None,
                    "was_asked": True,
                    "user_answered": True,
                },
            ],
            "conversation_opener": "Hey Priya! How are you feeling for today's push day?",
            "tone_guidance": "casual",
            "topics_to_avoid": [],
            "active_pattern_ids": [],
            "on_the_fly_insights": [],
        },
        "post_conversation": {
            "event_storage": {"status": "pending", "completed_at": None, "events_extracted": 0, "events_stored": 0, "event_ids": [], "modules_with_events": [], "errors": []},
            "pattern_activation": {"status": "pending", "completed_at": None, "patterns_checked": 0, "patterns_triggered": 0, "triggered_pattern_ids": [], "errors": []},
            "pattern_update": {"status": "pending", "completed_at": None, "patterns_surfaced": 0, "user_reactions": [], "errors": []},
            "memory_update": {"status": "pending", "completed_at": None, "modules_updated": [], "new_mentions_extracted": 0, "preferences_changed": [], "errors": []},
        },
        "metrics": {
            "user_messages_count": sum(1 for c in chunks if c["speaker"] == "user"),
            "ai_messages_count": sum(1 for c in chunks if c["speaker"] == "ai"),
            "questions_asked": 2,
            "questions_answered": 2,
            "topics_discussed": ["training", "sleep", "injury", "nutrition"],
            "user_initiated_topics": ["protein_shake"],
            "denied_modules": [],
        },
        "workout_state": workout_state,
        "workout_state_text": workout_state_text,
        "conversation_summary": conversation_summary,
        "created_at": started_at,
        "updated_at": ended_at,
    }

    db["Conversation"].insert_one(doc)
    logger.info("Inserted Conversation 2 (workout): %s", str(CONV2_OID))
