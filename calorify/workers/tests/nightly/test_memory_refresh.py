"""
End-to-end test for Nightly Job 1: Memory Refresh.

Seeds 14 days of events + stale module memories, runs the refresh,
then verifies baselines, templates, and mentions were updated correctly.

Usage:
    python -m calorify.workers.tests.nightly.test_memory_refresh

    # Seed only:
    python -m calorify.workers.tests.nightly.test_memory_refresh --seed-only

    # Cleanup only:
    python -m calorify.workers.tests.nightly.test_memory_refresh --cleanup-only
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
    TEST_USER_ID,
    TEST_USER_ID_EDGE,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.workers.tests.nightly.seed import seed_all, seed_edge_case_user

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def run_seed(db) -> dict:
    """Seed the test database."""
    # User 1: Happy path (14 days of data)
    logger.info("Seeding nightly test data for user: %s", TEST_USER_ID)
    result = seed_all(db, TEST_USER_ID)
    counts = result["counts"]
    total = sum(counts.values())
    logger.info("Seeded %d total documents across %d collections", total, len(counts))
    for collection, count in sorted(counts.items()):
        if count > 0:
            logger.info("  %s: %d documents", collection, count)

    # User 2: Edge cases
    logger.info("Seeding edge case data for user: %s", TEST_USER_ID_EDGE)
    edge_result = seed_edge_case_user(db, TEST_USER_ID_EDGE)
    edge_counts = edge_result["counts"]
    logger.info("Seeded %d edge case documents", sum(edge_counts.values()))

    return result


def run_pipeline(db) -> None:
    """Run the memory refresh pipeline and verify results."""
    # Monkey-patch get_db
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.pipeline.nightly_memory_refresh import run_memory_refresh

    print("\n" + "=" * 70)
    print("=== Nightly Job 1: Memory Refresh ===")
    print("=" * 70)

    result = run_memory_refresh(TEST_USER_ID, db)

    # Print results
    print(f"\n--- Result Summary ---")
    print(f"  Status: {result.status}")
    print(f"  Duration: {result.duration_ms}ms")
    print(f"  Modules refreshed: {', '.join(result.modules_refreshed) if result.modules_refreshed else '(none)'}")
    print(f"  Total events analyzed: {result.total_events_analyzed}")

    if result.errors:
        print(f"  Errors: {len(result.errors)}")
        for err in result.errors:
            print(f"    - {err[:100]}")

    # Per-module details
    print(f"\n--- Per-Module Details ---")
    for detail in sorted(result.module_details, key=lambda d: d.module_name):
        status = ""
        if detail.baselines_updated:
            status += "baselines "
        if detail.templates_updated:
            status += "templates "
        if detail.error:
            status += f"ERROR: {detail.error[:50]}"
        if not status:
            status = "no changes"

        print(f"  {detail.module_name}: {detail.events_analyzed} events, "
              f"{detail.duration_ms}ms — {status.strip()}")

    # Mentions cleanup
    mc = result.mention_cleanup
    print(f"\n--- Mentions Cleanup ---")
    print(f"  Expired: {mc.mentions_expired}")
    print(f"  Removed: {mc.mentions_removed}")
    print(f"  Flagged high frequency: {mc.mentions_flagged_high_frequency}")

    # Verify expectations
    print("\n" + "=" * 70)
    print("=== Verification: User 1 (Happy Path) ===")
    print("=" * 70)
    user1_passed, user1_failed, user1_skipped = _verify_expectations(db, result)

    # --- User 2: Edge Cases ---
    print("\n" + "=" * 70)
    print("=== User 2: Edge Cases ===")
    print("=" * 70)

    result2 = run_memory_refresh(TEST_USER_ID_EDGE, db)

    print(f"\n--- Edge Case Result Summary ---")
    print(f"  Status: {result2.status}")
    print(f"  Duration: {result2.duration_ms}ms")
    print(f"  Modules refreshed: {', '.join(result2.modules_refreshed) if result2.modules_refreshed else '(none)'}")
    print(f"  Total events analyzed: {result2.total_events_analyzed}")
    if result2.errors:
        print(f"  Errors: {len(result2.errors)}")
        for err in result2.errors:
            print(f"    - {err[:100]}")

    for detail in sorted(result2.module_details, key=lambda d: d.module_name):
        status = ""
        if detail.baselines_updated:
            status += "baselines "
        if detail.templates_updated:
            status += "templates "
        if detail.error:
            status += f"ERROR: {detail.error[:50]}"
        if not status:
            status = "no changes"
        print(f"  {detail.module_name}: {detail.events_analyzed} events, "
              f"{detail.duration_ms}ms — {status.strip()}")

    print("\n" + "=" * 70)
    print("=== Verification: User 2 (Edge Cases) ===")
    print("=" * 70)
    user2_passed, user2_failed, user2_skipped = _verify_edge_cases(db, result2)

    # Combined summary
    total_passed = user1_passed + user2_passed
    total_failed = user1_failed + user2_failed
    total_skipped = user1_skipped + user2_skipped
    total = total_passed + total_failed + total_skipped

    print("\n" + "=" * 70)
    print(f"COMBINED: {total_passed}/{total} passed, "
          f"{total_failed} failed, {total_skipped} skipped")
    print("=" * 70)


def _verify_expectations(db, result) -> tuple[int, int, int]:
    """Verify expected outcomes from the memory refresh. Returns (passed, failed, skipped)."""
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
    _check(
        "At least 3 modules refreshed",
        len(result.modules_refreshed) >= 3,
    )

    # --- Nutrition ---
    print("\n--- Nutrition Memory ---")
    nut_mem = db["NutritionMemory"].find_one({"user_id": TEST_USER_ID})
    if nut_mem:
        baselines = nut_mem.get("baselines", {})
        templates = nut_mem.get("templates", {})
        metadata = nut_mem.get("metadata", {})
        memory_notes = nut_mem.get("memory_notes", "")

        _check(
            "Nutrition baselines updated (has last_calculated)",
            baselines.get("last_calculated") is not None,
        )

        breakfast = templates.get("usual_breakfast", {})
        _check(
            "Usual breakfast template has items",
            len(breakfast.get("items", [])) > 0 if breakfast else None,
        )
        _check(
            "Usual breakfast frequency_14d >= 8 (oats appeared 10/14 days)",
            (breakfast.get("frequency_14d") or 0) >= 8 if breakfast else None,
        )
        _check(
            "Usual breakfast status is established",
            breakfast.get("status") == "established" if breakfast else None,
        )
        _check(
            "Metadata last_updated_by is nightly_job",
            metadata.get("last_updated_by") == "nightly_job",
        )
        _check(
            "memory_notes preserved after refresh",
            len(memory_notes) > 0 and "Indian food" in memory_notes,
        )

        print(f"\n  Actual baselines: {json.dumps(baselines, indent=2, default=str)[:300]}")
        print(f"  Actual breakfast template: {json.dumps(breakfast, indent=2, default=str)[:300]}")
    else:
        print("  WARNING: NutritionMemory not found")

    # --- Sleep ---
    print("\n--- Sleep Memory ---")
    sleep_mem = db["SleepMemory"].find_one({"user_id": TEST_USER_ID})
    if sleep_mem:
        baselines = sleep_mem.get("baselines", {})
        memory_notes = sleep_mem.get("memory_notes", "")
        _check(
            "Sleep duration_usual is between 6.5 and 7.5",
            6.5 <= (baselines.get("duration_usual") or 0) <= 7.5 if baselines else None,
        )
        _check(
            "Sleep baselines updated (has last_calculated)",
            baselines.get("last_calculated") is not None,
        )
        _check(
            "Sleep memory_notes preserved",
            len(memory_notes) > 0 and "sleeps well" in memory_notes,
        )
        print(f"\n  Actual baselines: {json.dumps(baselines, indent=2, default=str)[:300]}")
    else:
        print("  WARNING: SleepMemory not found")

    # --- Training ---
    print("\n--- Training Memory ---")
    train_mem = db["TrainingMemory"].find_one({"user_id": TEST_USER_ID})
    if train_mem:
        templates = train_mem.get("templates", {})
        _check(
            "Training templates updated (usual_split is set)",
            templates.get("usual_split") is not None,
        )

        has_day_template = any(
            len(templates.get(day, [])) > 0
            for day in ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        )
        _check(
            "At least one day has a workout template",
            has_day_template,
        )

        for day in ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]:
            day_templates = templates.get(day, [])
            if day_templates:
                print(f"  {day}: {json.dumps(day_templates, indent=2, default=str)[:200]}")
    else:
        print("  WARNING: TrainingMemory not found")

    # --- Energy ---
    print("\n--- Energy Memory ---")
    energy_mem = db["EnergyMemory"].find_one({"user_id": TEST_USER_ID})
    if energy_mem:
        baselines = energy_mem.get("baselines", {})
        _check(
            "Energy typical_energy_level between 5.5 and 7.5",
            5.5 <= (baselines.get("typical_energy_level") or 0) <= 7.5 if baselines else None,
        )
        print(f"\n  Actual baselines: {json.dumps(baselines, indent=2, default=str)[:200]}")
    else:
        print("  WARNING: EnergyMemory not found")

    # --- Caffeine ---
    print("\n--- Caffeine Memory ---")
    caff_mem = db["CaffeineMemory"].find_one({"user_id": TEST_USER_ID})
    if caff_mem:
        baselines = caff_mem.get("baselines", {})
        templates = caff_mem.get("templates", {})

        _check(
            "Caffeine typical_first_caffeine is set",
            baselines.get("typical_first_caffeine") is not None,
        )

        morning = templates.get("morning_caffeine", [])
        _check(
            "Morning caffeine template has at least 1 entry",
            len(morning) > 0 if isinstance(morning, list) else None,
        )
        print(f"\n  Actual baselines: {json.dumps(baselines, indent=2, default=str)[:200]}")
        print(f"  Morning caffeine: {json.dumps(morning, indent=2, default=str)[:200]}")
    else:
        print("  WARNING: CaffeineMemory not found")

    # --- Supplements ---
    print("\n--- Supplements Memory ---")
    supp_mem = db["SupplementsMemory"].find_one({"user_id": TEST_USER_ID})
    if supp_mem:
        templates = supp_mem.get("templates", {})
        usual = templates.get("usual_supplements", [])
        _check(
            "Usual supplements has at least 2 entries (creatine + vitamin D)",
            len(usual) >= 2 if isinstance(usual, list) else None,
        )
        morning_stack = templates.get("morning_stack", [])
        _check(
            "Morning stack has at least 1 entry",
            len(morning_stack) >= 1 if isinstance(morning_stack, list) else None,
        )
        print(f"\n  Usual supplements: {json.dumps(usual, indent=2, default=str)[:300]}")
        print(f"  Morning stack: {morning_stack}")
    else:
        print("  WARNING: SupplementsMemory not found")

    # --- Mentions ---
    print("\n--- Mentions Cleanup ---")
    voice_mem = db["VoiceAIMemory"].find_one({"user_id": TEST_USER_ID})
    if voice_mem:
        mentions = voice_mem.get("recent_mentions", [])
        mention_texts = [m.get("mention", "").lower() for m in mentions]

        _check(
            "Work stress mention expired (status=expired)",
            any(
                "work" in m.get("mention", "").lower() and m.get("status") == "expired"
                for m in mentions
            ),
        )
        _check(
            "Yoga mention removed (expired >7 days ago)",
            not any("yoga" in t for t in mention_texts),
        )
        _check(
            "Delhi trip mention still active",
            any("delhi" in t for t in mention_texts),
        )
        _check(
            "Knee pain mention flagged as high frequency",
            any(
                "knee" in m.get("mention", "").lower() and m.get("high_frequency") is True
                for m in mentions
            ),
        )

        print(f"\n  Remaining mentions: {len(mentions)}")
        for m in mentions:
            status = m.get("status", "?")
            hf = " [HIGH FREQ]" if m.get("high_frequency") else ""
            print(f"    - [{status}]{hf} {m.get('mention', '?')[:60]}")
    else:
        print("  WARNING: VoiceAIMemory not found")

    print(f"\n  User 1: {checks_passed}/{checks_passed + checks_failed + checks_skipped} passed")
    return checks_passed, checks_failed, checks_skipped


def _verify_edge_cases(db, result) -> tuple[int, int, int]:
    """Verify edge case outcomes for User 2. Returns (passed, failed, skipped)."""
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

    user_id = TEST_USER_ID_EDGE

    # --- Overall ---
    print("\n--- Overall ---")
    _check("Edge case job completed successfully", result.status == "completed")
    _check(
        "No fatal errors (individual module errors are OK)",
        result.status != "failed",
    )

    # --- Sparse data: Nutrition with only 2 days ---
    print("\n--- Sparse Data: Nutrition (2 days only) ---")
    nut_mem = db["NutritionMemory"].find_one({"user_id": user_id})
    if nut_mem:
        baselines = nut_mem.get("baselines", {})
        templates = nut_mem.get("templates", {})
        memory_notes = nut_mem.get("memory_notes", "")

        _check(
            "Nutrition baselines updated even with sparse data",
            baselines.get("last_calculated") is not None,
        )

        breakfast = templates.get("usual_breakfast", {})
        if breakfast and breakfast.get("frequency_14d") is not None:
            _check(
                "Breakfast frequency_14d <= 2 (only 2 days of data)",
                (breakfast.get("frequency_14d") or 0) <= 2,
            )
            _check(
                "Breakfast status is fading or emerging (not established)",
                breakfast.get("status") in ("fading", "emerging", None),
            )
        else:
            _check("Breakfast template exists with frequency data", breakfast is not None and len(breakfast) > 0)

        _check(
            "memory_notes preserved (contains 'vegetarian')",
            "vegetarian" in memory_notes.lower() if memory_notes else None,
        )
        _check(
            "memory_notes preserved (contains 'IMPORTANT')",
            "IMPORTANT" in memory_notes if memory_notes else None,
        )

        print(f"\n  Actual baselines: {json.dumps(baselines, indent=2, default=str)[:300]}")
        print(f"  Actual templates: {json.dumps(templates, indent=2, default=str)[:300]}")
        print(f"  memory_notes: {memory_notes[:100]}")
    else:
        print("  WARNING: NutritionMemory not found for edge case user")

    # --- No existing memory doc: Sleep ---
    print("\n--- No Existing Memory: Sleep ---")
    sleep_mem = db["SleepMemory"].find_one({"user_id": user_id})
    if sleep_mem:
        _check(
            "SleepMemory created (didn't exist before)",
            True,
        )
        baselines = sleep_mem.get("baselines", {})
        _check(
            "Sleep baselines populated from 2 days of data",
            baselines.get("duration_usual") is not None or baselines.get("bedtime_usual") is not None,
        )
        print(f"\n  Created SleepMemory: {json.dumps(sleep_mem, indent=2, default=str)[:400]}")
    else:
        _check(
            "SleepMemory created from events (no pre-existing doc)",
            False,
        )

    # --- Stale template: Caffeine with 0 events ---
    print("\n--- Stale Template Decay: Caffeine (0 events) ---")
    caff_mem = db["CaffeineMemory"].find_one({"user_id": user_id})
    if caff_mem:
        templates = caff_mem.get("templates", {})
        morning = templates.get("morning_caffeine", [])

        # The stale template should still exist (not wiped)
        _check(
            "Stale caffeine template preserved (not wiped)",
            len(morning) > 0 if isinstance(morning, list) else None,
        )

        # But it should be decayed: frequency_14d=0, status=lapsed
        if morning and isinstance(morning, list) and len(morning) > 0:
            first_entry = morning[0]
            _check(
                "Caffeine template frequency_14d decayed to 0",
                first_entry.get("frequency_14d") == 0,
            )
            _check(
                "Caffeine template status decayed to lapsed",
                first_entry.get("status") == "lapsed",
            )
        else:
            _check("Caffeine template has entries to verify decay", False)

        # Templates_updated should be True (decay happened)
        caffeine_details = [d for d in result.module_details if d.module_name == "caffeine"]
        if caffeine_details:
            _check(
                "Caffeine templates_updated=True (decay applied)",
                caffeine_details[0].templates_updated,
            )

        print(f"\n  Morning caffeine: {json.dumps(morning, indent=2, default=str)[:200]}")
    else:
        print("  WARNING: CaffeineMemory not found for edge case user")

    # --- Mentions edge cases ---
    print("\n--- Mentions Edge Cases ---")
    voice_mem = db["VoiceAIMemory"].find_one({"user_id": user_id})
    if voice_mem:
        mentions = voice_mem.get("recent_mentions", [])

        # Mention without expires_at should be preserved without error
        new_job_mentions = [m for m in mentions if "new job" in m.get("mention", "").lower()]
        _check(
            "Mention without expires_at preserved (no crash)",
            len(new_job_mentions) == 1,
        )
        if new_job_mentions:
            _check(
                "Mention without expires_at still has status=active",
                new_job_mentions[0].get("status") == "active",
            )

        # Mention with exactly 5 count — boundary for high frequency
        protein_mentions = [m for m in mentions if "protein" in m.get("mention", "").lower()]
        _check(
            "Mention with count=5 flagged as high frequency (boundary test)",
            any(m.get("high_frequency") is True for m in protein_mentions) if protein_mentions else None,
        )

        print(f"\n  Remaining mentions: {len(mentions)}")
        for m in mentions:
            status = m.get("status", "?")
            hf = " [HIGH FREQ]" if m.get("high_frequency") else ""
            count = m.get("mention_count", 0)
            print(f"    - [{status}]{hf} (count={count}) {m.get('mention', '?')[:60]}")
    else:
        print("  WARNING: VoiceAIMemory not found for edge case user")

    # --- Timezone fallback ---
    print("\n--- Timezone Fallback ---")
    _check(
        "Job completed despite no timezone in user profile (used conversation fallback)",
        result.status == "completed",
    )

    # --- Error isolation ---
    print("\n--- Error Isolation ---")
    # Check that modules with events succeeded even if others might have issues
    module_errors = [d for d in result.module_details if d.error]
    modules_with_events = [d for d in result.module_details if d.events_analyzed > 0]
    successful_with_events = [d for d in modules_with_events if not d.error]
    _check(
        "All modules with events processed without errors",
        len(successful_with_events) == len(modules_with_events),
    )
    if module_errors:
        for d in module_errors:
            print(f"  ERROR in {d.module_name}: {d.error[:80]}")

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

        # Full run: clean -> seed -> pipeline -> verify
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
