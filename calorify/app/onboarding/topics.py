"""
Onboarding topic definitions — the complete set of topics that need
to be covered during user onboarding.

These are constants — same for every user, never change at runtime.
The branching logic and LLM instructions are defined here so that
the question engine and extraction pipeline know exactly what to
capture and how.

Two channels:
- UI onboarding (8 topics): captured in the signup form — name, age,
  gender, sport, experience, frequency, sleep habits, upcoming events.
- Voice onboarding (7 topics): captured during the first voice
  conversation — recent training, recent sleep, current soreness,
  current injuries, current wellness, recent alcohol, menstrual
  confirmation.  These create real events (with logged_via=ONBOARDING)
  so the recovery engine has data to work with from day 1.
"""

from __future__ import annotations

from typing import Any


# ---------------------------------------------------------------------------
# Topic Categories
# ---------------------------------------------------------------------------

CATEGORY_GENERAL = "general"
CATEGORY_TRAINING = "training"
CATEGORY_RECOVERY = "recovery"
CATEGORY_CONTEXT = "context"

# ---------------------------------------------------------------------------
# Topic split: UI onboarding vs voice onboarding
# ---------------------------------------------------------------------------
#
# UI onboarding topics are captured during the signup form flow — simple
# fields that work as MCQ/dropdowns/sliders. These are marked complete
# by POST /v2/users/me/onboarding/profile and stored on the User document.
#
# Voice onboarding topics capture concrete recent data during the first
# voice conversation. Instead of abstract self-assessments ("how fast
# do you recover?"), we ask about actual recent days ("what did you
# train this week? how did you sleep?"). The extracted data is written
# as real events to seed the recovery engine and other workflows.

UI_ONBOARDING_TOPICS = {
    "name", "age", "gender",
    "sport_type", "training_experience", "training_frequency",
    "sleep_habits", "upcoming_events",
}

VOICE_ONBOARDING_TOPICS = {
    "recent_training", "recent_sleep", "current_soreness",
    "current_injuries", "current_wellness", "recent_alcohol",
    "menstrual_confirmation",
}

# Legacy aliases — used by OnboardingState.check_completion()
GENERAL_REQUIRED_TOPICS = {"name", "age", "gender"}

# Recovery engine needs both UI topics (sport/experience/frequency) and
# voice topics (recent training/sleep/soreness/wellness). The voice-only
# subset is what the voice onboarding conversation will capture; the UI
# subset is pre-filled from the signup form.
RECOVERY_REQUIRED_TOPICS = {
    # From UI onboarding
    "sport_type", "training_experience", "training_frequency",
    "sleep_habits",
    # From voice onboarding — concrete recent data
    "recent_training", "recent_sleep",
    "current_soreness", "current_wellness",
}

# Topics that are optional (enrich but don't block)
OPTIONAL_TOPICS = {
    "current_injuries", "recent_alcohol",
    "upcoming_events", "menstrual_confirmation",
}


# ---------------------------------------------------------------------------
# Topic Definitions
# ---------------------------------------------------------------------------

