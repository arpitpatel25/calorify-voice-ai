"""
End-to-end test for the Question Engine pipeline.

Runs the full 5-phase pipeline against a test database with seeded dummy data.

Supports multiple personas:
  - "arjun" (default): Casual gym-goer, 2nd call of the day, recovering knee injury
  - "vikram": Triathlete, multiple workouts/day, complex supplement stack, recovery-focused

Usage:
    # From the project root (calorify_ai/):
    # 1. Ensure .env has MongoDB creds + OPENAI_API_KEY
    # 2. Run:
    python -m calorify.voice.question_engine.tests.test_pipeline

    # Vikram persona, scenario 1 (first call, 11 AM):
    python -m calorify.voice.question_engine.tests.test_pipeline --persona vikram

    # Vikram persona, scenario 2 (second call, 3 PM):
    python -m calorify.voice.question_engine.tests.test_pipeline --persona vikram --scenario 2

    # Seed only (inspect data, no LLM calls):
    python -m calorify.voice.question_engine.tests.test_pipeline --seed-only

    # Run phases 1-4 only (no LLM, shows raw intents):
    python -m calorify.voice.question_engine.tests.test_pipeline --no-llm

    # Clean up test DB:
    python -m calorify.voice.question_engine.tests.test_pipeline --cleanup-only
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Override DB settings BEFORE any calorify imports so the pipeline
# talks to the test database, not dev/prod.
# ---------------------------------------------------------------------------
os.environ["DB_NAME"] = "calorify"
os.environ["STAGE"] = "arpit_test"

# ---------------------------------------------------------------------------
# Register all 16 modules (triggers registry.register() in each __init__.py)
# ---------------------------------------------------------------------------
import calorify.app.nutrition  # noqa: F401
import calorify.app.sleep  # noqa: F401
import calorify.app.training  # noqa: F401
import calorify.app.supplements  # noqa: F401
import calorify.app.caffeine  # noqa: F401
import calorify.app.alcohol  # noqa: F401
import calorify.app.competition  # noqa: F401
import calorify.app.recovery  # noqa: F401
import calorify.app.energy  # noqa: F401
import calorify.app.mental_state  # noqa: F401
import calorify.app.menstrual_cycle  # noqa: F401
import calorify.app.illness  # noqa: F401
import calorify.app.injury  # noqa: F401
import calorify.app.contextual  # noqa: F401
import calorify.app.body_composition  # noqa: F401
import calorify.app.hunger_satiety  # noqa: F401

import re

from calorify.voice.question_engine.tests.conftest import (
    TEST_DB_NAME,
    TEST_USER_ID,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.voice.question_engine.tests.seed import seed_all as seed_arjun
from calorify.voice.question_engine.tests.seed_vikram import seed_all as seed_vikram

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Persona configurations
# ---------------------------------------------------------------------------

VIKRAM_USER_ID = "test_user_vikram_001"

PERSONA_CONFIG = {
    "arjun": {
        "user_id": TEST_USER_ID,
        "seed_fn": seed_arjun,
        "mode": "standard",
        "description": "Casual gym-goer, 2nd call of day, recovering knee injury",
    },
    "vikram": {
        "user_id": VIKRAM_USER_ID,
        "seed_fn": seed_vikram,
        "mode": "standard",  # scenario 1 default
        "description": "Triathlete, first call of day, 11 AM Saturday",
    },
}


# ===================================================================
# Seed
# ===================================================================


def run_seed(db, persona: dict) -> None:
    """Seed the test database with dummy data."""
    user_id = persona["user_id"]
    seed_fn = persona["seed_fn"]
    logger.info("Seeding test data for user: %s", user_id)
    counts = seed_fn(db, user_id)
    total = sum(counts.values())
    logger.info("Seeded %d total documents across %d collections", total, len(counts))
    for collection, count in sorted(counts.items()):
        if count > 0:
            logger.info("  %s: %d documents", collection, count)

    # Scenario 2: inject today's morning conversation
    if persona.get("scenario") == 2 and persona.get("name") == "vikram":
        _seed_scenario2_conversation(db, user_id)


def _ist_to_utc(hour: int, minute: int = 0) -> datetime:
    """Return a UTC datetime for today at the given IST hour."""
    from datetime import timedelta
    base = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    ist_offset = timedelta(hours=5, minutes=30)
    return base + timedelta(hours=hour, minutes=minute) - ist_offset


def _seed_scenario2_conversation(db, user_id: str) -> None:
    """Add today's morning call for Vikram Scenario 2.

    Simulates that the 11 AM call already happened and covered:
    sleep, training (AM cycling), nutrition (breakfast + post-ride meal),
    caffeine (morning espresso), supplements (morning stack), competition.
    """
    doc = {
        "user_id": user_id,
        "status": "completed",
        "channel": "voice_call",
        "mode": "standard",
        "started_at": _ist_to_utc(11, 0),
        "ended_at": _ist_to_utc(11, 12),
        "duration_minutes": 12.0,
        "user_timezone": "Asia/Kolkata",
        "transcript": {"full_text": "", "speech_chunks": [], "total_chunks": 0},
        "pre_conversation_context": {
            "questions_generated": [
                {"question_text": "How did you sleep last night?", "priority": 1,
                 "related_module": "sleep", "was_asked": True, "user_answered": True},
                {"question_text": "How was the long ride this morning?", "priority": 2,
                 "related_module": "training", "was_asked": True, "user_answered": True},
                {"question_text": "What did you have for breakfast?", "priority": 3,
                 "related_module": "nutrition", "was_asked": True, "user_answered": True},
                {"question_text": "Morning espresso and supplements?", "priority": 4,
                 "related_module": "caffeine", "was_asked": True, "user_answered": True},
                {"question_text": "Morning supplements taken?", "priority": 5,
                 "related_module": "supplements", "was_asked": True, "user_answered": True},
                {"question_text": "How's the race prep going?", "priority": 6,
                 "related_module": "competition", "was_asked": True, "user_answered": True},
            ],
        },
        "post_conversation": {},
        "metrics": {
            "user_messages_count": 6,
            "ai_messages_count": 6,
            "questions_asked": 6,
            "questions_answered": 6,
            "topics_discussed": [
                "sleep", "training", "nutrition", "caffeine", "supplements", "competition",
            ],
            "user_initiated_topics": [],
            "denied_modules": [],
        },
        "created_at": _ist_to_utc(11, 0),
        "updated_at": _ist_to_utc(11, 12),
    }
    db["Conversation"].insert_one(doc)
    logger.info("Scenario 2: Injected today's morning conversation (11 AM)")


# ===================================================================
# Full pipeline (via build_pre_conversation_context)
# ===================================================================


def run_full_pipeline(db, persona: dict) -> None:
    """Run the full pre-conversation pipeline including LLM phases."""
    # Monkey-patch get_db to return our test DB
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.voice.pre_conversation_context import build_pre_conversation_context

    user_id = persona["user_id"]
    mode = persona["mode"]

    logger.info("=" * 70)
    logger.info("Running FULL pre-conversation pipeline for user: %s", user_id)
    logger.info("=" * 70)

    ctx = build_pre_conversation_context(
        user_id=user_id,
        mode=mode,
        db=db,
    )

    _print_pre_conversation_context(ctx)


def _print_pre_conversation_context(ctx) -> None:
    """Pretty-print the pre-conversation context result."""
    logger.info("--- Pre-Conversation Context ---")
    logger.info("Mode: %s", ctx.mode)

    if ctx.user:
        logger.info("User: %s (goal: %s)", ctx.user.preferred_name, ctx.user.primary_goal)

    if ctx.conversation_opener:
        logger.info("Opener: %s", ctx.conversation_opener)

    if ctx.tone_guidance:
        logger.info("Tone guidance: %s", ctx.tone_guidance)

    if ctx.topics_to_avoid:
        logger.info("Topics to avoid: %s", ctx.topics_to_avoid)

    logger.info("")
    logger.info("--- Generated Questions (%d) ---", len(ctx.questions))
    for i, q in enumerate(ctx.questions, 1):
        logger.info(
            "  Q%d [P%d] (%s): %s",
            i,
            q.priority,
            q.related_module or "general",
            q.question_text,
        )
        if q.related_pattern_id:
            logger.info("       Pattern: %s", q.related_pattern_id)
        if q.follow_up_on:
            logger.info("       Follow-up on: %s", q.follow_up_on)

    if ctx.brief_facts:
        logger.info("")
        logger.info("--- Brief Facts ---")
        bf = ctx.brief_facts
        if bf.last_workout:
            logger.info("  Last workout: %s (%s)", bf.last_workout.type, bf.last_workout.date)
        if bf.last_sleep:
            logger.info("  Last sleep: %sh, quality %s (%s)", bf.last_sleep.hours, bf.last_sleep.quality, bf.last_sleep.date)
        if bf.active_illness:
            logger.info("  Active illness: %s (%s)", bf.active_illness.type, bf.active_illness.severity)
        if bf.active_injury:
            logger.info("  Active injury: %s (pain %s/10)", bf.active_injury.body_part, bf.active_injury.pain_level)
        if bf.recent_mentions_summary:
            logger.info("  Recent mentions: %s", bf.recent_mentions_summary)

    if ctx.active_pattern_summaries:
        logger.info("")
        logger.info("--- Active Patterns ---")
        for p in ctx.active_pattern_summaries:
            logger.info("  %s: %s", p.pattern_name, p.what_to_watch_for)
            logger.info("    Guidance: %s", p.guidance_to_surface)


# ===================================================================
# Phases 1-4 only (no LLM — shows raw intents)
# ===================================================================


def run_no_llm(db, persona: dict) -> None:
    """Run phases 1-4 only: module gaps, pattern tracking, situational, memory followups.

    Skips phases 2, 3, 5 (LLM-dependent) and shows raw intents from
    code-based phases plus dedup/merge/priority results.
    """
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.voice.pre_conversation_context import (
        _fetch_active_patterns,
        _fetch_module_memories,
        _fetch_recent_events,
    )
    from calorify.voice.question_engine.engine import _run_module_gap_checks
    from calorify.voice.question_engine.pattern_tracking import check_pattern_data_points
    from calorify.voice.question_engine.question_intents import (
        apply_priority_modifiers,
        deduplicate_intents,
        merge_intents,
        sort_intents_by_priority,
    )
    from calorify.voice.question_engine.shared_context import (
        build_shared_context,
        format_shared_context_for_prompt,
    )
    from calorify.app.voice_ai_memory.repository import VoiceAIMemoryRepository

    user_id = persona["user_id"]
    mode = persona["mode"]

    logger.info("=" * 70)
    logger.info("Running PHASES 1-4 (no LLM) for user: %s", user_id)
    logger.info("=" * 70)

    # Fetch data from DB (same as pre_conversation_context.py)
    memory_repo = VoiceAIMemoryRepository(db)
    core_memory = memory_repo.get_by_user(user_id)
    if core_memory is None:
        logger.error("No VoiceAIMemory found for user %s — did you seed?", user_id)
        return

    recent_events = _fetch_recent_events(db, user_id)
    module_memories = _fetch_module_memories(db, user_id)
    active_patterns = _fetch_active_patterns(db, user_id)

    logger.info("Fetched data:")
    logger.info("  Core memory: %s", core_memory.user_id)
    logger.info("  Recent events: %d collections", len(recent_events))
    for coll, evts in recent_events.items():
        logger.info("    %s: %d events", coll, len(evts))
    logger.info("  Module memories: %d modules", len(module_memories))
    for mod in module_memories:
        mod_name = mod.value if hasattr(mod, "value") else str(mod)
        logger.info("    %s", mod_name)
    logger.info("  Active patterns: %d", len(active_patterns))
    for p in active_patterns:
        logger.info("    %s: %s", p.pattern_name, p.pattern_description)

    # Build shared context
    shared_ctx = build_shared_context(
        voice_ai_memory=core_memory,
        recent_events=recent_events,
        active_patterns=active_patterns,
        module_memories=module_memories,
        call_metadata={
            "db": db,
            "user_id": user_id,
            "mode": mode,
        },
    )

    # Apply time override if specified
    if persona.get("simulated_time"):
        _apply_time_override(shared_ctx, persona["simulated_time"])

    logger.info("")
    logger.info("--- Shared Context ---")
    logger.info(format_shared_context_for_prompt(shared_ctx))

    # Phase 1a: Module gap detection
    logger.info("")
    logger.info("=" * 50)
    logger.info("Phase 1a: Module Gap Detection")
    logger.info("=" * 50)
    try:
        gap_intents = _run_module_gap_checks(module_memories, recent_events, shared_ctx)
        _print_intents("Module Gap", gap_intents)
    except Exception:
        logger.error("Phase 1a failed", exc_info=True)
        gap_intents = []

    # Phase 1b: Pattern tracking
    logger.info("")
    logger.info("=" * 50)
    logger.info("Phase 1b: Pattern Tracking")
    logger.info("=" * 50)
    try:
        pattern_intents = check_pattern_data_points(active_patterns, recent_events, shared_ctx)
        _print_intents("Pattern Tracking", pattern_intents)
    except Exception:
        logger.error("Phase 1b failed", exc_info=True)
        pattern_intents = []

    # Phase 2: Situational module check
    logger.info("")
    logger.info("=" * 50)
    logger.info("Phase 2: Situational Module Check")
    logger.info("=" * 50)
    try:
        from calorify.voice.question_engine.situational_module_check import (
            check_situational_modules,
        )
        situational_intents = check_situational_modules(module_memories, recent_events, shared_ctx)
        _print_intents("Situational", situational_intents)
    except Exception:
        logger.error("Phase 2 failed", exc_info=True)
        situational_intents = []

    # Phase 3: Memory follow-ups
    logger.info("")
    logger.info("=" * 50)
    logger.info("Phase 3: Memory Follow-ups")
    logger.info("=" * 50)
    try:
        from calorify.voice.question_engine.memory_followups import check_memory_followups
        memory_intents = check_memory_followups(core_memory, shared_ctx)
        _print_intents("Memory Follow-up", memory_intents)
    except Exception:
        logger.error("Phase 3 failed", exc_info=True)
        memory_intents = []

    # Combine all intents
    all_intents = gap_intents + pattern_intents + situational_intents + memory_intents

    # Phase 4: Deduplicate, merge, prioritize
    logger.info("")
    logger.info("=" * 50)
    logger.info("Phase 4: Deduplicate + Merge + Prioritize")
    logger.info("=" * 50)
    logger.info("Total intents before phase 4: %d", len(all_intents))

    try:
        all_intents = deduplicate_intents(all_intents)
        logger.info("After dedup: %d", len(all_intents))
        all_intents = merge_intents(all_intents)
        logger.info("After merge: %d", len(all_intents))
        all_intents = apply_priority_modifiers(all_intents, shared_ctx)
        all_intents = sort_intents_by_priority(all_intents)
        logger.info("After priority sort: %d", len(all_intents))
    except Exception:
        logger.error("Phase 4 failed", exc_info=True)

    logger.info("")
    logger.info("=" * 50)
    logger.info("FINAL INTENT LIST (sorted by priority)")
    logger.info("=" * 50)
    _print_intents("Final", all_intents)

    # Summary
    logger.info("")
    logger.info("=" * 50)
    logger.info("SUMMARY")
    logger.info("=" * 50)
    logger.info("Total intents: %d", len(all_intents))
    by_source = {}
    by_tier = {}
    by_module = {}
    for intent in all_intents:
        by_source[intent.source.value] = by_source.get(intent.source.value, 0) + 1
        by_tier[intent.priority_tier.name] = by_tier.get(intent.priority_tier.name, 0) + 1
        by_module[intent.module] = by_module.get(intent.module, 0) + 1

    logger.info("By source: %s", json.dumps(by_source, indent=2))
    logger.info("By priority tier: %s", json.dumps(by_tier, indent=2))
    logger.info("By module: %s", json.dumps(by_module, indent=2))


def _print_intents(label: str, intents) -> None:
    """Pretty-print a list of QuestionIntent objects."""
    if not intents:
        logger.info("  (no intents from %s)", label)
        return

    logger.info("  %s — %d intent(s):", label, len(intents))
    for intent in intents:
        logger.info(
            "    [%s] %s — %s",
            intent.priority_tier.name,
            intent.module,
            intent.data_needed,
        )
        logger.info("      Source: %s | Framing: %s", intent.source.value, intent.framing.value)
        logger.info("      Reason: %s", intent.reason)
        if intent.memory_hint:
            logger.info("      Memory hint: %s", intent.memory_hint)
        if intent.related_pattern_id:
            logger.info("      Pattern: %s", intent.related_pattern_id)


# ===================================================================
# Cleanup
# ===================================================================


def run_cleanup(client) -> None:
    """Drop the test database."""
    drop_test_db(client)
    logger.info("Test database dropped.")


# ===================================================================
# Main
# ===================================================================


def _parse_persona(args: list[str]) -> dict:
    """Parse --persona and --scenario flags, return persona config."""
    persona_name = "arjun"
    scenario = 1

    for i, arg in enumerate(args):
        if arg == "--persona" and i + 1 < len(args):
            persona_name = args[i + 1].lower()
        if arg == "--scenario" and i + 1 < len(args):
            scenario = int(args[i + 1])

    if persona_name not in PERSONA_CONFIG:
        raise ValueError(f"Unknown persona: {persona_name}. Available: {list(PERSONA_CONFIG.keys())}")

    persona = dict(PERSONA_CONFIG[persona_name])
    persona["name"] = persona_name
    persona["scenario"] = scenario

    # Parse --time flag (e.g., --time "Saturday 11:00 AM")
    simulated_time = None
    for i, arg in enumerate(args):
        if arg == "--time" and i + 1 < len(args):
            simulated_time = args[i + 1]
    persona["simulated_time"] = _parse_simulated_time(simulated_time) if simulated_time else None

    time_str = f", simulated time: {simulated_time}" if simulated_time else ", real time"
    logger.info("Persona: %s (scenario %d) — %s%s", persona_name, scenario, persona["description"], time_str)
    return persona


def _parse_simulated_time(time_str: str) -> dict:
    """Parse a time string like 'Saturday 11:00 AM' or '3:00 PM' into override fields.

    Returns dict with: day_name, hour (0-23), minutes_since_midnight, current_time (display).
    """
    # Try "DayName HH:MM AM/PM" format
    match = re.match(
        r"(?:(\w+)\s+)?(\d{1,2}):(\d{2})\s*(AM|PM)",
        time_str.strip(),
        re.IGNORECASE,
    )
    if not match:
        raise ValueError(f"Invalid --time format: '{time_str}'. Use 'Saturday 11:00 AM' or '3:00 PM'")

    day_name = match.group(1)  # May be None
    hour = int(match.group(2))
    minute = int(match.group(3))
    ampm = match.group(4).upper()

    # Convert 12-hour to 24-hour
    if ampm == "AM" and hour == 12:
        hour = 0
    elif ampm == "PM" and hour != 12:
        hour += 12

    return {
        "day_name": day_name,  # None means keep real day
        "hour": hour,
        "minute": minute,
        "minutes_since_midnight": hour * 60 + minute,
        "current_time": f"{int(match.group(2))}:{match.group(3)} {ampm}",
    }


def _apply_time_override(shared_ctx, time_override: dict) -> None:
    """Patch shared_ctx.time_session with simulated time fields.

    Keeps `date` unchanged so event date filtering still works.
    """
    ts = shared_ctx.time_session
    ts.hour = time_override["hour"]
    ts.minutes_since_midnight = time_override["minutes_since_midnight"]
    ts.current_time = time_override["current_time"]
    if time_override.get("day_name"):
        ts.day_name = time_override["day_name"]
    logger.info(
        "TIME OVERRIDE: %s %s (hour=%d, min_since_midnight=%d)",
        ts.day_name, ts.current_time, ts.hour, ts.minutes_since_midnight,
    )


def main() -> None:
    """Main entry point."""
    args = sys.argv[1:]

    client, db = get_test_db()

    try:
        if "--cleanup-only" in args:
            run_cleanup(client)
            return

        persona = _parse_persona(args)

        if "--seed-only" in args:
            cleanup_test_collections(db)
            run_seed(db, persona)
            logger.info("Seed complete. DB preserved for inspection: %s", TEST_DB_NAME)
            return

        # Seed first
        cleanup_test_collections(db)
        run_seed(db, persona)

        if "--no-llm" in args:
            # Phases 1-4 only (code-based, no LLM calls)
            run_no_llm(db, persona)
        else:
            # Full pipeline including LLM phases
            run_full_pipeline(db, persona)

        logger.info("")
        logger.info("Test DB preserved: %s. Run with --cleanup-only to drop.", TEST_DB_NAME)

    finally:
        client.close()


if __name__ == "__main__":
    main()
