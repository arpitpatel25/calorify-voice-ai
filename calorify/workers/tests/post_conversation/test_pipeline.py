"""
End-to-end test for the Post-Conversation pipeline.

Runs _process_conversation() for two seeded conversations (standard + workout)
against a test database, then prints a detailed report of what each of the 4
flows did.

Usage:
    # From the project root (calorify_ai/):
    # 1. Ensure .env has MongoDB creds + OPENAI_API_KEY
    # 2. Run:
    python -m calorify.workers.tests.post_conversation.test_pipeline

    # To seed only (inspect data without running pipeline):
    python -m calorify.workers.tests.post_conversation.test_pipeline --seed-only

    # To clean up test DB:
    python -m calorify.workers.tests.post_conversation.test_pipeline --cleanup-only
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

from calorify.workers.tests.post_conversation.conftest import (
    TEST_DB_NAME,
    TEST_USER_ID,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.workers.tests.post_conversation.seed import seed_all

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Seed
# ---------------------------------------------------------------------------


def run_seed(db) -> dict:
    """Seed the test database with dummy data."""
    logger.info("Seeding test data for user: %s", TEST_USER_ID)
    result = seed_all(db, TEST_USER_ID)
    counts = result["counts"]
    total = sum(counts.values())
    logger.info("Seeded %d total documents across %d collections", total, len(counts))
    for collection, count in sorted(counts.items()):
        if count > 0:
            logger.info("  %s: %d documents", collection, count)
    return result


# ---------------------------------------------------------------------------
# Pipeline execution
# ---------------------------------------------------------------------------


def run_pipeline(db, seed_result: dict) -> None:
    """Run the post-conversation pipeline for both seeded conversations."""
    # Monkey-patch get_db to return our test DB
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.workers.post_conversation_worker import _process_conversation

    conv_ids = seed_result["conversation_ids"]

    # --- Conversation 1: Standard ---
    print("\n" + "=" * 70)
    print("=== Conversation 1: Standard Quick Call ===")
    print("=" * 70)
    logger.info("Processing standard conversation: %s", conv_ids["standard"])
    result1 = _process_conversation(conv_ids["standard"], TEST_USER_ID)
    _print_pipeline_result("Standard", result1)
    _print_flow_report(db, conv_ids["standard"], "Standard")

    # --- Conversation 2: Workout ---
    print("\n" + "=" * 70)
    print("=== Conversation 2: Workout Session ===")
    print("=" * 70)
    logger.info("Processing workout conversation: %s", conv_ids["workout"])
    result2 = _process_conversation(conv_ids["workout"], TEST_USER_ID)
    _print_pipeline_result("Workout", result2)
    _print_flow_report(db, conv_ids["workout"], "Workout")

    # --- Cross-conversation checks ---
    print("\n" + "=" * 70)
    print("=== Cross-Conversation Verification ===")
    print("=" * 70)
    _verify_expectations(db, conv_ids, seed_result)


def _print_pipeline_result(label: str, result: dict) -> None:
    """Print the raw pipeline result."""
    print(f"\n--- {label} Pipeline Result ---")
    print(f"  Success: {result.get('success')}")
    print(f"  Duration: {result.get('duration_ms', 'N/A')}ms")
    if result.get("error"):
        print(f"  ERROR: {result['error']}")


def _print_flow_report(db, conversation_id: str, label: str) -> None:
    """Read back the conversation and print detailed flow results."""
    from bson import ObjectId

    doc = db["Conversation"].find_one({"_id": ObjectId(conversation_id)})
    if not doc:
        print(f"  WARNING: Conversation {conversation_id} not found after processing")
        return

    post_conv = doc.get("post_conversation", {})

    # --- Flow 1: Event Storage ---
    es = post_conv.get("event_storage", {})
    print(f"\n  Flow 1 - Event Storage:")
    print(f"    Status: {es.get('status', 'unknown')}")
    print(f"    Events extracted: {es.get('events_extracted', 0)}")
    print(f"    Events stored: {es.get('events_stored', 0)}")
    modules = es.get("modules_with_events", [])
    print(f"    Modules: {', '.join(modules) if modules else '(none)'}")
    event_ids = es.get("event_ids", [])
    print(f"    Event IDs: {len(event_ids)}")
    if es.get("errors"):
        print(f"    Errors: {es['errors']}")

    # Print individual events
    if event_ids:
        print(f"    --- Stored Events ---")
        for eid in event_ids:
            _print_event(db, eid)

    # --- Flow 2: Pattern Activation ---
    pa = post_conv.get("pattern_activation", {})
    print(f"\n  Flow 2 - Pattern Activation:")
    print(f"    Status: {pa.get('status', 'unknown')}")
    print(f"    Patterns checked: {pa.get('patterns_checked', 0)}")
    print(f"    Patterns triggered: {pa.get('patterns_triggered', 0)}")
    triggered = pa.get("triggered_pattern_ids", [])
    if triggered:
        for pid in triggered:
            print(f"    -> Triggered: {pid}")
    if pa.get("errors"):
        print(f"    Errors: {pa['errors']}")

    # --- Flow 3: Pattern Update ---
    pu = post_conv.get("pattern_update", {})
    print(f"\n  Flow 3 - Pattern Update:")
    print(f"    Status: {pu.get('status', 'unknown')}")
    print(f"    Patterns surfaced: {pu.get('patterns_surfaced', 0)}")
    reactions = pu.get("user_reactions", [])
    if reactions:
        for r in reactions:
            print(f"    -> {r.get('pattern_id')}: {r.get('reaction')}")
    if pu.get("errors"):
        print(f"    Errors: {pu['errors']}")

    # --- Flow 4: Memory Update ---
    mu = post_conv.get("memory_update", {})
    print(f"\n  Flow 4 - Memory Update:")
    print(f"    Status: {mu.get('status', 'unknown')}")
    modules_updated = mu.get("modules_updated", [])
    print(f"    Modules updated: {', '.join(modules_updated) if modules_updated else '(none)'}")
    print(f"    New mentions extracted: {mu.get('new_mentions_extracted', 0)}")
    prefs = mu.get("preferences_changed", [])
    if prefs:
        print(f"    Preferences changed: {', '.join(prefs)}")
    if mu.get("errors"):
        print(f"    Errors: {mu['errors']}")

    # --- Workout Summary (if workout) ---
    if doc.get("mode") == "workout":
        ws = doc.get("conversation_summary")
        print(f"\n  Workout Summary:")
        if ws:
            print(f"    {ws[:200]}{'...' if len(str(ws)) > 200 else ''}")
        else:
            print(f"    (none generated)")


def _print_event(db, event_id: str) -> None:
    """Print a brief summary of a stored event."""
    from bson import ObjectId

    # Search across all event collections
    event_collections = [
        "CalorieEvent", "SleepEvent", "EnergyEvent", "TrainingEvent",
        "CaffeineEvent", "SupplementEvent", "AlcoholEvent", "MentalStateEvent",
        "InjuryEvent", "ContextualEvent", "HungerSatietyEvent",
        "BodyCompositionEvent", "RecoveryCheckin",
    ]

    try:
        oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
    except Exception:
        oid = event_id

    for coll_name in event_collections:
        doc = db[coll_name].find_one({"_id": oid})
        if doc:
            module = doc.get("module", coll_name)
            notes = doc.get("notes", "")
            summary = ""
            if module == "nutrition":
                foods = doc.get("foods", [])
                food_names = [f.get("food_name", "?") for f in foods[:3]]
                summary = f"({', '.join(food_names)})"
            elif module == "sleep":
                summary = f"(duration: {doc.get('duration_hours', '?')}h, quality: {doc.get('sleep_quality', '?')})"
            elif module == "energy":
                summary = f"(level: {doc.get('energy_level', '?')}/10)"
            elif module == "training":
                summary = f"(name: {doc.get('training_name', '?')})"
            elif module == "caffeine":
                summary = f"(source: {doc.get('source', '?')}, time: {doc.get('time_consumed', '?')})"
            elif module == "supplements":
                supps = doc.get("supplements_taken", [])
                names = [s.get("supplement_name", "?") for s in supps[:3]]
                summary = f"({', '.join(names)})"

            print(f"      [{module}] {event_id[:8]}... {summary}")
            return

    print(f"      [?] {event_id[:8]}... (not found in any event collection)")


def _verify_expectations(db, conv_ids: dict, seed_result: dict) -> None:
    """Verify expected outcomes from the pipeline run."""
    from bson import ObjectId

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

    # --- Conversation 1 expectations ---
    print("\n--- Conversation 1 (Standard) Expectations ---")
    doc1 = db["Conversation"].find_one({"_id": ObjectId(conv_ids["standard"])})
    if doc1:
        post1 = doc1.get("post_conversation", {})
        es1 = post1.get("event_storage", {})

        # Flow 1 checks
        _check(
            "Flow 1 completed",
            es1.get("status") == "completed",
        )
        _check(
            "Flow 1 stored at least 1 event",
            es1.get("events_stored", 0) > 0,
        )
        modules_found = es1.get("modules_with_events", [])
        for expected_module in ["nutrition", "sleep", "energy"]:
            _check(
                f"Flow 1 has {expected_module} events",
                expected_module in modules_found if modules_found else None,
            )

        # Flow 2 checks
        pa1 = post1.get("pattern_activation", {})
        _check(
            "Flow 2 completed or skipped",
            pa1.get("status") in ("completed", "skipped"),
        )
        triggered = pa1.get("triggered_pattern_ids", [])
        _check(
            "Flow 2 triggered late_dinner_poor_sleep pattern",
            "late_dinner_poor_sleep_test01" in triggered if triggered else None,
        )

        # Flow 3 checks
        pu1 = post1.get("pattern_update", {})
        _check(
            "Flow 3 completed or skipped",
            pu1.get("status") in ("completed", "skipped"),
        )

        # Flow 4 checks
        mu1 = post1.get("memory_update", {})
        _check(
            "Flow 4 completed",
            mu1.get("status") == "completed",
        )
    else:
        print("  WARNING: Conversation 1 not found")

    # --- Conversation 2 expectations ---
    print("\n--- Conversation 2 (Workout) Expectations ---")
    doc2 = db["Conversation"].find_one({"_id": ObjectId(conv_ids["workout"])})
    if doc2:
        post2 = doc2.get("post_conversation", {})
        es2 = post2.get("event_storage", {})

        _check(
            "Flow 1 completed",
            es2.get("status") == "completed",
        )
        _check(
            "Flow 1 stored at least 1 event",
            es2.get("events_stored", 0) > 0,
        )
        modules_found2 = es2.get("modules_with_events", [])
        _check(
            "Flow 1 has training events",
            "training" in modules_found2 if modules_found2 else None,
        )

        mu2 = post2.get("memory_update", {})
        _check(
            "Flow 4 completed",
            mu2.get("status") == "completed",
        )

        # Performance summary check
        perf_summary = doc2.get("performance_summary")
        _check(
            "Performance summary generated",
            perf_summary is not None,
        )
        if perf_summary:
            _check(
                "Performance summary has summary text",
                len(perf_summary.get("summary", "")) > 0,
            )
            _check(
                "Performance summary has session_quality",
                perf_summary.get("session_quality") in (
                    "strong", "normal", "below_normal",
                    "intentional_light", "insufficient_data",
                ),
            )
            _check(
                "Performance summary has key_observation",
                len(perf_summary.get("key_observation", "")) > 0,
            )
            print(f"\n  Performance Summary:")
            print(f"    Quality: {perf_summary.get('session_quality')}")
            print(f"    Volume vs baseline: {perf_summary.get('volume_vs_baseline', 'N/A')}")
            print(f"    Key observation: {perf_summary.get('key_observation', 'N/A')[:100]}")
            print(f"    Limiting factors: {perf_summary.get('limiting_factors', [])}")
            print(f"    Intentional light: {perf_summary.get('was_intentional_light', False)}")
            print(f"    Summary: {perf_summary.get('summary', '')[:200]}")
    else:
        print("  WARNING: Conversation 2 not found")

    # --- VoiceAIMemory checks ---
    print("\n--- VoiceAIMemory After Processing ---")
    memory = db["VoiceAIMemory"].find_one({"user_id": TEST_USER_ID})
    if memory:
        goals = memory.get("goals", {}).get("specific_goals", [])
        bench_goals = [g for g in goals if "bench" in g.get("description", "").lower() or "bench" in g.get("goal_description", "").lower()]
        bench_achieved = any(g.get("status") == "achieved" for g in bench_goals)
        _check(
            "Bench press goal updated to achieved",
            bench_achieved if bench_goals else None,
        )

        mentions = memory.get("recent_mentions", [])
        mention_texts = [m.get("mention", "").lower() for m in mentions]
        _check(
            "Delhi trip captured as recent mention",
            any("delhi" in t for t in mention_texts) if mentions else None,
        )
        _check(
            "Intermittent fasting captured",
            any("fasting" in t or "intermittent" in t for t in mention_texts) if mentions else None,
        )

        print(f"\n  Current goals: {len(goals)}")
        for g in goals:
            desc = g.get("description", g.get("goal_description", "?"))
            status = g.get("status", "?")
            print(f"    - [{status}] {desc}")

        print(f"\n  Recent mentions: {len(mentions)}")
        for m in mentions:
            print(f"    - [{m.get('status', '?')}] {m.get('mention', '?')[:60]}")
    else:
        print("  WARNING: VoiceAIMemory not found")

    # --- UserActivePatterns checks ---
    print("\n--- UserActivePatterns After Processing ---")
    active_doc = db["UserActivePatterns"].find_one({"user_id": TEST_USER_ID})
    if active_doc:
        active_patterns = active_doc.get("active_patterns", [])
        print(f"  Total active tracking instances: {len(active_patterns)}")
        for ap in active_patterns:
            pid = ap.get("pattern_id", "?")
            status = ap.get("status", "?")
            logs = ap.get("daily_logs", [])
            outcome = ap.get("outcome_status", "?")
            print(f"    - [{status}] {pid}: {len(logs)} daily log(s), outcome={outcome}")

        # Caffeine tracking instance checks
        caffeine_instances = [
            p for p in active_patterns
            if p.get("pattern_id") == "caffeine_late_sleep_test01"
        ]
        if caffeine_instances:
            ci = caffeine_instances[0]
            _check(
                "Caffeine tracking instance has >= 2 daily logs (updated with sleep data)",
                len(ci.get("daily_logs", [])) >= 2,
            )
        else:
            _check("Caffeine tracking instance still exists", False)

        # Training-sleep-energy sequence checks
        seq_instances = [
            p for p in active_patterns
            if p.get("pattern_id") == "training_sleep_energy_seq_test01"
        ]
        if seq_instances:
            si = seq_instances[0]
            _check(
                "Training sequence instance has >= 2 daily logs (updated with sleep+energy)",
                len(si.get("daily_logs", [])) >= 2,
            )
            sp = si.get("sequence_progress", {})
            _check(
                "Training sequence: steps_completed > 1 (sleep/energy confirmed)",
                sp.get("steps_completed", 0) > 1 if sp else None,
            )
        else:
            _check("Training sequence tracking instance still exists", False)

        # Late dinner pattern should have been activated (new instance)
        late_dinner_instances = [
            p for p in active_patterns
            if p.get("pattern_id") == "late_dinner_poor_sleep_test01"
        ]
        _check(
            "Late dinner pattern activated (new tracking instance created)",
            len(late_dinner_instances) > 0,
        )

        # Alcohol and cycle patterns should NOT have instances
        alcohol_instances = [
            p for p in active_patterns
            if p.get("pattern_id") == "weekend_alcohol_recovery_test01"
        ]
        _check(
            "Alcohol pattern NOT activated (no matching events)",
            len(alcohol_instances) == 0,
        )
    else:
        print("  WARNING: UserActivePatterns not found")

    # --- Summary ---
    print("\n" + "=" * 70)
    total = checks_passed + checks_failed + checks_skipped
    print(f"Verification: {checks_passed}/{total} passed, "
          f"{checks_failed} failed, {checks_skipped} skipped")
    print("=" * 70)


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


def run_cleanup(client) -> None:
    """Drop the test database."""
    drop_test_db(client)
    logger.info("Test database dropped.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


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
            seed_result = run_seed(db)
            logger.info("Seed complete. DB preserved for inspection: %s", TEST_DB_NAME)
            logger.info(
                "Conversation IDs: standard=%s, workout=%s",
                seed_result["conversation_ids"]["standard"],
                seed_result["conversation_ids"]["workout"],
            )
            return

        # Full run: clean -> seed -> pipeline -> report
        cleanup_test_collections(db)
        seed_result = run_seed(db)
        run_pipeline(db, seed_result)

        # Preserve DB for inspection
        logger.info(
            "Test DB preserved: %s. Run with --cleanup-only to drop.",
            TEST_DB_NAME,
        )

    finally:
        client.close()


if __name__ == "__main__":
    main()
