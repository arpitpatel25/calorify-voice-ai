"""
End-to-end test for Nightly Job 2: Pattern Lifecycle.

Seeds 3 pattern definitions + 3 tracking instances (1 confirmed,
1 broken by outcome, 1 broken by Flow 3), runs the lifecycle job,
then verifies outcomes, stats, evidence archival, and instance removal.

Usage:
    python -m calorify.workers.tests.nightly.test_pattern_lifecycle
    python -m calorify.workers.tests.nightly.test_pattern_lifecycle --seed-only
    python -m calorify.workers.tests.nightly.test_pattern_lifecycle --cleanup-only
"""

from __future__ import annotations

import json
import logging
import os
import sys

os.environ["DB_NAME"] = "calorify"
os.environ["STAGE"] = "arpit_test"

# Register all modules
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

from calorify.workers.tests.nightly.conftest import (
    TEST_DB_NAME,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.workers.tests.nightly.seed import (
    LIFECYCLE_CAFFEINE_OID,
    LIFECYCLE_LATE_DINNER_OID,
    LIFECYCLE_TRAINING_SEQ_OID,
    LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID,
    LIFECYCLE_EDGE_INVALIDATION_OID,
    seed_pattern_lifecycle_data,
    seed_pattern_lifecycle_edge_cases,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

LIFECYCLE_USER_ID = "test_user_pattern_lifecycle_001"
LIFECYCLE_EDGE_USER_ID = "test_user_pattern_lifecycle_edge_001"


def run_seed(db) -> dict:
    """Seed pattern lifecycle test data."""
    # User 1: Happy path
    logger.info("Seeding pattern lifecycle data for user: %s", LIFECYCLE_USER_ID)
    db["VoiceAIMemory"].insert_one({
        "user_id": LIFECYCLE_USER_ID,
        "user_profile": {"name": "Priya", "timezone": "Asia/Kolkata"},
        "preferences": {},
        "goals": {"specific_goals": []},
        "recent_mentions": [],
    })
    result = seed_pattern_lifecycle_data(db, LIFECYCLE_USER_ID)

    # User 2: Edge cases
    logger.info("Seeding pattern lifecycle edge cases for user: %s", LIFECYCLE_EDGE_USER_ID)
    db["VoiceAIMemory"].insert_one({
        "user_id": LIFECYCLE_EDGE_USER_ID,
        "user_profile": {"name": "Rahul", "timezone": "Asia/Kolkata"},
        "preferences": {},
        "goals": {"specific_goals": []},
        "recent_mentions": [],
    })
    seed_pattern_lifecycle_edge_cases(db, LIFECYCLE_EDGE_USER_ID)

    return result


def run_pipeline(db) -> None:
    """Run pattern lifecycle and verify."""
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.pipeline.nightly_pattern_lifecycle import run_pattern_lifecycle

    print("\n" + "=" * 70)
    print("=== Nightly Job 2: Pattern Lifecycle ===")
    print("=" * 70)

    result = run_pattern_lifecycle(LIFECYCLE_USER_ID, db)

    # Print results
    print(f"\n--- Result Summary ---")
    print(f"  Status: {result.status}")
    print(f"  Duration: {result.duration_ms}ms")
    print(f"  Instances evaluated: {result.instances_evaluated}")
    print(f"  Confirmed: {result.instances_confirmed}")
    print(f"  Broken: {result.instances_broken}")
    print(f"  Inconclusive: {result.instances_inconclusive}")
    print(f"  Removed: {result.instances_removed}")
    if result.patterns_upgraded:
        print(f"  Patterns upgraded: {result.patterns_upgraded}")
    if result.patterns_invalidated:
        print(f"  Patterns invalidated: {result.patterns_invalidated}")
    if result.errors:
        print(f"  Errors: {result.errors}")

    # Per-instance details
    print(f"\n--- Instance Details ---")
    for detail in result.instance_details:
        llm_tag = "LLM" if detail.was_llm_evaluated else "CODE"
        print(f"  [{llm_tag}] {detail.instance_id}: "
              f"outcome={detail.outcome_status}, result={detail.validation_result}"
              f"{f', confidence: {detail.confidence_changed}' if detail.confidence_changed else ''}"
              f"{' INVALIDATED' if detail.pattern_invalidated else ''}"
              f"{f' ERROR: {detail.error}' if detail.error else ''}")

    # Verification
    print("\n" + "=" * 70)
    print("=== Verification: User 1 (Happy Path) ===")
    print("=" * 70)
    u1_passed, u1_failed, u1_skipped = _verify(db, result)

    # --- User 2: Edge cases ---
    print("\n" + "=" * 70)
    print("=== User 2: Edge Cases ===")
    print("=" * 70)

    result2 = run_pattern_lifecycle(LIFECYCLE_EDGE_USER_ID, db)

    print(f"\n--- Edge Case Result Summary ---")
    print(f"  Status: {result2.status}")
    print(f"  Duration: {result2.duration_ms}ms")
    print(f"  Instances evaluated: {result2.instances_evaluated}")
    print(f"  Confirmed: {result2.instances_confirmed}")
    print(f"  Broken: {result2.instances_broken}")
    print(f"  Inconclusive: {result2.instances_inconclusive}")
    print(f"  Removed: {result2.instances_removed}")
    if result2.patterns_upgraded:
        print(f"  Patterns upgraded: {result2.patterns_upgraded}")
    if result2.patterns_invalidated:
        print(f"  Patterns invalidated: {result2.patterns_invalidated}")
    if result2.errors:
        print(f"  Errors: {result2.errors}")

    for detail in result2.instance_details:
        llm_tag = "LLM" if detail.was_llm_evaluated else "CODE"
        print(f"  [{llm_tag}] {detail.instance_id}: "
              f"outcome={detail.outcome_status}, result={detail.validation_result}"
              f"{f', confidence: {detail.confidence_changed}' if detail.confidence_changed else ''}"
              f"{' INVALIDATED' if detail.pattern_invalidated else ''}"
              f"{f' ERROR: {detail.error}' if detail.error else ''}")

    print("\n" + "=" * 70)
    print("=== Verification: User 2 (Edge Cases) ===")
    print("=" * 70)
    u2_passed, u2_failed, u2_skipped = _verify_edge_cases(db, result2)

    # Combined
    total_passed = u1_passed + u2_passed
    total_failed = u1_failed + u2_failed
    total_skipped = u1_skipped + u2_skipped
    total = total_passed + total_failed + total_skipped

    print("\n" + "=" * 70)
    print(f"COMBINED: {total_passed}/{total} passed, "
          f"{total_failed} failed, {total_skipped} skipped")
    print("=" * 70)


def _verify(db, result) -> tuple[int, int, int]:
    """Verify pattern lifecycle outcomes. Returns (passed, failed, skipped)."""
    checks_passed = 0
    checks_failed = 0
    checks_skipped = 0

    def _check(description: str, condition: bool | None) -> None:
        nonlocal checks_passed, checks_failed, checks_skipped
        if condition is None:
            print(f"  ? {description} (could not verify)")
            checks_skipped += 1
        elif condition:
            print(f"  PASS {description}")
            checks_passed += 1
        else:
            print(f"  FAIL {description}")
            checks_failed += 1

    # --- Overall ---
    print("\n--- Overall ---")
    _check("Job completed successfully", result.status == "completed")
    _check("3 instances evaluated", result.instances_evaluated == 3)
    _check("3 instances removed", result.instances_removed == 3)

    # --- Instance 1: Late dinner → CONFIRMED ---
    print("\n--- Instance 1: Late Dinner (should be CONFIRMED) ---")
    late_dinner_details = [d for d in result.instance_details if "late_dinner" in d.instance_id]
    if late_dinner_details:
        d = late_dinner_details[0]
        _check("Late dinner outcome = occurred", d.outcome_status == "occurred")
        _check("Late dinner validation = confirmed", d.validation_result == "confirmed")
        _check("Late dinner was LLM-evaluated", d.was_llm_evaluated)
    else:
        _check("Late dinner instance found in results", False)

    # Check Pattern was updated
    from bson import ObjectId
    late_dinner_pattern = db["Pattern"].find_one({"_id": LIFECYCLE_LATE_DINNER_OID})
    if late_dinner_pattern:
        stats = late_dinner_pattern.get("statistics", {})
        _check(
            "Late dinner times_confirmed incremented (was 2, now 3)",
            stats.get("times_confirmed") == 3,
        )
        _check(
            "Late dinner confirmation_rate updated",
            stats.get("confirmation_rate", 0) > 0.5,
        )

        # Confidence should have progressed: 3 confirmations → emerging
        _check(
            "Late dinner confidence upgraded to emerging (3 confirmations)",
            late_dinner_pattern.get("confidence") == "emerging",
        )

        # Supporting evidence should have a new entry
        evidence = late_dinner_pattern.get("supporting_evidence", [])
        _check(
            "Late dinner has new supporting evidence entry",
            len(evidence) >= 2,  # Was 1 (from discovery), now 2
        )
        if len(evidence) >= 2:
            latest = evidence[-1]
            desc = latest.get("description", "")
            _check(
                "Evidence summary mentions dinner details",
                "dinner" in desc.lower() or "10pm" in desc.lower() or "10 pm" in desc.lower(),
            )
            _check(
                "Evidence summary mentions sleep outcome",
                "5.5" in desc or "sleep" in desc.lower(),
            )
            print(f"\n  Evidence summary: {desc[:200]}")

        # User interaction updated from surfacing
        ui = late_dinner_pattern.get("user_interaction", {})
        _check(
            "User interaction times_surfaced incremented",
            ui.get("times_surfaced", 0) >= 3,  # Was 2 + 1 from this instance
        )
    else:
        print("  WARNING: Late dinner pattern not found")

    # --- Instance 2: Caffeine → BROKEN ---
    print("\n--- Instance 2: Caffeine (should be BROKEN — slept well) ---")
    caffeine_details = [d for d in result.instance_details if "caffeine" in d.instance_id]
    if caffeine_details:
        d = caffeine_details[0]
        _check("Caffeine outcome = not_occurred", d.outcome_status == "not_occurred")
        _check("Caffeine validation = broken", d.validation_result == "broken")
        _check("Caffeine was LLM-evaluated", d.was_llm_evaluated)
    else:
        _check("Caffeine instance found in results", False)

    caffeine_pattern = db["Pattern"].find_one({"_id": LIFECYCLE_CAFFEINE_OID})
    if caffeine_pattern:
        stats = caffeine_pattern.get("statistics", {})
        _check(
            "Caffeine times_broken incremented (was 0, now 1)",
            stats.get("times_broken") == 1,
        )
        evidence = caffeine_pattern.get("supporting_evidence", [])
        _check(
            "Caffeine has new supporting evidence entry",
            len(evidence) >= 1,
        )
        if evidence:
            print(f"\n  Evidence summary: {evidence[-1].get('description', '')[:200]}")
    else:
        print("  WARNING: Caffeine pattern not found")

    # --- Instance 3: Training sequence → BROKEN (code-only, no LLM) ---
    print("\n--- Instance 3: Training Sequence (BROKEN by Flow 3, code-only) ---")
    training_details = [d for d in result.instance_details if "training_seq" in d.instance_id]
    if training_details:
        d = training_details[0]
        _check("Training outcome = not_occurred", d.outcome_status == "not_occurred")
        _check("Training validation = broken", d.validation_result == "broken")
        _check("Training was NOT LLM-evaluated (code-only)", not d.was_llm_evaluated)
    else:
        _check("Training instance found in results", False)

    training_pattern = db["Pattern"].find_one({"_id": LIFECYCLE_TRAINING_SEQ_OID})
    if training_pattern:
        stats = training_pattern.get("statistics", {})
        _check(
            "Training times_broken incremented (was 0, now 1)",
            stats.get("times_broken") == 1,
        )
        evidence = training_pattern.get("supporting_evidence", [])
        _check(
            "Training has new supporting evidence entry",
            len(evidence) >= 1,
        )
        if evidence:
            desc = evidence[-1].get("description", "")
            _check(
                "Training evidence mentions sequence broken",
                "broken" in desc.lower() or "deviation" in desc.lower(),
            )
            print(f"\n  Evidence summary: {desc[:200]}")
    else:
        print("  WARNING: Training sequence pattern not found")

    # --- UserActivePatterns should be cleaned up ---
    print("\n--- Cleanup Verification ---")
    active_doc = db["UserActivePatterns"].find_one({"user_id": LIFECYCLE_USER_ID})
    if active_doc:
        remaining = active_doc.get("active_patterns", [])
        _check(
            "All 3 instances removed from UserActivePatterns",
            len(remaining) == 0,
        )
        if remaining:
            print(f"  WARNING: {len(remaining)} instance(s) still remain:")
            for inst in remaining:
                print(f"    - {inst.get('instance_id', '?')} (status={inst.get('status', '?')})")
    else:
        # Document might have been deleted if empty — that's also fine
        _check("UserActivePatterns cleaned up (doc empty or removed)", True)

    # --- Summary ---
    print(f"\n  User 1: {checks_passed}/{checks_passed + checks_failed + checks_skipped} passed")
    return checks_passed, checks_failed, checks_skipped


def _verify_edge_cases(db, result) -> tuple[int, int, int]:
    """Verify edge case outcomes. Returns (passed, failed, skipped)."""
    checks_passed = 0
    checks_failed = 0
    checks_skipped = 0

    def _check(description: str, condition: bool | None) -> None:
        nonlocal checks_passed, checks_failed, checks_skipped
        if condition is None:
            print(f"  ? {description} (could not verify)")
            checks_skipped += 1
        elif condition:
            print(f"  PASS {description}")
            checks_passed += 1
        else:
            print(f"  FAIL {description}")
            checks_failed += 1

    from bson import ObjectId

    # --- Overall ---
    print("\n--- Overall ---")
    _check("Edge case job completed", result.status == "completed")

    # --- Instance 1: emerging → confirmed (7th confirmation) ---
    print("\n--- Confidence: emerging → confirmed ---")
    confirmed_details = [d for d in result.instance_details if d.instance_id == "edge_almost_confirmed_20260314"]
    if confirmed_details:
        d = confirmed_details[0]
        _check("Hydration instance was LLM-evaluated", d.was_llm_evaluated)
        _check("Hydration outcome = occurred", d.outcome_status == "occurred")
        _check("Hydration validation = confirmed", d.validation_result == "confirmed")
        _check(
            "Confidence upgraded to confirmed",
            d.confidence_changed is not None and "confirmed" in d.confidence_changed,
        )
    else:
        _check("Hydration instance found in results", False)

    pattern = db["Pattern"].find_one({"_id": LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID})
    if pattern:
        _check(
            "Pattern confidence is now 'confirmed'",
            pattern.get("confidence") == "confirmed",
        )
        stats = pattern.get("statistics", {})
        _check(
            "times_confirmed is 7",
            stats.get("times_confirmed") == 7,
        )
        print(f"\n  Stats: confirmed={stats.get('times_confirmed')}, "
              f"broken={stats.get('times_broken')}, rate={stats.get('confirmation_rate')}")
    else:
        print("  WARNING: Pattern not found")

    # --- Instance 2: Invalidation ---
    print("\n--- Invalidation (<30% rate) ---")
    inval_details = [d for d in result.instance_details if d.instance_id == "edge_invalidation_20260314"]
    if inval_details:
        d = inval_details[0]
        _check("Invalidation instance was LLM-evaluated", d.was_llm_evaluated)
        _check("Pattern was invalidated", d.pattern_invalidated)
    else:
        _check("Invalidation instance found in results", False)

    inval_pattern = db["Pattern"].find_one({"_id": LIFECYCLE_EDGE_INVALIDATION_OID})
    if inval_pattern:
        inv = inval_pattern.get("invalidation", {})
        _check("Pattern invalidation.invalidated is True", inv.get("invalidated") is True)
        _check(
            "Invalidation reason is contradicted_by_evidence",
            inv.get("invalidation_reason") == "contradicted_by_evidence",
        )
        _check(
            "Invalidation timestamp set",
            inv.get("invalidated_at") is not None,
        )
        stats = inval_pattern.get("statistics", {})
        print(f"\n  Stats: confirmed={stats.get('times_confirmed')}, "
              f"broken={stats.get('times_broken')}, rate={stats.get('confirmation_rate')}")
    else:
        print("  WARNING: Invalidation pattern not found")

    # --- Instance 3: contributes_to_validation=false ---
    print("\n--- contributes_to_validation=false ---")
    no_val_details = [d for d in result.instance_details if d.instance_id == "edge_no_validation_20260314"]
    if no_val_details:
        _check("No-validation instance was evaluated", True)
        # Check that the hydration pattern's stats weren't double-incremented
        # (Instance 1 already confirmed → times_confirmed=7. This instance
        # should NOT have incremented it further to 8)
        pattern_after = db["Pattern"].find_one({"_id": LIFECYCLE_EDGE_ALMOST_CONFIRMED_OID})
        if pattern_after:
            stats = pattern_after.get("statistics", {})
            _check(
                "Stats NOT updated (times_confirmed still 7, not 8)",
                stats.get("times_confirmed") == 7,
            )
    else:
        _check("No-validation instance found in results", False)

    # --- Instance 4: Orphaned (no Pattern doc) ---
    print("\n--- Orphaned Instance ---")
    orphan_details = [d for d in result.instance_details if d.instance_id == "orphan_instance_20260314"]
    if orphan_details:
        d = orphan_details[0]
        _check("Orphan handled without crash", True)
        _check("Orphan has error (parent not found)", d.error is not None and "not found" in d.error.lower())
    else:
        _check("Orphan instance found in results", False)

    # --- Instances 5 & 6: Should NOT be evaluated ---
    print("\n--- Buffer & Active Instances (should be skipped) ---")
    buffer_details = [d for d in result.instance_details if d.instance_id == "edge_within_buffer_20260319"]
    _check(
        "Within-buffer instance was NOT evaluated",
        len(buffer_details) == 0,
    )

    active_details = [d for d in result.instance_details if d.instance_id == "edge_still_tracking_20260319"]
    _check(
        "Still-tracking instance was NOT evaluated",
        len(active_details) == 0,
    )

    # Verify these 2 are still in UserActivePatterns
    active_doc = db["UserActivePatterns"].find_one({"user_id": LIFECYCLE_EDGE_USER_ID})
    if active_doc:
        remaining = active_doc.get("active_patterns", [])
        remaining_ids = [inst.get("instance_id") for inst in remaining]
        _check(
            "Within-buffer instance still in UserActivePatterns",
            "edge_within_buffer_20260319" in remaining_ids,
        )
        _check(
            "Still-tracking instance still in UserActivePatterns",
            "edge_still_tracking_20260319" in remaining_ids,
        )
        _check(
            "Only 2 instances remain (4 evaluated/removed, 2 kept)",
            len(remaining) == 2,
        )
        print(f"\n  Remaining instances: {remaining_ids}")
    else:
        print("  WARNING: UserActivePatterns not found")

    # --- Total evaluated should be 4 (not 6) ---
    print("\n--- Evaluation Count ---")
    _check(
        "4 instances evaluated (2 skipped: buffer + active)",
        result.instances_evaluated == 4,
    )

    print(f"\n  User 2: {checks_passed}/{checks_passed + checks_failed + checks_skipped} passed")
    return checks_passed, checks_failed, checks_skipped


def run_cleanup(client) -> None:
    """Drop the test database."""
    drop_test_db(client)
    logger.info("Test database dropped.")


def main() -> None:
    """Main entry point."""
    args = sys.argv[1:]
    client, db = get_test_db()

    try:
        if "--cleanup-only" in args:
            run_cleanup(client)
            return

        if "--seed-only" in args:
            cleanup_test_collections(db)
            run_seed(db)
            logger.info("Seed complete. DB preserved for inspection: %s", TEST_DB_NAME)
            return

        cleanup_test_collections(db)
        run_seed(db)
        run_pipeline(db)

        logger.info(
            "Test DB preserved: %s. Run with --cleanup-only to drop.",
            TEST_DB_NAME,
        )

    finally:
        client.close()


if __name__ == "__main__":
    main()
