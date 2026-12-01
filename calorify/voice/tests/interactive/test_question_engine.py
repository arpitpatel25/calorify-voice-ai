"""
Headless question engine test — runs pre-conversation without voice/audio.

Seeds the triathlete, runs the question engine, and prints:
- Raw question intents (Phase 4 output)
- Formatted questions (Phase 5 LLM output)
- Conversation opener

Usage:
    cd calorify_ai/
    STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.test_question_engine

    Options:
        --seed                              Seed the test user before running
        --user-id USER_ID                   Override test user ID
        --time "2026-03-10T08:00:00"        Simulate a specific time of day
        --mode standard|workout|onboarding  (default: standard)
        --debug                             Enable DEBUG logging for question engine
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

def _bootstrap_env():
    from dotenv import load_dotenv
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))
    env_file = os.path.join(project_root, ".env.dev")
    if os.path.exists(env_file):
        load_dotenv(env_file, override=True)
        print(f"Loaded env from {env_file}")
    os.environ.setdefault("STAGE", "dev")
    if not os.environ.get("GROQ_API_KEY"):
        raise RuntimeError("Set GROQ_API_KEY in your environment")

_bootstrap_env()

# Register all modules (triggers registry.register() in each __init__.py)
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

from calorify.core.database import get_db
from calorify.voice.tests.interactive.seed_triathlete import TEST_USER_ID, seed_triathlete


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------

def _print_raw_intents(intents):
    """Print raw question intents with full detail."""
    print(f"\n{'=' * 70}")
    print(f"  RAW QUESTION INTENTS ({len(intents)})")
    print(f"{'=' * 70}")

    if not intents:
        print("  (none)")
        return

    for i, intent in enumerate(intents):
        src = intent.source.value if hasattr(intent.source, "value") else intent.source
        tier = intent.priority_tier.name if hasattr(intent.priority_tier, "name") else intent.priority_tier
        tier_val = intent.priority_tier.value if hasattr(intent.priority_tier, "value") else intent.priority_tier
        framing = intent.framing.value if hasattr(intent.framing, "value") else intent.framing

        print(f"\n  Intent {i+1}:")
        print(f"    module:        {intent.module}")
        print(f"    data_needed:   {intent.data_needed}")
        print(f"    source:        {src}")
        print(f"    priority:      {tier} (Tier {tier_val})")
        print(f"    framing:       {framing}")
        print(f"    reason:        {intent.reason}")
        if intent.memory_hint:
            print(f"    memory_hint:   {intent.memory_hint}")
        if intent.related_pattern_id:
            print(f"    pattern_id:    {intent.related_pattern_id}")
        if intent.context:
            print(f"    context:       {intent.context}")

    print(f"\n{'=' * 70}")


def _print_formatted_questions(questions, opener, tone_guidance, topics_to_avoid):
    """Print LLM-formatted questions."""
    print(f"\n{'=' * 70}")
    print(f"  FORMATTED QUESTIONS ({len(questions)})")
    print(f"{'=' * 70}")

    for i, q in enumerate(questions):
        print(f"\n  {i+1}. [{q.related_module or '?'}] (P{q.priority}) {q.question_text}")
        if q.follow_up_on:
            print(f"     hint: {q.follow_up_on}")
        if q.related_pattern_id:
            print(f"     pattern: {q.related_pattern_id}")

    if opener:
        print(f"\n  Conversation opener: \"{opener}\"")
    if tone_guidance:
        print(f"  Tone guidance: {tone_guidance}")
    if topics_to_avoid:
        print(f"  Topics to avoid: {', '.join(topics_to_avoid)}")

    print(f"\n{'=' * 70}")


def _print_intent_to_question_mapping(intents, questions):
    """Print side-by-side mapping of intents to questions."""
    print(f"\n{'=' * 70}")
    print(f"  INTENT → QUESTION MAPPING")
    print(f"{'=' * 70}")

    # Try to match by module
    for i, intent in enumerate(intents):
        src = intent.source.value if hasattr(intent.source, "value") else intent.source
        tier = intent.priority_tier.name if hasattr(intent.priority_tier, "name") else intent.priority_tier

        # Find matching formatted question
        matched_q = None
        for q in questions:
            if q.related_module == intent.module:
                matched_q = q
                break

        print(f"\n  [{intent.module}] {intent.data_needed}")
        print(f"    Intent:   source={src}, priority={tier}, framing={intent.framing.value}")
        print(f"    Reason:   {intent.reason}")
        if matched_q:
            print(f"    Question: \"{matched_q.question_text}\"")
        else:
            print(f"    Question: (no matching formatted question found)")

    print(f"\n{'=' * 70}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Headless question engine test")
    parser.add_argument("--mode", choices=["standard", "workout", "onboarding"], default="standard")
    parser.add_argument("--seed", action="store_true", help="Seed triathlete test user")
    parser.add_argument("--user-id", default=TEST_USER_ID)
    parser.add_argument("--time", dest="fake_time", default=None, help="e.g. '2026-03-10T08:00:00'")
    parser.add_argument("--debug", action="store_true", help="Enable DEBUG logging for question engine")
    args = parser.parse_args()

    # Configure logging
    log_level = logging.DEBUG if args.debug else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    # Quiet noisy loggers
    for noisy in ["httpx", "httpcore", "websockets", "urllib3", "pymongo", "openai", "httpx"]:
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # If debug mode, ensure question engine modules are at DEBUG
    if args.debug:
        for mod in [
            "calorify.voice.question_engine",
            "calorify.voice.question_engine.engine",
            "calorify.voice.question_engine.module_questions.training",
            "calorify.voice.question_engine.module_questions.nutrition",
            "calorify.voice.question_engine.module_questions.sleep",
            "calorify.voice.question_engine.module_questions.caffeine",
            "calorify.voice.question_engine.module_questions.alcohol",
            "calorify.voice.question_engine.module_questions.supplements",
            "calorify.voice.question_engine.module_questions.competition",
            "calorify.voice.question_engine.shared_context",
            "calorify.voice.question_engine.situational_module_check",
            "calorify.voice.question_engine.memory_followups",
            "calorify.voice.question_engine.pattern_tracking",
            "calorify.voice.question_engine.question_formatter",
            "calorify.voice.pre_conversation_context",
        ]:
            logging.getLogger(mod).setLevel(logging.DEBUG)

    # Install time override and compute reference UTC time for seed
    simulated_utc = None
    if args.fake_time:
        from calorify.voice.tests.interactive.time_override import install_time_override
        simulated_utc = install_time_override(args.fake_time, timezone="Asia/Kolkata")

    # Connect to DB
    db = get_db()
    print(f"Connected to MongoDB: {db.name}")

    # Seed if requested
    if args.seed:
        print("\n--- Seeding triathlete test user ---")
        seed_triathlete(db, reset=True, reference_time=simulated_utc)
        print("-----------------------------------\n")

    # Run pre-conversation context
    print(f"Running pre-conversation for user={args.user_id}, mode={args.mode}")
    if args.fake_time:
        print(f"Simulated time: {args.fake_time}")

    from calorify.voice.pre_conversation_context import build_pre_conversation_context

    pre_ctx = build_pre_conversation_context(
        user_id=args.user_id,
        mode=args.mode,
        db=db,
    )

    # Print user info
    print(f"\n  User: {pre_ctx.user.preferred_name}")
    print(f"  Primary goal: {pre_ctx.user.primary_goal}")
    print(f"  Tone: {pre_ctx.user.tone_preference}")
    print(f"  Current focus: {', '.join(pre_ctx.user.current_focus or [])}")

    # Print raw intents
    _print_raw_intents(pre_ctx.raw_intents)

    # Print formatted questions
    _print_formatted_questions(
        pre_ctx.questions,
        pre_ctx.conversation_opener,
        pre_ctx.tone_guidance,
        pre_ctx.topics_to_avoid,
    )

    # Print mapping
    _print_intent_to_question_mapping(pre_ctx.raw_intents, pre_ctx.questions)

    # Clean up time override
    if args.fake_time:
        from calorify.voice.tests.interactive.time_override import remove_time_override
        remove_time_override()


if __name__ == "__main__":
    main()
