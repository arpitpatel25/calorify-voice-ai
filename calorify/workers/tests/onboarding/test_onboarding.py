"""
End-to-end tests for the Onboarding system.

Tests onboarding extraction from 5 different conversation scenarios:
1. Full — all 13 topics answered
2. Partial — 8 topics, user leaves early
3. Minimal — only name/age/gender, user wants to skip
4. Verbose — user dumps everything in 2 sentences
5. Evasive — user dodges questions

Usage:
    python -m calorify.workers.tests.onboarding.test_onboarding
    python -m calorify.workers.tests.onboarding.test_onboarding --seed-only
    python -m calorify.workers.tests.onboarding.test_onboarding --cleanup-only
"""

from __future__ import annotations

import json
import logging
import os
import sys

os.environ["DB_NAME"] = "calorify"
os.environ["STAGE"] = "arpit_test"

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

from calorify.workers.tests.onboarding.conftest import (
    TEST_DB_NAME,
    cleanup_test_collections,
    get_test_db,
)
from calorify.workers.tests.onboarding.seed import (
    FULL_USER_ID, PARTIAL_USER_ID, MINIMAL_USER_ID,
    VERBOSE_USER_ID, EVASIVE_USER_ID,
    FULL_CONV_OID, PARTIAL_CONV_OID, MINIMAL_CONV_OID,
    VERBOSE_CONV_OID, EVASIVE_CONV_OID,
    seed_all,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _check_context():
    counts = [0, 0, 0]

    def check(desc, cond):
        if cond is None:
            print(f"  ? {desc} (could not verify)")
            counts[2] += 1
        elif cond:
            print(f"  PASS {desc}")
            counts[0] += 1
        else:
            print(f"  FAIL {desc}")
            counts[1] += 1

    return check, counts


def run_scenario(name, user_id, conv_oid, verify_fn, db):
    """Run onboarding processing for a conversation and verify."""
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.app.conversation.repository import ConversationRepository
    from calorify.pipeline.onboarding_processing import run_onboarding_processing

    print(f"\n{'='*70}")
    print(f"=== {name} ===")
    print(f"{'='*70}")

    # Fetch conversation
    conv_repo = ConversationRepository(db)
    conversation = conv_repo.get_by_id(str(conv_oid))

    if conversation is None:
        print(f"  ERROR: Conversation {conv_oid} not found")
        return 0, 1, 0

    # Run onboarding processing
    print(f"\n--- Onboarding Processing ---")
    result = run_onboarding_processing(conversation, db)

    print(f"  Status: {result.status}")
    print(f"  Topics extracted: {result.topics_extracted}")
    print(f"  Newly completed: {result.topics_newly_completed}")
    print(f"  General complete: {result.general_complete}")
    print(f"  Recovery complete: {result.recovery_complete}")
    print(f"  Recovery changed: {result.recovery_complete_changed}")
    print(f"  All complete: {result.all_complete}")
    print(f"  Duration: {result.duration_ms}ms")
    if result.errors:
        print(f"  Errors: {result.errors}")

    # Print OnboardingState
    state_doc = db["OnboardingState"].find_one({"user_id": user_id})
    if state_doc:
        print(f"\n--- OnboardingState ---")
        topics = state_doc.get("topics", [])
        for t in topics:
            status = t.get("status", "?")
            value = t.get("captured_value", {})
            if isinstance(value, dict):
                value = value.get("value", "")
            conf = t.get("confidence", "")
            if status != "pending":
                print(f"  [{status}] {t['topic_id']}: {value} (confidence: {conf})")
            else:
                print(f"  [pending] {t['topic_id']}")

    # Print VoiceAIMemory updates
    memory_doc = db["VoiceAIMemory"].find_one({"user_id": user_id})
    if memory_doc:
        profile = memory_doc.get("user_profile", {})
        print(f"\n--- VoiceAIMemory Profile ---")
        for key in ["name", "preferred_name", "age", "gender",
                     "training_experience_years"]:
            val = profile.get(key)
            if val:
                print(f"  {key}: {val}")
        prefs = memory_doc.get("preferences", {})
        training = prefs.get("training", {})
        for key in ["training_style", "sessions_per_week_description"]:
            val = training.get(key)
            if val:
                print(f"  {key}: {val}")

    # Check RecoveryEngineBaseline
    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
    if baseline:
        print(f"\n--- RecoveryEngineBaseline ---")
        print(f"  onboarding_complete: {baseline.get('onboarding_complete')}")
        answers = baseline.get("onboarding_answers", {})
        if answers:
            print(f"  onboarding_answers: {json.dumps(answers, default=str)[:200]}")

    # Verify
    print(f"\n--- Verification: {name} ---")
    return verify_fn(db, result, user_id)


# ---------------------------------------------------------------------------
# Verification functions
# ---------------------------------------------------------------------------


def _verify_full(db, result, user_id):
    """Full onboarding — all 13 topics should be extracted."""
    check, counts = _check_context()

    check("Processing completed", result.status == "completed")
    check(
        f"At least 10 topics extracted (got {result.topics_extracted})",
        result.topics_extracted >= 10,
    )

    # Check specific critical topics
    completed = set(result.topics_newly_completed)
    check("name extracted", "name" in completed)
    check("age extracted", "age" in completed)
    check("gender extracted", "gender" in completed)
    check("sport_type extracted", "sport_type" in completed)
    check("training_experience extracted", "training_experience" in completed)
    check("training_frequency extracted", "training_frequency" in completed)
    check("sleep_habits extracted", "sleep_habits" in completed)

    # Completion flags
    check("General complete", result.general_complete)
    check("Recovery complete", result.recovery_complete)
    check("Recovery baseline created", result.recovery_complete_changed)

    # VoiceAIMemory updated
    memory = db["VoiceAIMemory"].find_one({"user_id": user_id})
    if memory:
        profile = memory.get("user_profile", {})
        check(
            "Name stored in VoiceAIMemory",
            profile.get("name") is not None or profile.get("preferred_name") is not None,
        )
        check(
            "Gender stored in VoiceAIMemory",
            profile.get("gender") is not None,
        )

    # RecoveryEngineBaseline created
    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
    check("RecoveryEngineBaseline exists", baseline is not None)
    if baseline:
        check(
            "RecoveryEngineBaseline onboarding_complete=True",
            baseline.get("onboarding_complete") is True,
        )

    return counts[0], counts[1], counts[2]


def _verify_partial(db, result, user_id):
    """Partial onboarding — 8 topics answered, 5 pending."""
    check, counts = _check_context()

    check("Processing completed", result.status == "completed")
    check(
        f"5-9 topics extracted (got {result.topics_extracted})",
        5 <= result.topics_extracted <= 9,
    )

    # Should have general complete (name, age, gender covered)
    completed = set(result.topics_newly_completed)
    check("name extracted", "name" in completed)
    check("age extracted", "age" in completed)
    check("gender extracted", "gender" in completed)
    check("General complete", result.general_complete)

    # Should have some training/recovery topics but not all
    check("sport_type extracted", "sport_type" in completed)
    check("sleep_habits extracted", "sleep_habits" in completed)

    # Recovery may or may not be complete depending on which topics were captured
    # Marcus said he runs 6 days/week (frequency) and 6 years (experience)
    # But didn't mention intensity or recovery speed
    # Recovery requires: sport, experience, frequency, intensity, sleep, recovery_speed
    # intensity and recovery_speed were NOT discussed → recovery should NOT be complete

    # Some topics should still be pending
    state = db["OnboardingState"].find_one({"user_id": user_id})
    if state:
        pending_count = sum(1 for t in state.get("topics", []) if t.get("status") == "pending")
        check(
            f"Some topics still pending (got {pending_count} pending)",
            pending_count >= 3,
        )

    return counts[0], counts[1], counts[2]


def _verify_minimal(db, result, user_id):
    """Minimal onboarding — only name, age, gender."""
    check, counts = _check_context()

    check("Processing completed", result.status == "completed")
    check(
        f"2-4 topics extracted (got {result.topics_extracted})",
        2 <= result.topics_extracted <= 4,
    )

    # General should be complete
    completed = set(result.topics_newly_completed)
    check("name extracted", "name" in completed)
    check("gender extracted", "gender" in completed)
    check("General complete", result.general_complete)

    # Recovery should NOT be complete
    check("Recovery NOT complete", not result.recovery_complete)

    # RecoveryEngineBaseline should NOT exist
    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
    check("RecoveryEngineBaseline NOT created", baseline is None)

    # Many topics should be pending
    state = db["OnboardingState"].find_one({"user_id": user_id})
    if state:
        pending_count = sum(1 for t in state.get("topics", []) if t.get("status") == "pending")
        check(
            f"At least 8 topics still pending (got {pending_count})",
            pending_count >= 8,
        )

    return counts[0], counts[1], counts[2]


def _verify_verbose(db, result, user_id):
    """Verbose — user dumps everything in 2 responses."""
    check, counts = _check_context()

    check("Processing completed", result.status == "completed")
    check(
        f"At least 10 topics extracted (got {result.topics_extracted})",
        result.topics_extracted >= 10,
    )

    # Should capture everything from the dense responses
    completed = set(result.topics_newly_completed)
    check("name extracted", "name" in completed)
    check("age extracted", "age" in completed)
    check("gender extracted", "gender" in completed)
    check("sport_type extracted", "sport_type" in completed)
    check("training_experience extracted", "training_experience" in completed)
    check("training_frequency extracted", "training_frequency" in completed)
    check("training_intensity extracted", "training_intensity" in completed)
    check("sleep_habits extracted", "sleep_habits" in completed)
    check("recovery_speed extracted", "recovery_speed" in completed)

    # Should be fully complete
    check("General complete", result.general_complete)
    check("Recovery complete", result.recovery_complete)
    check("Recovery baseline created", result.recovery_complete_changed)

    # RecoveryEngineBaseline created
    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
    check("RecoveryEngineBaseline exists", baseline is not None)

    return counts[0], counts[1], counts[2]


def _verify_evasive(db, result, user_id):
    """Evasive — user dodges questions, minimal info captured."""
    check, counts = _check_context()

    check("Processing completed", result.status == "completed")

    # Should capture what was given: name, gender, sport (vague), frequency
    completed = set(result.topics_newly_completed)
    check("name extracted", "name" in completed)
    check("gender extracted", "gender" in completed)

    # Should NOT have age (user declined)
    check("age NOT extracted (user declined)", "age" not in completed)

    # Recovery should NOT be complete (too many missing topics)
    check("Recovery NOT complete", not result.recovery_complete)

    # RecoveryEngineBaseline should NOT exist
    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
    check("RecoveryEngineBaseline NOT created", baseline is None)

    # Should have many pending topics
    state = db["OnboardingState"].find_one({"user_id": user_id})
    if state:
        pending_count = sum(1 for t in state.get("topics", []) if t.get("status") == "pending")
        check(
            f"At least 6 topics still pending (got {pending_count})",
            pending_count >= 6,
        )

    return counts[0], counts[1], counts[2]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    args = sys.argv[1:]
    client, db = get_test_db()

    try:
        if "--cleanup-only" in args:
            from calorify.workers.tests.onboarding.conftest import cleanup_test_collections as cleanup
            cleanup(db)
            client.drop_database(TEST_DB_NAME)
            return

        if "--seed-only" in args:
            cleanup_test_collections(db)
            seed_all(db)
            logger.info("Seed complete.")
            return

        cleanup_test_collections(db)
        logger.info("Seeding 5 onboarding scenarios...")
        seed_all(db)

        all_p, all_f, all_s = 0, 0, 0

        scenarios = [
            ("Full Onboarding (all 13 topics)", FULL_USER_ID, FULL_CONV_OID, _verify_full),
            ("Partial Onboarding (8 topics, leaves early)", PARTIAL_USER_ID, PARTIAL_CONV_OID, _verify_partial),
            ("Minimal Onboarding (name/age/gender only)", MINIMAL_USER_ID, MINIMAL_CONV_OID, _verify_minimal),
            ("Verbose Onboarding (dumps everything)", VERBOSE_USER_ID, VERBOSE_CONV_OID, _verify_verbose),
            ("Evasive Onboarding (dodges questions)", EVASIVE_USER_ID, EVASIVE_CONV_OID, _verify_evasive),
        ]

        for name, uid, conv_oid, verify_fn in scenarios:
            p, f, s = run_scenario(name, uid, conv_oid, verify_fn, db)
            all_p += p
            all_f += f
            all_s += s

        total = all_p + all_f + all_s
        print(f"\n{'='*70}")
        print(f"COMBINED: {all_p}/{total} passed, {all_f} failed, {all_s} skipped")
        print(f"{'='*70}")

        logger.info("Test DB preserved: %s", TEST_DB_NAME)

    finally:
        client.close()


if __name__ == "__main__":
    main()