ONBOARDING_TOPICS: list[dict[str, Any]] = [
    # ===== GENERAL (UI only — included for completeness) =====
    {
        "topic_id": "name",
        "category": CATEGORY_GENERAL,
        "display_name": "Name",
        "capture_fields": ["preferred_name"],
        "capture_instruction": (
            "Ask what the user would like to be called. Accept whatever "
            "they say — first name, nickname, anything. One question, "
            "move on."
        ),
        "completed_when": "Any name is provided.",
        "skip_if": None,
        "branch_rules": None,
        "priority": 1,
        "maps_to": {
            "voice_ai_memory": "user_profile.preferred_name",
        },
    },
    {
        "topic_id": "age",
        "category": CATEGORY_GENERAL,
        "display_name": "Age",
        "capture_fields": ["age"],
        "capture_instruction": (
            "Ask their age. If they give a range ('late twenties'), "
            "accept the midpoint. Don't probe further."
        ),
        "completed_when": "Any reasonable number is provided.",
        "skip_if": None,
        "branch_rules": None,
        "priority": 2,
        "maps_to": {
            "voice_ai_memory": "user_profile.age",
        },
    },
    {
        "topic_id": "gender",
        "category": CATEGORY_GENERAL,
        "display_name": "Gender",
        "capture_fields": ["gender"],
        "capture_instruction": (
            "Ask their gender. Keep it simple and natural. Don't make it "
            "a big deal. If they say 'guy' or 'man' → male. If they say "
            "'girl' or 'woman' → female."
        ),
        "completed_when": "Gender identified as male, female, or other.",
        "skip_if": None,
        "branch_rules": {
            "if_female": "menstrual_confirmation topic becomes eligible",
        },
        "priority": 3,
        "maps_to": {
            "voice_ai_memory": "user_profile.gender",
        },
    },

    # ===== TRAINING (UI) =====
    {
        "topic_id": "sport_type",
        "category": CATEGORY_TRAINING,
        "display_name": "Sport / Activity Type",
        "capture_fields": ["primary_activity", "secondary_activities"],
        "capture_instruction": (
            "Ask what they mainly do for training. Accept broad answers "
            "('gym', 'running') or specific ones ('powerlifting', "
            "'CrossFit', 'marathon training'). If they mention multiple "
            "activities, capture all of them."
        ),
        "completed_when": "At least one activity is identified.",
        "skip_if": None,
        "branch_rules": None,
        "priority": 4,
        "maps_to": {
            "voice_ai_memory": "preferences.training.training_style",
            "recovery_fingerprint": "sport_category",
        },
    },
    {
        "topic_id": "training_experience",
        "category": CATEGORY_TRAINING,
        "display_name": "Training Experience",
        "capture_fields": ["years_training", "training_age_level"],
        "capture_instruction": (
            "Ask how long they've been training consistently. "
            "Accept approximate answers ('about 2 years', "
            "'since college')."
        ),
        "completed_when": (
            "We can classify as beginner (<1 year), intermediate (1-4), "
            "advanced (4-8), or elite (8+)."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 5,
        "maps_to": {
            "voice_ai_memory": "user_profile.training_experience_years",
            "recovery_fingerprint": "training_age",
        },
    },
    {
        "topic_id": "training_frequency",
        "category": CATEGORY_TRAINING,
        "display_name": "Training Frequency",
        "capture_fields": ["days_per_week"],
        "capture_instruction": (
            "Ask how many days per week they typically train."
        ),
        "completed_when": "Approximate days/week is known.",
        "skip_if": None,
        "branch_rules": None,
        "priority": 6,
        "maps_to": {
            "voice_ai_memory": "preferences.training.sessions_per_week",
            "recovery_fingerprint": "chronic_load_baseline",
        },
    },

    # ===== RECOVERY (UI) =====
    {
        "topic_id": "sleep_habits",
        "category": CATEGORY_RECOVERY,
        "display_name": "Sleep Habits",
        "capture_fields": ["typical_hours", "sleep_quality_perception"],
        "capture_instruction": (
            "Ask about their typical sleep — how many hours and whether "
            "they generally sleep well."
        ),
        "completed_when": "Approximate hours and general quality sense.",
        "skip_if": None,
        "branch_rules": None,
        "priority": 7,
        "maps_to": {
            "voice_ai_memory": "preferences.sleep.typical_hours",
        },
    },

    # ===== CONTEXT (UI) =====
    {
        "topic_id": "upcoming_events",
        "category": CATEGORY_CONTEXT,
        "display_name": "Upcoming Events",
        "capture_fields": ["event_name", "event_date"],
        "capture_instruction": (
            "Ask if they're preparing for anything specific coming up "
            "— a race, competition, event, or goal with a deadline."
        ),
        "completed_when": "Either 'no' or event + approximate date.",
        "skip_if": None,
        "branch_rules": None,
        "priority": 8,
        "maps_to": {
            "recovery_fingerprint": "peak_day_target",
        },
    },

    # =================================================================
    # VOICE ONBOARDING TOPICS — Concrete recent data capture
    # =================================================================
    # These are asked during the first voice conversation. Instead of
    # abstract self-assessments, they capture actual recent days' data
    # and create real events with logged_via=ONBOARDING.

    {
        "topic_id": "recent_training",
        "category": CATEGORY_TRAINING,
        "display_name": "Recent training sessions",
        "capture_fields": ["sessions"],
        "capture_instruction": (
            "Ask the user to walk you through their training over the "
            "last week. Start from the most recent session and work "
            "backwards. For each session, capture: what day, what type "
            "of training (strength/cardio/sport), what muscle groups or "
            "activity, roughly how hard it was (descriptive — 'tough', "
            "'easy', 'moderate'), and roughly how long. Don't push for "
            "set/rep/weight detail — this is a quick recap, not a full "
            "log. If the user can only remember 2-3 sessions, that's "
            "fine. Accept vague answers like 'I did a push day' without "
            "drilling for exercise lists."
        ),
        "completed_when": (
            "User has described at least one training session from the "
            "past 7 days, or explicitly stated they haven't trained "
            "recently."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 9,
        "maps_to": {
            "event_collection": "TrainingEvent",
            "logged_via": "onboarding",
        },
    },
    {
        "topic_id": "recent_sleep",
        "category": CATEGORY_RECOVERY,
        "display_name": "Recent sleep",
        "capture_fields": ["nights"],
        "capture_instruction": (
            "Ask about sleep over the last 2-3 nights. For each night, "
            "capture roughly how many hours and whether they slept well "
            "or poorly. Natural phrasing: 'How have you been sleeping "
            "the last couple of nights?' Accept vague answers like "
            "'pretty well, about 7 hours' — don't push for exact "
            "bedtime/wake time or disruption details."
        ),
        "completed_when": (
            "User has described at least last night's sleep."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 10,
        "maps_to": {
            "event_collection": "SleepEvent",
            "logged_via": "onboarding",
        },
    },
    {
        "topic_id": "current_soreness",
        "category": CATEGORY_RECOVERY,
        "display_name": "Current soreness",
        "capture_fields": ["overall_soreness", "soreness_areas"],
        "capture_instruction": (
            "Ask if anything is sore or tight right now. If yes, "
            "capture which body parts and how bad (mild/moderate/severe). "
            "Natural phrasing: 'Anything sore or feeling beat up right "
            "now?' This is about current muscle soreness from training, "
            "not injuries."
        ),
        "completed_when": (
            "User has either reported soreness areas or said they're "
            "not sore."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 11,
        "maps_to": {
            "event_collection": "RecoveryCheckin",
            "logged_via": "onboarding",
        },
    },
    {
        "topic_id": "current_injuries",
        "category": CATEGORY_RECOVERY,
        "display_name": "Active injuries",
        "capture_fields": ["injuries"],
        "capture_instruction": (
            "Ask if they have any injuries or problem areas they're "
            "dealing with. If yes, capture: which body part, how long "
            "it's been an issue, and how painful (mild/moderate/severe). "
            "Natural phrasing: 'Any injuries or areas that have been "
            "bothering you?' Distinguish from soreness — injuries are "
            "ongoing issues, not yesterday's DOMS."
        ),
        "completed_when": (
            "User has either described an injury or confirmed they "
            "have none."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 12,
        "maps_to": {
            "event_collection": "InjuryEvent",
            "logged_via": "onboarding",
        },
    },
    {
        "topic_id": "current_wellness",
        "category": CATEGORY_RECOVERY,
        "display_name": "Current energy and stress",
        "capture_fields": ["energy_level", "stress_level", "mood"],
        "capture_instruction": (
            "Ask how they're feeling overall — energy level and whether "
            "life is stressful right now. Natural phrasing: 'How's your "
            "energy been lately? Things pretty chill or anything "
            "stressful going on?' Accept descriptive answers — the "
            "extraction LLM will map to 1-10 scales."
        ),
        "completed_when": (
            "User has given any indication of their energy or stress "
            "state."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 13,
        "maps_to": {
            "event_collections": ["EnergyEvent", "MentalStateEvent"],
            "logged_via": "onboarding",
        },
    },
    {
        "topic_id": "recent_alcohol",
        "category": CATEGORY_CONTEXT,
        "display_name": "Recent alcohol",
        "capture_fields": ["drinks"],
        "capture_instruction": (
            "Casually ask if they've had any drinks in the last couple "
            "of days. Natural phrasing: 'Any drinks in the last day or "
            "two?' If yes, roughly how many. Don't push for detail — "
            "'a couple beers last night' is enough. If they say no, "
            "move on immediately."
        ),
        "completed_when": (
            "User has confirmed or denied recent alcohol."
        ),
        "skip_if": None,
        "branch_rules": None,
        "priority": 14,
        "maps_to": {
            "event_collection": "AlcoholEvent",
            "logged_via": "onboarding",
        },
    },
    {
        "topic_id": "menstrual_confirmation",
        "category": CATEGORY_CONTEXT,
        "display_name": "Cycle phase confirmation",
        "capture_fields": ["current_phase", "last_period_confirmation"],
        "capture_instruction": (
            "If the user enabled cycle tracking during signup, briefly "
            "confirm where they are in their cycle. Natural phrasing: "
            "'You mentioned you track your cycle — are you on your "
            "period right now, or where roughly are you?' Accept vague "
            "answers ('I'm about mid-cycle'). If they provided a last "
            "period date during signup, this may already be computed — "
            "just confirm."
        ),
        "completed_when": (
            "User has confirmed or corrected their cycle phase."
        ),
        "skip_if": (
            "gender is not female OR tracks_menstrual_cycle is false"
        ),
        "branch_rules": None,
        "priority": 15,
        "maps_to": {
            "event_collection": "MenstrualCycleEvent",
            "logged_via": "onboarding",
        },
    },
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def get_topic_by_id(topic_id: str) -> dict[str, Any] | None:
    """Get a topic definition by its ID."""
    for topic in ONBOARDING_TOPICS:
        if topic["topic_id"] == topic_id:
            return topic
    return None


def get_topics_by_category(category: str) -> list[dict[str, Any]]:
    """Get all topics in a category."""
    return [t for t in ONBOARDING_TOPICS if t["category"] == category]


def get_required_topic_ids() -> set[str]:
    """Get IDs of all required topics (general + recovery required)."""
    return GENERAL_REQUIRED_TOPICS | RECOVERY_REQUIRED_TOPICS


def get_voice_topic_ids() -> list[str]:
    """Get voice onboarding topic IDs in priority order."""
    return [
        t["topic_id"]
        for t in ONBOARDING_TOPICS
        if t["topic_id"] in VOICE_ONBOARDING_TOPICS
    ]


def get_all_topic_ids() -> list[str]:
    """Get all topic IDs in priority order."""
    return [t["topic_id"] for t in ONBOARDING_TOPICS]


def get_topics_for_prompt() -> str:
    """Format all topics as a text block for LLM prompts."""
    lines = []
    for topic in ONBOARDING_TOPICS:
        lines.append(f"\nTOPIC: {topic['topic_id']} ({topic['display_name']})")
        lines.append(f"  Category: {topic['category']}")
        lines.append(f"  Capture: {', '.join(topic['capture_fields'])}")
        lines.append(f"  Instruction: {topic['capture_instruction']}")
        lines.append(f"  Complete when: {topic['completed_when']}")
        if topic["skip_if"]:
            lines.append(f"  Skip if: {topic['skip_if']}")
        if topic["branch_rules"]:
            for rule_key, rule_val in topic["branch_rules"].items():
                lines.append(f"  Branch ({rule_key}): {rule_val}")
    return "\n".join(lines)
