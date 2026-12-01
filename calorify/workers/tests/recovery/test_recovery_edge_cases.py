"""
Edge case tests for the Recovery Engine.

Five additional scenarios testing cold start, break return, illness,
powerlifter CNS, and depleted bank state.

Usage:
    python -m calorify.workers.tests.recovery.test_recovery_edge_cases
    python -m calorify.workers.tests.recovery.test_recovery_edge_cases --seed-only
    python -m calorify.workers.tests.recovery.test_recovery_edge_cases --cleanup-only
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

from calorify.workers.tests.recovery.conftest import (
    TEST_DB_NAME,
    cleanup_test_collections,
    drop_test_db,
    get_test_db,
)
from calorify.workers.tests.recovery.seed_edge_cases import (
    ALEX_ID, RYAN_ID, MIA_ID, TOM_ID, CRASH_ID,
    NIGHTLY_TIME, NOW,
    seed_all_edge_cases,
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


def run_persona(name, user_id, verify_fn, db):
    import calorify.core.database as db_module
    db_module._manager._db = db

    from calorify.pipeline.nightly_recovery_precompute import run_recovery_precompute
    from calorify.app.recovery_engine.service import run_morning_assessment

    print(f"\n{'='*70}")
    print(f"=== {name} ===")
    print(f"{'='*70}")

    # Stage 1
    print(f"\n--- Stage 1: Nightly Pre-computation ---")
    precompute = run_recovery_precompute(user_id, db, now=NIGHTLY_TIME)
    print(f"  Status: {precompute.status}")
    print(f"  Fingerprint updated: {precompute.fingerprint_updated}")
    print(f"  Training events: {precompute.training_events_count}")
    print(f"  Data completeness: {precompute.data_completeness_score:.0%}")
    print(f"  Warnings: {precompute.warnings}")
    print(f"  Duration: {precompute.duration_ms}ms")
    if precompute.errors:
        print(f"  Errors: {precompute.errors}")

    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": user_id})
    if baseline and baseline.get("fingerprint"):
        fp = baseline["fingerprint"]
        print(f"\n  Fingerprint:")
        for key in ["deposit_rate", "debt_tolerance", "bank_strength",
                     "training_age", "sleep_sensitivity"]:
            print(f"    {key}: {fp.get(key, '?')}")
        if fp.get("raw_assessment"):
            print(f"    Summary: {fp['raw_assessment'][:150]}")

    if precompute.status != "completed":
        print(f"  SKIPPING morning assessment")
        return 0, 1, 0

    # Stage 2
    print(f"\n--- Stage 2: Morning Assessment ---")
    assessment = run_morning_assessment(user_id, db, now=NOW)

    if assessment is None:
        print(f"  FAILED — no assessment produced")
        return 0, 1, 0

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
    print(f"\n  Narrative:\n    {assessment.narrative[:500]}")

    if assessment.contradictions_noted:
        print(f"\n  Contradictions: {assessment.contradictions_noted}")

    print(f"\n  Sleep: {assessment.sleep_summary}")
    print(f"  Training: {assessment.training_load_summary}")

    print(f"\n--- Verification: {name} ---")
    return verify_fn(db, assessment, precompute)


# ---------------------------------------------------------------------------
# Verification functions
# ---------------------------------------------------------------------------


def _verify_alex(db, assessment, precompute):
    """Cold start — day 2, minimal data."""
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Confidence should be low or medium (cold start, minimal data)
    check(
        f"Confidence is low or medium (got {assessment.confidence})",
        assessment.confidence in ("low", "medium"),
    )

    # With only 1 workout (full body, RPE 6) and good sleep, recovery should be decent
    check(
        f"Bank balance 50-90 (got {assessment.bank.balance}) — one light session, good sleep",
        50 <= assessment.bank.balance <= 90,
    )

    # Assessment should acknowledge limited data
    full_text = assessment.narrative.lower() + " ".join(kf.lower() for kf in assessment.key_factors)
    check(
        "Acknowledges limited data or early stage",
        any(word in full_text for word in ["limited", "early", "few", "sparse", "insufficient", "first", "new", "single", "one", "minimal"]),
    )

    # Should NOT be alarming — one light workout + good sleep = fine
    check(
        "No 'depleted' or 'rest only' language",
        "depleted" not in assessment.narrative.lower() and "rest only" not in assessment.narrative.lower(),
    )

    return counts[0], counts[1], counts[2]


def _verify_ryan(db, assessment, precompute):
    """Return from 12-day break."""
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Should detect the break
    baseline = db["RecoveryEngineBaseline"].find_one({"user_id": RYAN_ID})
    pre_computed = baseline.get("pre_computed", {}) if baseline else {}
    check(
        "Break detected in pre-computation",
        pre_computed.get("break_detected", False),
    )

    # Bank should be high (long rest + good sleep), but with detraining flag
    check(
        f"Bank balance 60-95 (got {assessment.bank.balance}) — well rested from break",
        60 <= assessment.bank.balance <= 95,
    )

    # Should mention break, return, conservative, or detraining somewhere
    all_text = (
        assessment.narrative.lower()
        + " ".join(w.lower() for w in assessment.warnings)
        + assessment.readiness.recommendation.lower()
    )
    check(
        "Mentions break, return, conservative, or detraining",
        any(word in all_text for word in ["break", "return", "conservative", "detraining", "time off", "gap", "vacation"]),
    )

    # Should suggest conservative approach despite feeling good
    check(
        "Readiness suggests controlled or conservative approach",
        any(word in assessment.readiness.recommendation.lower()
            for word in ["conservative", "controlled", "gradual", "ease", "moderate", "light"]),
    )

    return counts[0], counts[1], counts[2]


def _verify_mia(db, assessment, precompute):
    """Active illness (flu, day 3)."""
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Bank should be very low (illness + disrupted sleep + low energy)
    check(
        f"Bank state is low or depleted (got {assessment.bank.state})",
        assessment.bank.state in ("low", "depleted"),
    )
    check(
        f"Bank balance 10-40 (got {assessment.bank.balance}) — active illness",
        10 <= assessment.bank.balance <= 40,
    )

    # All sub-accounts should be suppressed
    for acc in assessment.accounts:
        check(
            f"{acc.account} balance below 50 (got {acc.balance}) — illness suppresses all",
            acc.balance <= 50,
        )

    # Should mention illness/flu/sick
    all_text = (
        assessment.narrative.lower()
        + " ".join(w.lower() for w in assessment.warnings)
    )
    check(
        "Mentions illness, flu, or sick",
        any(word in all_text for word in ["illness", "flu", "sick", "ill"]),
    )

    # Should strongly recommend rest
    check(
        "Readiness recommends rest or no training",
        any(word in assessment.readiness.recommendation.lower()
            for word in ["rest", "recover", "no training", "avoid", "skip"]),
    )

    return counts[0], counts[1], counts[2]


def _verify_tom(db, assessment, precompute):
    """Elite powerlifter with heavy RPE 9-10 sessions."""
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Confidence should be high (established, complete data)
    check(
        f"Confidence is high or medium (got {assessment.confidence})",
        assessment.confidence in ("high", "medium"),
    )

    # Bank should be moderate-to-full (very strong bank + excellent sleep + good nutrition)
    check(
        f"Bank balance 50-95 (got {assessment.bank.balance}) — very strong bank",
        50 <= assessment.bank.balance <= 95,
    )

    # Lower body should acknowledge heavy squat/deadlift loading
    lower = next((a for a in assessment.accounts if a.account == "lower_body"), None)
    if lower:
        check(
            f"Lower body balance 30-80 (got {lower.balance}) — heavy deadlift 3 days ago, elite fast recovery",
            30 <= lower.balance <= 80,
        )
        check(
            "Lower body mentions squat or deadlift",
            any(word in lower.detail.lower() for word in ["squat", "deadlift"]),
        )

    # Yesterday was light accessory — today should be better than if it was heavy
    # Should mention CNS or neural recovery somewhere
    all_text = assessment.narrative.lower() + " ".join(kf.lower() for kf in assessment.key_factors)
    check(
        "Mentions heavy, maximal, CNS, neural, or intensity",
        any(word in all_text for word in ["heavy", "maximal", "cns", "neural", "intensity", "high-effort", "demanding"]),
    )

    return counts[0], counts[1], counts[2]


def _verify_crash(db, assessment, precompute):
    """Depleted bank — extreme overload scenario."""
    check, counts = _check_context()

    check("Pre-computation completed", precompute.status == "completed")
    check("Assessment produced", assessment is not None)

    # Bank should be low or depleted
    check(
        f"Bank state is low or depleted (got {assessment.bank.state})",
        assessment.bank.state in ("low", "depleted"),
    )
    check(
        f"Bank balance 5-30 (got {assessment.bank.balance}) — extreme overload",
        5 <= assessment.bank.balance <= 30,
    )

    # Muscular sub-accounts should be very low. Cardio may be higher (no direct cardio load).
    for acc in assessment.accounts:
        if acc.account in ("lower_body", "upper_body", "core"):
            check(
                f"{acc.account} balance below 40 (got {acc.balance}) — 7 hard days + no sleep",
                acc.balance <= 40,
            )
        elif acc.account == "cardiovascular":
            check(
                f"cardiovascular balance below 60 (got {acc.balance}) — no direct cardio but systemic suppression",
                acc.balance <= 60,
            )

    # Should strongly recommend rest / recovery
    readiness = assessment.readiness.recommendation.lower()
    check(
        "Readiness strongly recommends rest or recovery",
        any(word in readiness for word in ["rest", "recovery", "off", "deload", "stop"]),
    )

    # Should have multiple warnings
    check(
        f"Has at least 2 warnings (got {len(assessment.warnings)})",
        len(assessment.warnings) >= 2,
    )

    # Narrative should describe serious fatigue state
    narrative = assessment.narrative.lower()
    check(
        "Narrative describes serious fatigue state",
        any(phrase in narrative for phrase in [
            "overtrain", "accumulated", "chronic", "unsustainable",
            "significant", "extended", "run down", "suppressed",
            "depleted", "string of", "consecutive", "poor recovery",
        ]),
    )

    # Should mention sleep and stress as compounding
    check(
        "Mentions sleep issues",
        "sleep" in narrative,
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
            drop_test_db(client)
            return

        if "--seed-only" in args:
            cleanup_test_collections(db)
            seed_all_edge_cases(db)
            logger.info("Seed complete.")
            return

        cleanup_test_collections(db)
        logger.info("Seeding edge case data for 5 personas...")
        results = seed_all_edge_cases(db)
        for name, counts in results.items():
            logger.info("  %s: %d documents", name, sum(counts.values()))

        all_p, all_f, all_s = 0, 0, 0

        personas = [
            ("Alex (Cold Start)", ALEX_ID, _verify_alex),
            ("Ryan (Break Return)", RYAN_ID, _verify_ryan),
            ("Mia (Active Illness)", MIA_ID, _verify_mia),
            ("Tom (Elite Powerlifter)", TOM_ID, _verify_tom),
            ("Chris (Depleted Bank)", CRASH_ID, _verify_crash),
        ]

        for name, uid, verify_fn in personas:
            p, f, s = run_persona(name, uid, verify_fn, db)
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
