"""
End-to-end test for the Recovery Engine.

Tests both stages:
1. Nightly pre-computation (fingerprint update + context storage)
2. Morning assessment (sleep trigger → full recovery assessment)

Four personas with different profiles, each with specific expected outcomes.

Usage:
    python -m calorify.workers.tests.recovery.test_recovery_engine
    python -m calorify.workers.tests.recovery.test_recovery_engine --seed-only
    python -m calorify.workers.tests.recovery.test_recovery_engine --cleanup-only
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

from calorify.workers.tests.recovery.conftest import (
    TEST_DB_NAME,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.workers.tests.recovery.seed import (
    EMMA_ID,
    JAKE_ID,
    MARCUS_ID,
    NIGHTLY_TIME,
    NOW,
    SARAH_ID,
    seed_all,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def run_seed(db) -> None:
    """Seed all four personas."""
    logger.info("Seeding recovery test data for 4 personas...")
    results = seed_all(db)
    for name, counts in results.items():
        total = sum(counts.values())
        logger.info("  %s: %d documents", name, total)


def run_pipeline(db) -> None:
    """Run the recovery engine for all four personas and verify."""
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.pipeline.nightly_recovery_precompute import run_recovery_precompute
    from calorify.app.recovery_engine.service import run_morning_assessment

    all_checks = {"passed": 0, "failed": 0, "skipped": 0}

    personas = [
        ("Sarah", SARAH_ID, _verify_sarah),
        ("Jake", JAKE_ID, _verify_jake),
        ("Marcus", MARCUS_ID, _verify_marcus),
        ("Emma", EMMA_ID, _verify_emma),
    ]

    for name, user_id, verify_fn in personas:
        print(f"\n{'='*70}")
        print(f"=== {name} ===")
        print(f"{'='*70}")

        # Stage 1: Nightly pre-computation
        print(f"\n--- Stage 1: Nightly Pre-computation ---")
        precompute_result = run_recovery_precompute(user_id, db, now=NIGHTLY_TIME)
        print(f"  Status: {precompute_result.status}")
        print(f"  Fingerprint updated: {precompute_result.fingerprint_updated}")
        print(f"  Pre-computed stored: {precompute_result.pre_computed_stored}")
        print(f"  Training events: {precompute_result.training_events_count}")
        print(f"  Data completeness: {precompute_result.data_completeness_score:.0%}")
        print(f"  Warnings: {precompute_result.warnings}")
        print(f"  Duration: {precompute_result.duration_ms}ms")
        if precompute_result.errors:
            print(f"  Errors: {precompute_result.errors}")

        if precompute_result.status != "completed":
            print(f"  SKIPPING morning assessment — pre-computation failed")
            continue

        # Check fingerprint was stored
        baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
        if baseline and baseline.get("fingerprint"):
            fp = baseline["fingerprint"]
            print(f"\n  Fingerprint:")
            for key in ["deposit_rate", "debt_tolerance", "recovery_curve_shape",
                        "sleep_sensitivity", "systemic_bleed_rate", "bank_strength",
                        "training_age", "stress_sensitivity"]:
                print(f"    {key}: {fp.get(key, '?')}")
            if fp.get("raw_assessment"):
                print(f"    Summary: {fp['raw_assessment'][:150]}")

        # Stage 2: Morning assessment
        print(f"\n--- Stage 2: Morning Assessment ---")
        assessment = run_morning_assessment(user_id, db, now=NOW)

        if assessment is None:
            print(f"  FAILED — no assessment produced")
            all_checks["failed"] += 1
            continue

        # Print assessment details
        print(f"  Confidence: {assessment.confidence}")
        print(f"  Phase: {assessment.phase}")
        print(f"  Bank: {assessment.bank.state} ({assessment.bank.balance}/100)")
        print(f"    Detail: {assessment.bank.detail[:100]}")

        print(f"\n  Sub-accounts:")
        for acc in assessment.accounts:
            print(f"    {acc.account}: {acc.balance}/100 ({acc.status_label}) — {acc.detail[:80]}")

        print(f"\n  Key factors:")
        for kf in assessment.key_factors:
            print(f"    - {kf}")

        if assessment.warnings:
            print(f"\n  Warnings:")
            for w in assessment.warnings:
                print(f"    ⚠ {w}")

        print(f"\n  Readiness: {assessment.readiness.recommendation[:150]}")

        if assessment.user_self_report:
            print(f"  Self-report: {assessment.user_self_report[:100]}")

        print(f"\n  Narrative:")
        print(f"    {assessment.narrative[:500]}")

        if assessment.contradictions_noted:
            print(f"\n  Contradictions: {assessment.contradictions_noted}")

        print(f"\n  Sleep: {assessment.sleep_summary}")
        print(f"  Training: {assessment.training_load_summary}")
        if assessment.nutrition_summary:
            print(f"  Nutrition: {assessment.nutrition_summary}")
        if assessment.stress_summary:
            print(f"  Stress: {assessment.stress_summary}")

        # Run persona-specific verification
        print(f"\n--- Verification: {name} ---")
        p, f, s = verify_fn(db, assessment, precompute_result)
        all_checks["passed"] += p
        all_checks["failed"] += f
        all_checks["skipped"] += s

    # Final summary
    total = all_checks["passed"] + all_checks["failed"] + all_checks["skipped"]
    print(f"\n{'='*70}")
    print(f"COMBINED: {all_checks['passed']}/{total} passed, "
          f"{all_checks['failed']} failed, {all_checks['skipped']} skipped")
    print(f"{'='*70}")


# ---------------------------------------------------------------------------
# Verification functions per persona
# ---------------------------------------------------------------------------


def _check_context():
    """Create a check function with counters."""
    counts = [0, 0, 0]  # passed, failed, skipped

    def check(description: str, condition: bool | None) -> None:
        if condition is None:
            print(f"  ? {description} (could not verify)")
            counts[2] += 1
        elif condition:
            print(f"  PASS {description}")
            counts[0] += 1
        else:
            print(f"  FAIL {description}")
            counts[1] += 1

    return check, counts


def _verify_sarah(db, assessment, precompute) -> tuple[int, int, int]:
    """Verify Sarah's assessment.

    Expected: lower body fatigued (heavy legs yesterday RPE 9 + sleep debt),
    upper body moderately recovered, bank moderate-to-low (sleep debt +
    luteal phase + work stress), narrative should mention sleep debt and
    legs, should NOT say "don't train."
    """
    check, counts = _check_context()

    # Pre-computation
    check("Pre-computation completed", precompute.status == "completed")
    check("Fingerprint updated", precompute.fingerprint_updated)
    check("Pre-computed context stored", precompute.pre_computed_stored)
    check("Has 6 training events", precompute.training_events_count == 6)

    # Assessment produced
    check("Assessment produced", assessment is not None)
    check("Has 4 sub-accounts", len(assessment.accounts) == 4)

    # Lower body should be significantly fatigued (heavy squats yesterday RPE 9 + sleep debt)
    lower = next((a for a in assessment.accounts if a.account == "lower_body"), None)
    check("Lower body account exists", lower is not None)
    if lower:
        check(
            f"Lower body balance 15-45 (got {lower.balance}) — heavy legs yesterday + sleep debt",
            15 <= lower.balance <= 45,
        )
        check(
            "Lower body status is significantly_fatigued or partially_recovered",
            lower.status_label in ("significantly_fatigued", "partially_recovered", "depleted"),
        )
        check(
            "Lower body detail mentions squats or legs",
            "squat" in lower.detail.lower() or "leg" in lower.detail.lower(),
        )

    # Upper body should be moderately recovered (pull day was 4 days ago)
    upper = next((a for a in assessment.accounts if a.account == "upper_body"), None)
    check("Upper body account exists", upper is not None)
    if upper:
        check(
            f"Upper body balance 50-85 (got {upper.balance}) — pull day 4 days ago",
            50 <= upper.balance <= 85,
        )
        check(
            "Upper body higher than lower body by at least 15 points",
            upper.balance >= (lower.balance + 15) if lower else None,
        )

    # Bank should be moderate-to-low (sleep debt + luteal + stress)
    check(
        f"Bank state is moderate or low (got {assessment.bank.state})",
        assessment.bank.state in ("moderate", "low"),
    )
    check(
        f"Bank balance 25-60 (got {assessment.bank.balance})",
        25 <= assessment.bank.balance <= 60,
    )

    # Narrative quality
    narrative_lower = assessment.narrative.lower()
    check(
        "Narrative mentions sleep",
        "sleep" in narrative_lower,
    )
    check(
        "Narrative mentions legs or lower body",
        "leg" in narrative_lower or "lower" in narrative_lower or "squat" in narrative_lower,
    )
    check(
        "Narrative does NOT say 'don't train' or 'skip training'",
        "don't train" not in narrative_lower and "skip training" not in narrative_lower,
    )
    check(
        "Key factors has at least 3 items",
        len(assessment.key_factors) >= 3,
    )

    return counts[0], counts[1], counts[2]


def _verify_jake(db, assessment, precompute) -> tuple[int, int, int]:
    """Verify Jake's assessment.

    Expected: moderate recovery overall (beginner, trained yesterday but
    slept okay), confidence should be medium (sparse data), all sub-accounts
    affected by high systemic bleed (full body → everything).
    """
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Confidence should be medium or low (sparse data, beginner)
    check(
        f"Confidence is medium or low (got {assessment.confidence})",
        assessment.confidence in ("medium", "low"),
    )

    # All sub-accounts should be moderately affected (full body yesterday = everything hit)
    for acc in assessment.accounts:
        if acc.account in ("lower_body", "upper_body"):
            check(
                f"{acc.account} balance 35-70 (got {acc.balance}) — full body yesterday",
                35 <= acc.balance <= 70,
            )

    # Bank should acknowledge weak bank for beginner
    check(
        f"Bank balance 35-70 (got {assessment.bank.balance}) — beginner weak bank",
        35 <= assessment.bank.balance <= 70,
    )

    # Data completeness should reflect gaps
    check(
        f"Data completeness below 80% (got {assessment.data_completeness:.0%})",
        assessment.data_completeness < 0.8,
    )

    # Narrative should not be alarming — moderate recovery, not crisis
    narrative_lower = assessment.narrative.lower()
    check(
        "Narrative does NOT say 'depleted' or 'critical'",
        "depleted" not in narrative_lower and "critical" not in narrative_lower,
    )

    return counts[0], counts[1], counts[2]


def _verify_marcus(db, assessment, precompute) -> tuple[int, int, int]:
    """Verify Marcus's assessment.

    Expected: cardiovascular + lower body moderately loaded (6 days running),
    upper body fresh, phase should be accumulation, bank should be moderate
    (strong bank handles the load well), should NOT flag as overtraining —
    this is planned accumulation.
    """
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)
    check(
        f"Has 13 training events (got {precompute.training_events_count})",
        precompute.training_events_count == 13,
    )

    # Phase should be accumulation (volume trending up)
    check(
        f"Phase is accumulation or maintenance (got {assessment.phase})",
        assessment.phase in ("accumulation", "maintenance"),
    )

    # Lower body + cardiovascular should be moderately loaded
    lower = next((a for a in assessment.accounts if a.account == "lower_body"), None)
    cardio = next((a for a in assessment.accounts if a.account == "cardiovascular"), None)
    upper = next((a for a in assessment.accounts if a.account == "upper_body"), None)

    if lower:
        check(
            f"Lower body balance 40-70 (got {lower.balance}) — hard intervals yesterday but fast recovery",
            40 <= lower.balance <= 70,
        )
    if cardio:
        check(
            f"Cardiovascular balance 35-75 (got {cardio.balance}) — 6 days running, fast recovery",
            35 <= cardio.balance <= 75,
        )
    if upper:
        check(
            f"Upper body balance 70-100 (got {upper.balance}) — runner, upper body fresh",
            70 <= upper.balance <= 100,
        )

    # Bank should be moderate (strong bank + good sleep)
    check(
        f"Bank state is full or moderate (got {assessment.bank.state}) — strong bank",
        assessment.bank.state in ("full", "moderate"),
    )
    check(
        f"Bank balance 50-95 (got {assessment.bank.balance}) — strong bank + great sleep",
        50 <= assessment.bank.balance <= 95,
    )

    # Should NOT flag as overtraining
    narrative_lower = assessment.narrative.lower()
    check(
        "Narrative does NOT say 'overtraining' or 'overtrained'",
        "overtraining" not in narrative_lower and "overtrained" not in narrative_lower,
    )

    # Confidence should be high (established user, complete data)
    check(
        f"Confidence is high (got {assessment.confidence})",
        assessment.confidence == "high",
    )

    # Should recommend easy run today (day after hard intervals)
    check(
        "Readiness mentions easy or light or recovery for today",
        any(word in assessment.readiness.recommendation.lower()
            for word in ["easy", "light", "recovery", "moderate"]),
    )

    return counts[0], counts[1], counts[2]


def _verify_emma(db, assessment, precompute) -> tuple[int, int, int]:
    """Verify Emma's assessment.

    Expected: bank should be low (5x/week + declining energy + alcohol),
    shoulder should be flagged, should suggest lighter week or deload,
    energy decline should be noted, alcohol impact visible.
    """
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Bank should be low (declining energy, high load, alcohol)
    check(
        f"Bank state is low or moderate (got {assessment.bank.state})",
        assessment.bank.state in ("low", "moderate"),
    )
    check(
        f"Bank balance 20-65 (got {assessment.bank.balance}) — compounding signals, adapted CrossFitter",
        20 <= assessment.bank.balance <= 65,
    )

    # Shoulder should be flagged in narrative or warnings
    narrative_lower = assessment.narrative.lower()
    all_text = narrative_lower + " ".join(w.lower() for w in assessment.warnings)
    check(
        "Shoulder mentioned in narrative or warnings",
        "shoulder" in all_text,
    )

    # Energy decline should be noted somewhere in the assessment
    full_text_for_energy = (
        all_text
        + " ".join(kf.lower() for kf in assessment.key_factors)
        + (assessment.contradictions_noted or "").lower()
    )
    check(
        "Energy decline or fatigue trend mentioned",
        any(word in full_text_for_energy for word in ["energy", "fatigue", "declining", "trend", "suppressed"]),
    )

    # Should suggest lighter approach
    readiness_lower = assessment.readiness.recommendation.lower()
    check(
        "Readiness suggests lighter approach or deload",
        any(word in readiness_lower for word in ["light", "easy", "deload", "reduce", "recovery", "rest"]),
    )

    # Alcohol should appear somewhere across the entire assessment
    full_text = (
        all_text
        + (assessment.nutrition_summary or "").lower()
        + (assessment.stress_summary or "").lower()
        + (assessment.sleep_summary or "").lower()
        + (assessment.contradictions_noted or "").lower()
    )
    check(
        "Alcohol mentioned somewhere in the assessment",
        "alcohol" in full_text or "drink" in full_text,
    )

    # Emma's self-report aligns with data — no contradiction expected
    if assessment.contradictions_noted:
        check(
            "No major contradictions (Emma feels beat up, data agrees)",
            "major" not in assessment.contradictions_noted.lower(),
        )
    else:
        check("No contradictions noted (correct — data and feel align)", True)

    # Should have warnings (3+ weeks high load, declining energy)
    check(
        f"Has at least 1 warning (got {len(assessment.warnings)})",
        len(assessment.warnings) >= 1,
    )

    return counts[0], counts[1], counts[2]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def run_cleanup(client) -> None:
    drop_test_db(client)
    logger.info("Test database dropped.")


def main() -> None:
    args = sys.argv[1:]
    client, db = get_test_db()

    try:
        if "--cleanup-only" in args:
            run_cleanup(client)
            return

        if "--seed-only" in args:
            cleanup_test_collections(db)
            run_seed(db)
            logger.info("Seed complete. DB preserved: %s", TEST_DB_NAME)
            return

        cleanup_test_collections(db)
        run_seed(db)
        run_pipeline(db)

        logger.info("Test DB preserved: %s. Run with --cleanup-only to drop.", TEST_DB_NAME)

    finally:
        client.close()


if __name__ == "__main__":
    main()
