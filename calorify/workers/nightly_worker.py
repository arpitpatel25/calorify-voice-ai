"""
Nightly Worker — SQS-triggered Lambda that runs nightly jobs for a
single user.

Job 1: Memory Refresh (baselines + templates + mentions cleanup)
Job 2: Pattern Lifecycle (evaluate expired instances, update stats, cleanup)
Job 3: Recovery Pre-computation (fingerprint update, load analysis, pre-checks)

Each job is independently callable and testable via its pipeline module.
The worker orchestrates them sequentially. Jobs are independent.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import calorify.app._module_imports  # noqa: F401 — populates core.registry for memory_refresh
from calorify.core.database import get_db
from calorify.pipeline.nightly_memory_refresh import run_memory_refresh
from calorify.pipeline.nightly_pattern_lifecycle import run_pattern_lifecycle
from calorify.pipeline.menstrual_cycle_state import update_cycle_state
from calorify.pipeline.nightly_recovery_precompute import run_recovery_precompute

logger = logging.getLogger(__name__)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """SQS-triggered Lambda entry point.

    Processes one user per SQS message. Runs all nightly jobs sequentially.

    Message format:
        {"user_id": "...", "job_id": "..."}
    """
    results = []

    for record in event.get("Records", []):
        body = json.loads(record["body"])
        user_id = body["user_id"]
        job_id = body.get("job_id", "unknown")

        logger.info(
            "[NIGHTLY] Processing user %s (job_id: %s)",
            user_id, job_id,
        )

        try:
            result = _process_user(user_id, job_id)
            results.append(result)
        except Exception:
            logger.exception(
                "[NIGHTLY] Failed to process user %s", user_id,
            )
            results.append({
                "success": False,
                "user_id": user_id,
                "job_id": job_id,
                "error": "Unhandled exception",
            })

    return {"results": results}


def _process_user(user_id: str, job_id: str) -> dict[str, Any]:
    """Process all nightly jobs for a single user."""
    started_at = time.time()
    db = get_db()

    # ------------------------------------------------------------------
    # Job 1: Memory Refresh
    # ------------------------------------------------------------------
    logger.info("[NIGHTLY] Running Job 1: Memory Refresh for user %s", user_id)
    memory_result = run_memory_refresh(user_id, db)

    memory_summary = {
        "status": memory_result.status,
        "modules_refreshed": memory_result.modules_refreshed,
        "total_events_analyzed": memory_result.total_events_analyzed,
        "mentions_expired": memory_result.mention_cleanup.mentions_expired,
        "mentions_removed": memory_result.mention_cleanup.mentions_removed,
        "duration_ms": memory_result.duration_ms,
        "errors": memory_result.errors,
    }

    # ------------------------------------------------------------------
    # Menstrual Cycle State Update (after memory refresh, before patterns)
    # ------------------------------------------------------------------
    try:
        cycle_result = update_cycle_state(user_id, db)
        if cycle_result.get("updated"):
            logger.info(
                "[NIGHTLY] Cycle state updated for user %s: day %d, phase=%s",
                user_id,
                cycle_result["current_day"],
                cycle_result["current_phase"],
            )
    except Exception:
        logger.exception("[NIGHTLY] Cycle state update failed for user %s (non-fatal)", user_id)

    # ------------------------------------------------------------------
    # Job 2: Pattern Lifecycle
    # ------------------------------------------------------------------
    # Gated by ``settings.PATTERNS_ENABLED`` — when False (default),
    # skip the LLM evaluation entirely and return a synthetic "skipped"
    # summary so downstream dashboards still see the job reported.
    from calorify.core.config import settings as _settings

    if _settings.PATTERNS_ENABLED:
        logger.info("[NIGHTLY] Running Job 2: Pattern Lifecycle for user %s", user_id)
        pattern_result = run_pattern_lifecycle(user_id, db)

        pattern_summary = {
            "status": pattern_result.status,
            "instances_evaluated": pattern_result.instances_evaluated,
            "instances_confirmed": pattern_result.instances_confirmed,
            "instances_broken": pattern_result.instances_broken,
            "instances_inconclusive": pattern_result.instances_inconclusive,
            "instances_removed": pattern_result.instances_removed,
            "patterns_upgraded": pattern_result.patterns_upgraded,
            "patterns_invalidated": pattern_result.patterns_invalidated,
            "duration_ms": pattern_result.duration_ms,
            "errors": pattern_result.errors,
        }
        pattern_status = pattern_result.status
    else:
        logger.info(
            "[NIGHTLY] Job 2: Pattern Lifecycle — DISABLED via PATTERNS_ENABLED"
        )
        pattern_summary = {
            "status": "skipped",
            "instances_evaluated": 0,
            "instances_confirmed": 0,
            "instances_broken": 0,
            "instances_inconclusive": 0,
            "instances_removed": 0,
            "patterns_upgraded": 0,
            "patterns_invalidated": 0,
            "duration_ms": 0,
            "errors": [],
            "reason": "patterns disabled",
        }
        pattern_status = "skipped"

    # ------------------------------------------------------------------
    # Job 3: Recovery Pre-computation
    # ------------------------------------------------------------------
    logger.info("[NIGHTLY] Running Job 3: Recovery Pre-computation for user %s", user_id)
    recovery_result = run_recovery_precompute(user_id, db)

    recovery_summary = {
        "status": recovery_result.status,
        "fingerprint_updated": recovery_result.fingerprint_updated,
        "pre_computed_stored": recovery_result.pre_computed_stored,
        "training_events_count": recovery_result.training_events_count,
        "data_completeness": recovery_result.data_completeness_score,
        "warnings": recovery_result.warnings,
        "duration_ms": recovery_result.duration_ms,
        "errors": recovery_result.errors,
    }

    elapsed = round((time.time() - started_at) * 1000)
    logger.info(
        "[NIGHTLY] User %s processed in %dms (memory: %s, patterns: %s, recovery: %s)",
        user_id, elapsed,
        memory_result.status, pattern_status, recovery_result.status,
    )

    # Success if no job fatally failed
    success = (
        memory_result.status in ("completed", "skipped")
        and pattern_status in ("completed", "skipped")
        and recovery_result.status in ("completed", "skipped")
    )

    return {
        "success": success,
        "user_id": user_id,
        "job_id": job_id,
        "duration_ms": elapsed,
        "memory_refresh": memory_summary,
        "pattern_lifecycle": pattern_summary,
        "recovery_precompute": recovery_summary,
    }
