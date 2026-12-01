"""
Nightly Job 2: Pattern Lifecycle — evaluates expired tracking instances,
updates parent pattern statistics, and removes completed instances.

Steps per expired instance:
1. Fetch parent Pattern definition
2. Evaluate outcome (LLM for TRACKING, code-only for BROKEN)
3. Archive evidence summary to Pattern.supporting_evidence
4. Update Pattern statistics + confidence + invalidation
5. Remove instance from UserActivePatterns

Input: user_id + DB connection
Output: PatternLifecycleResult
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId
from pydantic import BaseModel, Field

from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.nightly.pattern_outcome import (
    PatternOutcomeEvaluation,
    build_broken_evidence_summary,
    build_pattern_outcome_prompt,
)

logger = logging.getLogger(__name__)

# 1-day buffer after end_date before evaluating
EVALUATION_BUFFER_DAYS = 1


# ---------------------------------------------------------------------------
# Result Schema
# ---------------------------------------------------------------------------


class InstanceEvalDetail(BaseModel):
    """Result for a single instance evaluation."""

    instance_id: str
    pattern_id: str
    outcome_status: str = "pending"
    validation_result: str = "pending"
    was_llm_evaluated: bool = False
    confidence_changed: Optional[str] = None  # e.g. "observing → emerging"
    pattern_invalidated: bool = False
    error: Optional[str] = None


class PatternLifecycleResult(BaseModel):
    """Complete result for nightly pattern lifecycle."""

    status: str = "pending"  # pending, completed, skipped, failed
    completed_at: Optional[datetime] = None
    instances_evaluated: int = 0
    instances_confirmed: int = 0
    instances_broken: int = 0
    instances_inconclusive: int = 0
    instances_removed: int = 0
    patterns_upgraded: list[str] = Field(default_factory=list)
    patterns_invalidated: list[str] = Field(default_factory=list)
    instance_details: list[InstanceEvalDetail] = Field(default_factory=list)
    duration_ms: int = 0
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------


def run_pattern_lifecycle(user_id: str, db: Any, now: Optional[datetime] = None) -> PatternLifecycleResult:
    """Execute nightly pattern lifecycle for a single user.

    Args:
        user_id: The user to process.
        db: MongoDB database connection.

    Returns:
        PatternLifecycleResult with details of what was evaluated and updated.
    """
    started_at = time.time()
    result = PatternLifecycleResult()
    errors: list[str] = []

    try:
        now = now or datetime.now(timezone.utc)

        # ----- Step 1: Fetch UserActivePatterns -----
        active_doc = db["UserActivePatterns"].find_one({"user_id": user_id})

        if not active_doc or not active_doc.get("active_patterns"):
            logger.info("[PATTERN-LIFECYCLE] No active patterns for user %s", user_id)
            result.status = "skipped"
            result.completed_at = now
            result.duration_ms = round((time.time() - started_at) * 1000)
            return result

        instances = active_doc["active_patterns"]

        # ----- Step 2: Find instances ready for evaluation -----
        ready_instances = _find_ready_instances(instances, now)

        if not ready_instances:
            logger.info(
                "[PATTERN-LIFECYCLE] No expired instances for user %s (%d active)",
                user_id, len(instances),
            )
            result.status = "skipped"
            result.completed_at = now
            result.duration_ms = round((time.time() - started_at) * 1000)
            return result

        logger.info(
            "[PATTERN-LIFECYCLE] Found %d instance(s) ready for evaluation for user %s",
            len(ready_instances), user_id,
        )

        # ----- Step 3: Evaluate each instance sequentially -----
        for instance in ready_instances:
            instance_id = instance.get("instance_id", "unknown")
            pattern_id = instance.get("pattern_id", "unknown")

            try:
                detail = _evaluate_and_archive_instance(
                    db=db,
                    user_id=user_id,
                    instance=instance,
                    now=now,
                )
                result.instance_details.append(detail)
                result.instances_evaluated += 1

                if detail.validation_result == "confirmed":
                    result.instances_confirmed += 1
                elif detail.validation_result == "broken":
                    result.instances_broken += 1
                elif detail.validation_result == "inconclusive":
                    result.instances_inconclusive += 1

                if detail.confidence_changed:
                    result.patterns_upgraded.append(f"{pattern_id}: {detail.confidence_changed}")

                if detail.pattern_invalidated:
                    result.patterns_invalidated.append(pattern_id)

                if detail.error:
                    errors.append(f"{instance_id}: {detail.error}")
                else:
                    result.instances_removed += 1

            except Exception as exc:
                logger.error(
                    "[PATTERN-LIFECYCLE] Failed to evaluate instance %s: %s",
                    instance_id, exc, exc_info=True,
                )
                errors.append(f"{instance_id}: {exc}")
                result.instance_details.append(InstanceEvalDetail(
                    instance_id=instance_id,
                    pattern_id=pattern_id,
                    error=str(exc),
                ))

        # ----- Build result -----
        result.status = "completed"
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        result.duration_ms = round(elapsed)

        logger.info(
            "[PATTERN-LIFECYCLE] Complete: %d evaluated (%d confirmed, %d broken, "
            "%d inconclusive), %d removed, %d upgraded, %d invalidated, %.0fms",
            result.instances_evaluated,
            result.instances_confirmed,
            result.instances_broken,
            result.instances_inconclusive,
            result.instances_removed,
            len(result.patterns_upgraded),
            len(result.patterns_invalidated),
            elapsed,
        )

    except Exception as exc:
        logger.exception("[PATTERN-LIFECYCLE] Job failed")
        result.status = "failed"
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Job failed: {exc}"]
        result.duration_ms = round((time.time() - started_at) * 1000)

    return result


# ---------------------------------------------------------------------------
# Find Ready Instances
# ---------------------------------------------------------------------------


def _find_ready_instances(
    instances: list[dict[str, Any]],
    now: datetime,
) -> list[dict[str, Any]]:
    """Find instances whose relevance window has expired (with 1-day buffer).

    Ready if:
    - status is TRACKING or BROKEN
    - relevance_window.end_date + 1 day < now
    """
    ready = []

    for inst in instances:
        status = inst.get("status", "")
        if status not in ("tracking", "broken"):
            continue

        rw = inst.get("relevance_window", {})
        end_date = rw.get("end_date")

        if end_date is None:
            # No end date — check expires_at as fallback
            expires_at = inst.get("expires_at")
            if expires_at is not None:
                if isinstance(expires_at, datetime):
                    if expires_at.tzinfo is None:
                        expires_at = expires_at.replace(tzinfo=timezone.utc)
                    if expires_at < now:
                        ready.append(inst)
            continue

        # Ensure timezone-aware
        if isinstance(end_date, datetime) and end_date.tzinfo is None:
            end_date = end_date.replace(tzinfo=timezone.utc)

        # 1-day buffer
        evaluation_threshold = end_date + timedelta(days=EVALUATION_BUFFER_DAYS)

        if evaluation_threshold < now:
            ready.append(inst)

    return ready


# ---------------------------------------------------------------------------
# Evaluate & Archive
# ---------------------------------------------------------------------------


def _evaluate_and_archive_instance(
    db: Any,
    user_id: str,
    instance: dict[str, Any],
    now: datetime,
) -> InstanceEvalDetail:
    """Evaluate a single instance, update Pattern, remove from UserActivePatterns."""
    instance_id = instance.get("instance_id", "unknown")
    pattern_id = instance.get("pattern_id", "unknown")
    pattern_object_id = instance.get("pattern_object_id")

    detail = InstanceEvalDetail(
        instance_id=instance_id,
        pattern_id=pattern_id,
    )

    # ----- Fetch parent Pattern -----
    pattern = _fetch_pattern(db, pattern_id, pattern_object_id)
    if pattern is None:
        detail.error = "Parent pattern not found"
        logger.warning(
            "[PATTERN-LIFECYCLE] Pattern not found for instance %s (pattern_id=%s)",
            instance_id, pattern_id,
        )
        # Still remove the orphaned instance
        _remove_instance(db, user_id, instance_id)
        return detail

    # ----- Evaluate outcome -----
    status = instance.get("status", "tracking")

    if status == "broken":
        # Skip LLM — use existing judgment from Flow 3
        evidence_summary = build_broken_evidence_summary(instance)
        evaluation = PatternOutcomeEvaluation(
            outcome_status="not_occurred",
            validation_result="broken",
            evidence_summary=evidence_summary,
            evaluation_reasoning="Instance was marked as broken by post-conversation Flow 3.",
        )
        detail.was_llm_evaluated = False
        logger.info(
            "[PATTERN-LIFECYCLE] Instance %s: BROKEN (skipped LLM, using Flow 3 judgment)",
            instance_id,
        )
    else:
        # LLM evaluation for TRACKING instances
        t0 = time.time()
        try:
            messages, response_model = build_pattern_outcome_prompt(
                pattern=pattern,
                instance=instance,
                now=now,
            )

            llm = get_llm_provider("openai")
            evaluation = llm.complete_structured(
                messages=messages,
                response_model=response_model,
            )

            if isinstance(evaluation, dict):
                evaluation = PatternOutcomeEvaluation(**evaluation)

            detail.was_llm_evaluated = True
            elapsed = (time.time() - t0) * 1000
            logger.info(
                "[PATTERN-LIFECYCLE] Instance %s: LLM evaluated in %.0fms — "
                "outcome=%s, result=%s",
                instance_id, elapsed,
                evaluation.outcome_status,
                evaluation.validation_result,
            )

        except Exception as exc:
            logger.error(
                "[PATTERN-LIFECYCLE] LLM evaluation failed for %s: %s",
                instance_id, exc,
            )
            # Fallback: inconclusive
            evaluation = PatternOutcomeEvaluation(
                outcome_status="unknown",
                validation_result="inconclusive",
                evidence_summary=f"Evaluation failed: {exc}. Instance data preserved but outcome undetermined.",
                evaluation_reasoning=f"LLM call failed: {exc}",
            )
            detail.was_llm_evaluated = False

    detail.outcome_status = evaluation.outcome_status
    detail.validation_result = evaluation.validation_result

    # ----- Update parent Pattern -----
    contributes = instance.get("contributes_to_validation", True)

    if contributes:
        confidence_change, invalidated = _update_pattern_stats(
            db=db,
            pattern=pattern,
            evaluation=evaluation,
            instance=instance,
            now=now,
        )
        detail.confidence_changed = confidence_change
        detail.pattern_invalidated = invalidated

    # ----- Remove instance from UserActivePatterns -----
    _remove_instance(db, user_id, instance_id)

    return detail


# ---------------------------------------------------------------------------
# Pattern Stats Update
# ---------------------------------------------------------------------------


def _update_pattern_stats(
    db: Any,
    pattern: dict[str, Any],
    evaluation: PatternOutcomeEvaluation,
    instance: dict[str, Any],
    now: datetime,
) -> tuple[Optional[str], bool]:
    """Update the parent Pattern's statistics, confidence, and evidence.

    Returns:
        (confidence_change_description, was_invalidated)
    """
    pattern_oid = pattern.get("_id")
    stats = pattern.get("statistics", {})

    # --- Counters ---
    times_detected = stats.get("times_detected", 1)
    times_confirmed = stats.get("times_confirmed", 0)
    times_broken = stats.get("times_broken", 0)

    if evaluation.validation_result == "confirmed":
        times_confirmed += 1
    elif evaluation.validation_result == "broken":
        times_broken += 1
    # "inconclusive" doesn't increment either counter

    # --- Confirmation rate ---
    if times_detected > 0:
        confirmation_rate = times_confirmed / times_detected
    else:
        confirmation_rate = 0.0

    # --- Confidence progression ---
    current_confidence = pattern.get("confidence", "observing")
    new_confidence = current_confidence
    confidence_change = None

    if current_confidence == "observing" and times_confirmed >= 3:
        new_confidence = "emerging"
        confidence_change = "observing → emerging"
    elif (
        current_confidence == "emerging"
        and times_confirmed >= 7
        and confirmation_rate > 0.60
    ):
        new_confidence = "confirmed"
        confidence_change = "emerging → confirmed"

    # --- Invalidation check ---
    invalidated = False
    invalidation = pattern.get("invalidation", {})

    if (
        not invalidation.get("invalidated", False)
        and times_detected >= 5
        and confirmation_rate < 0.30
    ):
        invalidated = True

    # --- Build supporting evidence entry ---
    # Collect all event IDs from the instance
    all_event_ids = []
    for log in instance.get("daily_logs", []):
        all_event_ids.extend(log.get("relevant_event_ids", []))
    all_event_ids.extend(instance.get("triggering_events", []))
    all_event_ids.extend(instance.get("outcome_events", []))
    # Deduplicate
    all_event_ids = list(set(all_event_ids))

    evidence_entry = {
        "date": instance.get("triggered_at", now),
        "description": evaluation.evidence_summary,
        "event_ids": all_event_ids,
    }

    # --- Build MongoDB update ---
    mongo_update: dict[str, Any] = {
        "$set": {
            "statistics.times_confirmed": times_confirmed,
            "statistics.times_broken": times_broken,
            "statistics.confirmation_rate": round(confirmation_rate, 4),
            "statistics.last_detected": instance.get("triggered_at", now),
            "last_validated": now,
            "updated_at": now,
        },
        "$push": {
            "supporting_evidence": evidence_entry,
        },
    }

    if new_confidence != current_confidence:
        mongo_update["$set"]["confidence"] = new_confidence
        logger.info(
            "[PATTERN-LIFECYCLE] Pattern %s confidence: %s",
            pattern.get("pattern_id", "?"),
            confidence_change,
        )

    if invalidated:
        mongo_update["$set"]["invalidation.invalidated"] = True
        mongo_update["$set"]["invalidation.invalidation_reason"] = "contradicted_by_evidence"
        mongo_update["$set"]["invalidation.invalidated_at"] = now
        logger.info(
            "[PATTERN-LIFECYCLE] Pattern %s INVALIDATED (rate=%.0f%%, detections=%d)",
            pattern.get("pattern_id", "?"),
            confirmation_rate * 100,
            times_detected,
        )

    # --- Update user interaction from surfacing data ---
    surfacing = instance.get("surfacing_history", [])
    if surfacing:
        # Increment times_surfaced on the pattern
        current_surfaced = pattern.get("user_interaction", {}).get("times_surfaced", 0)
        mongo_update["$set"]["user_interaction.times_surfaced"] = (
            current_surfaced + len(surfacing)
        )
        mongo_update["$set"]["user_interaction.last_surfaced"] = (
            surfacing[-1].get("surfaced_at", now)
        )

        # Add user reactions
        for surf in surfacing:
            reaction = surf.get("user_reaction")
            if reaction:
                reaction_entry = {
                    "reaction": reaction if isinstance(reaction, str) else str(reaction),
                    "date": surf.get("surfaced_at", now),
                }
                mongo_update.setdefault("$push", {})
                if "user_interaction.user_reactions" not in mongo_update["$push"]:
                    mongo_update["$push"]["user_interaction.user_reactions"] = {
                        "$each": [reaction_entry],
                    }
                else:
                    mongo_update["$push"]["user_interaction.user_reactions"]["$each"].append(
                        reaction_entry,
                    )

    # --- Execute update ---
    try:
        db["Pattern"].update_one({"_id": pattern_oid}, mongo_update)
    except Exception as exc:
        logger.error(
            "[PATTERN-LIFECYCLE] Failed to update Pattern %s: %s",
            pattern.get("pattern_id", "?"), exc,
        )

    return confidence_change, invalidated


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fetch_pattern(
    db: Any,
    pattern_id: str,
    pattern_object_id: Optional[str],
) -> Optional[dict[str, Any]]:
    """Fetch the parent Pattern document."""
    # Try by _id first (faster, indexed)
    if pattern_object_id:
        try:
            oid = ObjectId(pattern_object_id) if ObjectId.is_valid(pattern_object_id) else pattern_object_id
            doc = db["Pattern"].find_one({"_id": oid})
            if doc:
                return doc
        except Exception:
            pass

    # Fallback: by pattern_id
    try:
        doc = db["Pattern"].find_one({"pattern_id": pattern_id})
        return doc
    except Exception:
        return None


def _remove_instance(db: Any, user_id: str, instance_id: str) -> None:
    """Remove a completed/evaluated instance from UserActivePatterns."""
    now = datetime.now(timezone.utc)
    try:
        result = db["UserActivePatterns"].update_one(
            {"user_id": user_id},
            {
                "$pull": {"active_patterns": {"instance_id": instance_id}},
                "$set": {
                    "metadata.last_updated": now,
                    "updated_at": now,
                },
            },
        )
        if result.modified_count > 0:
            logger.info(
                "[PATTERN-LIFECYCLE] Removed instance %s from user %s",
                instance_id, user_id,
            )
        else:
            logger.warning(
                "[PATTERN-LIFECYCLE] Instance %s not found for removal (user %s)",
                instance_id, user_id,
            )
    except Exception as exc:
        logger.error(
            "[PATTERN-LIFECYCLE] Failed to remove instance %s: %s",
            instance_id, exc,
        )
