"""
Seed data for Onboarding tests.

Five conversation scenarios with dummy transcripts:

1. Full onboarding — user answers all 13 topics in one conversation.
2. Partial onboarding — user answers 8 topics, skips/misses the rest.
3. Minimal onboarding — user gives only name, age, gender (3 topics).
4. Verbose onboarding — user dumps everything in 2-3 long sentences.
5. Evasive onboarding — user dodges some questions, declines to answer.

Each scenario creates a Conversation document with a realistic transcript
and a VoiceAIMemory + OnboardingState for the user.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from bson import ObjectId
from pymongo.database import Database

logger = logging.getLogger(__name__)

NOW = datetime(2026, 3, 26, 8, 0, 0, tzinfo=timezone.utc)

# User IDs
FULL_USER_ID = "test_onboarding_full_001"
PARTIAL_USER_ID = "test_onboarding_partial_001"
MINIMAL_USER_ID = "test_onboarding_minimal_001"
VERBOSE_USER_ID = "test_onboarding_verbose_001"
EVASIVE_USER_ID = "test_onboarding_evasive_001"

# Conversation IDs
FULL_CONV_OID = ObjectId()
PARTIAL_CONV_OID = ObjectId()
MINIMAL_CONV_OID = ObjectId()
VERBOSE_CONV_OID = ObjectId()
EVASIVE_CONV_OID = ObjectId()


def _create_base_docs(db: Database, user_id: str) -> None:
    """Create VoiceAIMemory and OnboardingState for a user."""
    # VoiceAIMemory
    db["VoiceAIMemory"].insert_one({
        "user_id": user_id,
        "user_profile": {},
        "preferences": {},
        "goals": {"specific_goals": []},
        "recent_mentions": [],
        "onboarding": {
            "completed": False,
            "initial_data_collected": {
                "gender": False, "goals": False,
                "dietary_preferences": False, "training_background": False,
                "sleep_habits": False, "menstrual_cycle_info": False,
            },
        },
        "created_at": NOW,
        "updated_at": NOW,
    })

    # OnboardingState
    from calorify.app.onboarding.schema import OnboardingState
    state = OnboardingState.create_for_user(user_id)
    db["OnboardingState"].insert_one(state.to_mongo())


def _build_chunks(turns: list[tuple[str, str]], base_time: datetime) -> list[dict]:
    """Build speech chunks from (speaker, text) tuples."""
    chunks = []
    for i, (speaker, text) in enumerate(turns):
        chunks.append({
            "sequence_number": i,
            "speaker": speaker,
            "text": text,
            "timestamp": base_time + timedelta(seconds=i * 15),
            "duration_seconds": 4.0 if speaker == "user" else 3.0,
            "classification": None if speaker == "ai" else "needs_llm",
        })
    return chunks


def _build_full_text(chunks: list[dict]) -> str:
    lines = []
    for c in chunks:
        role = "AI" if c["speaker"] == "ai" else "User"
        lines.append(f"{role}: {c['text']}")
    return "\n".join(lines)


def _insert_conversation(
    db: Database,
    conv_oid: ObjectId,
    user_id: str,
    chunks: list[dict],
) -> None:
    """Insert a Conversation document."""
    full_text = _build_full_text(chunks)
    db["Conversation"].insert_one({
        "_id": conv_oid,
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "onboarding",
        "started_at": NOW,
        "ended_at": NOW + timedelta(minutes=5),
        "duration_minutes": 5.0,
        "user_timezone": "America/New_York",
        "transcript": {
            "full_text": full_text,
            "speech_chunks": chunks,
            "total_chunks": len(chunks),
        },
        "post_conversation": {
            "event_storage": {"status": "pending"},
            "pattern_activation": {"status": "pending"},
            "pattern_update": {"status": "pending"},
            "memory_update": {"status": "pending"},
        },
        "created_at": NOW,
        "updated_at": NOW,
    })


# ===================================================================
# Scenario 1: Full Onboarding
# ===================================================================

def seed_full_onboarding(db: Database) -> None:
    """User answers all 13 topics comprehensively."""
    _create_base_docs(db, FULL_USER_ID)

    turns = [
        ("ai", "Hey there! Welcome to CalorifyAI. I'd love to learn a bit about you so I can help you better. What should I call you?"),
        ("user", "I'm Sarah. I'm 28 years old and I'm a woman."),
        ("ai", "Nice to meet you Sarah! So tell me, what kind of training do you do?"),
        ("user", "I do a PPL split at the gym — push pull legs. Been doing it consistently for about 3 years now. I train 5 days a week, sometimes 6 if I'm feeling good."),
        ("ai", "That's solid consistency! How hard do you usually push in your sessions?"),
        ("user", "I'd say I push pretty hard. Most sessions I'm at like an 8 out of 10 effort. I like to leave maybe one rep in the tank but I definitely push myself."),
        ("ai", "Got it. How's your sleep been?"),
        ("user", "Sleep is okay, I usually get about 7 hours. I sleep pretty well most nights, maybe one bad night a week."),
        ("ai", "And after a hard session, how long until you feel ready to go hard again?"),
        ("user", "Usually about 2 days. If I do heavy legs on Monday I'm usually good to go again by Wednesday."),
        ("ai", "Any injuries or areas that bother you right now?"),
        ("user", "My right shoulder has been a bit tight lately, nothing major but I notice it on pressing movements. Maybe a 3 out of 10."),
        ("ai", "I'll keep that in mind. Where are you at with your training right now — pushing hard or more maintaining?"),
        ("user", "I'd say I'm maintaining right now. Just keeping things steady, not trying to push any new PRs at the moment."),
        ("ai", "Any competitions or events coming up?"),
        ("user", "Nah, nothing specific planned right now."),
        ("ai", "Last thing — do you want to track your menstrual cycle? It can affect energy and recovery."),
        ("user", "Yeah sure, that would be helpful. My last period started about 10 days ago."),
        ("ai", "Perfect, I've got a great picture of where you are. Let's get started with tracking!"),
    ]

    chunks = _build_chunks(turns, NOW)
    _insert_conversation(db, FULL_CONV_OID, FULL_USER_ID, chunks)
    logger.info("Seeded full onboarding for user %s", FULL_USER_ID)


# ===================================================================
# Scenario 2: Partial Onboarding
# ===================================================================

def seed_partial_onboarding(db: Database) -> None:
    """User answers 8 topics, conversation ends before covering the rest.
    Covers: name, age, gender, sport, experience, frequency, sleep, injuries.
    Misses: intensity, recovery speed, training phase, events, menstrual.
    """
    _create_base_docs(db, PARTIAL_USER_ID)

    turns = [
        ("ai", "Hey! Welcome. I'd love to learn about you. What should I call you?"),
        ("user", "I'm Marcus, 32, male."),
        ("ai", "Great Marcus! What kind of training do you do?"),
        ("user", "I'm a runner. Been doing it seriously for about 6 years. I run 6 days a week — mix of easy runs, tempo, intervals, and a long run on weekends."),
        ("ai", "Impressive dedication! How's your sleep?"),
        ("user", "I sleep well, about 7 and a half hours most nights. Pretty consistent."),
        ("ai", "Any injuries right now?"),
        ("user", "No, I'm feeling pretty good actually. No injuries."),
        ("ai", "That's great to hear. How about—"),
        ("user", "Hey sorry I actually have to run, can we continue this later?"),
        ("ai", "Of course! We can pick up where we left off next time. Have a good one Marcus!"),
    ]

    chunks = _build_chunks(turns, NOW)
    _insert_conversation(db, PARTIAL_CONV_OID, PARTIAL_USER_ID, chunks)
    logger.info("Seeded partial onboarding for user %s", PARTIAL_USER_ID)


# ===================================================================
# Scenario 3: Minimal Onboarding
# ===================================================================

def seed_minimal_onboarding(db: Database) -> None:
    """User gives bare minimum — name, age, gender. Wants to skip everything else.
    Only general onboarding should complete. Recovery should NOT complete.
    """
    _create_base_docs(db, MINIMAL_USER_ID)

    turns = [
        ("ai", "Hey there! Welcome. Let me learn a bit about you. What's your name?"),
        ("user", "Jake. I'm 24. I'm a guy."),
        ("ai", "Cool Jake! What kind of training—"),
        ("user", "Can we just start? I'll tell you stuff as we go."),
        ("ai", "Absolutely, no problem! We can figure everything out as we go. Whenever you're ready for your first check-in, just call me."),
    ]

    chunks = _build_chunks(turns, NOW)
    _insert_conversation(db, MINIMAL_CONV_OID, MINIMAL_USER_ID, chunks)
    logger.info("Seeded minimal onboarding for user %s", MINIMAL_USER_ID)


# ===================================================================
# Scenario 4: Verbose Onboarding
# ===================================================================

def seed_verbose_onboarding(db: Database) -> None:
    """User dumps a ton of info in just 2-3 long responses.
    Covers most topics without being asked individually.
    """
    _create_base_docs(db, VERBOSE_USER_ID)

    turns = [
        ("ai", "Hey! Welcome to CalorifyAI. Tell me about yourself!"),
        ("user", "Hi! I'm Emma, 26, female. I've been doing CrossFit for about a year and a half now at a local box. I go 5 times a week, sometimes 4 if I'm beat. The sessions are pretty intense — lots of heavy lifting mixed with metcons. I usually push hard, probably RPE 8 or 9 most sessions. I sleep about 6 and a half hours which I know isn't enough but it's hard with my schedule."),
        ("ai", "Wow, that's a lot of great info Emma! How quickly do you usually bounce back after a tough WOD?"),
        ("user", "Hmm, usually takes me about 2 days to feel fully ready again. But honestly my right shoulder has been bugging me for weeks — nothing terrible, just tight on overhead stuff. I'm not in any specific training block, just maintaining. Oh and no competitions coming up. Also yes I'd love to track my cycle — my last period was about 5 days ago."),
        ("ai", "Perfect, I've got everything I need. You gave me a really complete picture. Let's start tracking!"),
    ]

    chunks = _build_chunks(turns, NOW)
    _insert_conversation(db, VERBOSE_CONV_OID, VERBOSE_USER_ID, chunks)
    logger.info("Seeded verbose onboarding for user %s", VERBOSE_USER_ID)


# ===================================================================
# Scenario 5: Evasive Onboarding
# ===================================================================

def seed_evasive_onboarding(db: Database) -> None:
    """User dodges some questions, gives vague answers to others.
    Covers: name (vague), gender, sport (vague), frequency.
    Dodges: age, experience, intensity, sleep, recovery speed.
    """
    _create_base_docs(db, EVASIVE_USER_ID)

    turns = [
        ("ai", "Hey! Welcome. What should I call you?"),
        ("user", "Just call me Chris."),
        ("ai", "Hey Chris! How old are you?"),
        ("user", "I'd rather not say, if that's okay."),
        ("ai", "No problem at all. Are you male or female?"),
        ("user", "I'm a guy."),
        ("ai", "Cool. What kind of training do you do?"),
        ("user", "I go to the gym. Just general stuff, you know."),
        ("ai", "How many days a week do you usually go?"),
        ("user", "Like 3 or 4, depends on the week."),
        ("ai", "And how long have you been—"),
        ("user", "Look I don't really want to go through a whole questionnaire. Can we just start using the app?"),
        ("ai", "Of course! We'll learn more about you as we go. No pressure at all. Whenever you're ready to check in, I'm here."),
    ]

    chunks = _build_chunks(turns, NOW)
    _insert_conversation(db, EVASIVE_CONV_OID, EVASIVE_USER_ID, chunks)
    logger.info("Seeded evasive onboarding for user %s", EVASIVE_USER_ID)


# ===================================================================
# Main Entry
# ===================================================================

def seed_all(db: Database) -> dict[str, str]:
    """Seed all 5 onboarding scenarios."""
    seed_full_onboarding(db)
    seed_partial_onboarding(db)
    seed_minimal_onboarding(db)
    seed_verbose_onboarding(db)
    seed_evasive_onboarding(db)

    return {
        "full": FULL_USER_ID,
        "partial": PARTIAL_USER_ID,
        "minimal": MINIMAL_USER_ID,
        "verbose": VERBOSE_USER_ID,
        "evasive": EVASIVE_USER_ID,
    }
