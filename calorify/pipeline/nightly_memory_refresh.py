"""
Nightly Job 1: Memory Refresh — recalculates baselines, refreshes templates,
and cleans up expired mentions for a single user.

Three parts:
1. Per-module baselines + templates refresh (LLM-assisted, parallel)
2. Recent mentions cleanup (pure code)

Input: user_id + DB connection
Output: MemoryRefreshResult
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.nightly.memory_refresh import (
    build_memory_refresh_prompt,
    fetch_and_group_events,
    get_memory_collection,
    get_refreshable_modules,
)

logger = logging.getLogger(__name__)

MAX_PARALLEL = 5  # limit concurrent LLM calls


# Per-module decayed-status value for template-decay writes. Each module's
# template status enum only accepts a fixed set of values; writing the wrong
# one corrupts the memory and breaks the next read. Keep this aligned with
# the *TemplateStatus / *Status enums in each module's schema.
#
#  active/occasional/lapsed   → alcohol, caffeine, supplements
#  established/emerging/fading → nutrition, recovery, sleep, training
_MODULE_DECAY_STATUS: dict[str, str] = {
    "alcohol": "lapsed",
    "caffeine": "lapsed",
    "supplements": "lapsed",
    "nutrition": "fading",
    "recovery": "fading",
    "sleep": "fading",
    "training": "fading",
}

# Default if a new module is added without updating the map above. ``lapsed``
# is the safer fallback because it's accepted by the active/occasional family
# AND by the established/emerging family when written as the dropdown's
# off-state on UI-driven entries (still rejected by some schemas; the loud
# warning below makes that visible immediately).
_MODULE_DECAY_DEFAULT = "lapsed"


def _module_decayed_status(module_name: str) -> str:
    """Return the correct 'decayed' status for ``module_name``'s schema.

    Warns once if the module is unknown so adding a new module surfaces here.
    """
    val = _MODULE_DECAY_STATUS.get(module_name)
    if val is None:
        logger.warning(
            "[NIGHTLY-MEMORY-REFRESH] No decayed-status mapping for module=%s — "
            "falling back to %r. Add it to _MODULE_DECAY_STATUS in "
            "nightly_memory_refresh.py.",
            module_name, _MODULE_DECAY_DEFAULT,
        )
        return _MODULE_DECAY_DEFAULT
    return val


# ---------------------------------------------------------------------------
# Result Schema
# ---------------------------------------------------------------------------


class ModuleRefreshDetail(BaseModel):
    """Result for a single module's refresh."""

    module_name: str
    baselines_updated: bool = False
    templates_updated: bool = False
    events_analyzed: int = 0
    error: Optional[str] = None
    duration_ms: int = 0


class MentionCleanupDetail(BaseModel):
    """Result for the mentions cleanup step."""

    mentions_expired: int = 0
    mentions_removed: int = 0
    mentions_flagged_high_frequency: int = 0
    error: Optional[str] = None


class MemoryRefreshResult(BaseModel):
    """Complete result for nightly memory refresh."""

    status: str = "pending"  # pending, completed, failed
    completed_at: Optional[datetime] = None
    modules_refreshed: list[str] = Field(default_factory=list)
    module_details: list[ModuleRefreshDetail] = Field(default_factory=list)
    mention_cleanup: MentionCleanupDetail = Field(
        default_factory=MentionCleanupDetail,
    )
    total_modules_processed: int = 0
    total_events_analyzed: int = 0
    duration_ms: int = 0
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------


def run_memory_refresh(user_id: str, db: Any, now: Optional[datetime] = None) -> MemoryRefreshResult:
    """Execute nightly memory refresh for a single user.

    Args:
        user_id: The user to refresh.
        db: MongoDB database connection.

    Returns:
        MemoryRefreshResult with details of what was updated.
    """
    started_at = time.time()
    result = MemoryRefreshResult()
    errors: list[str] = []

    try:
        # ----- Resolve user timezone -----
        user_timezone = _get_user_timezone(db, user_id)
        logger.info(
            "[MEMORY-REFRESH] Starting for user %s (timezone: %s)",
            user_id, user_timezone,
        )

        now_utc = now or datetime.now(timezone.utc)

        # ----- Part 1: Per-module refresh (parallel) -----
        refreshable = get_refreshable_modules()
        logger.info(
            "[MEMORY-REFRESH] %d modules to refresh: %s",
            len(refreshable),
            [m["module_name"] for m in refreshable],
        )

        module_details = _refresh_all_modules(
            db=db,
            user_id=user_id,
            user_timezone=user_timezone,
            refreshable=refreshable,
            now=now_utc,
        )

        total_events = 0
        for detail in module_details:
            result.module_details.append(detail)
            total_events += detail.events_analyzed
            if detail.error:
                errors.append(f"{detail.module_name}: {detail.error}")
            elif detail.baselines_updated or detail.templates_updated:
                result.modules_refreshed.append(detail.module_name)

        result.total_modules_processed = len(module_details)
        result.total_events_analyzed = total_events

        # ----- Part 2: Mentions cleanup -----
        logger.info("[MEMORY-REFRESH] Running mentions cleanup")
        mention_result = _cleanup_mentions(db, user_id, now_utc)
        result.mention_cleanup = mention_result
        if mention_result.error:
            errors.append(f"Mentions cleanup: {mention_result.error}")

        # ----- Build final result -----
        result.status = "completed"
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        result.duration_ms = round(elapsed)

        logger.info(
            "[MEMORY-REFRESH] Complete: %d/%d modules refreshed, "
            "%d events analyzed, %d mentions expired, %.0fms total",
            len(result.modules_refreshed),
            result.total_modules_processed,
            total_events,
            mention_result.mentions_expired,
            elapsed,
        )

    except Exception as exc:
        logger.exception("[MEMORY-REFRESH] Job failed")
        result.status = "failed"
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Job failed: {exc}"]
        result.duration_ms = round((time.time() - started_at) * 1000)

    return result


# ---------------------------------------------------------------------------
# Part 1: Per-Module Refresh
# ---------------------------------------------------------------------------


def _refresh_all_modules(
    db: Any,
    user_id: str,
    user_timezone: str,
    refreshable: list[dict[str, Any]],
    now: datetime,
) -> list[ModuleRefreshDetail]:
    """Refresh baselines + templates for all modules in parallel."""

    def _refresh_one(module_info: dict[str, Any]) -> ModuleRefreshDetail:
        """Refresh a single module (runs in thread)."""
        module_name = module_info["module_name"]
        t0 = time.time()

        try:
            detail = _refresh_module(
                db=db,
                user_id=user_id,
                user_timezone=user_timezone,
                module_name=module_name,
                baselines_class=module_info["baselines_class"],
                templates_class=module_info["templates_class"],
                response_model=module_info["response_model"],
                now=now,
            )
            detail.duration_ms = round((time.time() - t0) * 1000)
            logger.info(
                "[MEMORY-REFRESH] %s: %dms, baselines=%s, templates=%s, events=%d",
                module_name, detail.duration_ms,
                detail.baselines_updated, detail.templates_updated,
                detail.events_analyzed,
            )
            return detail

        except Exception as exc:
            elapsed = round((time.time() - t0) * 1000)
            logger.error(
                "[MEMORY-REFRESH] %s failed in %dms: %s",
                module_name, elapsed, exc,
            )
            return ModuleRefreshDetail(
                module_name=module_name,
                error=str(exc),
                duration_ms=elapsed,
            )

    # Run in parallel
    details: list[ModuleRefreshDetail] = []
    with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as executor:
        futures = {
            executor.submit(_refresh_one, info): info["module_name"]
            for info in refreshable
        }
        for future in as_completed(futures):
            details.append(future.result())

    return details


def _refresh_module(
    db: Any,
    user_id: str,
    user_timezone: str,
    module_name: str,
    baselines_class: Any,
    templates_class: Any,
    response_model: type,
    now: datetime,
) -> ModuleRefreshDetail:
    """Refresh baselines + templates for a single module."""
    detail = ModuleRefreshDetail(module_name=module_name)

    # Fetch and group events
    grouped_events, total_count = fetch_and_group_events(
        db=db,
        user_id=user_id,
        module_name=module_name,
        user_timezone=user_timezone,
        lookback_days=14,
        now=now,
    )
    detail.events_analyzed = total_count

    if total_count == 0:
        # Check for stale templates that need decay (no LLM needed)
        decayed = _decay_stale_templates(db, user_id, module_name, now)
        if decayed:
            detail.templates_updated = True
            logger.info("[MEMORY-REFRESH] %s: no events, decayed %d stale template(s)", module_name, decayed)
        else:
            logger.info("[MEMORY-REFRESH] %s: no events in last 14 days, skipping", module_name)
        return detail

    # Fetch current memory
    memory_collection = get_memory_collection(module_name)
    current_memory = db[memory_collection].find_one({"user_id": user_id})

    current_baselines = {}
    current_templates = {}
    current_memory_notes = ""

    if current_memory:
        current_baselines = current_memory.get("baselines", {})
        current_templates = current_memory.get("templates", {})
        current_memory_notes = current_memory.get("memory_notes", "")

    # Build prompt and call LLM
    messages, resp_model = build_memory_refresh_prompt(
        module_name=module_name,
        grouped_events=grouped_events,
        total_events=total_count,
        current_baselines=current_baselines,
        current_templates=current_templates,
        current_memory_notes=current_memory_notes,
        user_timezone=user_timezone,
        now=now,
        baselines_class=baselines_class,
        templates_class=templates_class,
        response_model=response_model,
    )

    llm = get_llm_provider("openai")
    response = llm.complete_structured(
        messages=messages,
        response_model=resp_model,
    )

    if isinstance(response, dict):
        response_dict = response
    else:
        response_dict = response.model_dump()

    # Apply updates to MongoDB
    mongo_update: dict[str, Any] = {
        "$set": {
            "metadata.last_updated": now,
            "metadata.last_updated_by": "nightly_job",
            "updated_at": now,
        },
    }

    if "baselines" in response_dict and response_dict["baselines"]:
        mongo_update["$set"]["baselines"] = response_dict["baselines"]
        detail.baselines_updated = True

    if "templates" in response_dict and response_dict["templates"]:
        mongo_update["$set"]["templates"] = response_dict["templates"]
        detail.templates_updated = True

    if detail.baselines_updated or detail.templates_updated:
        if current_memory:
            db[memory_collection].update_one(
                {"user_id": user_id},
                mongo_update,
            )
        else:
            # Create new memory document
            new_doc: dict[str, Any] = {
                "user_id": user_id,
                "module": module_name,
            }
            for key, val in mongo_update["$set"].items():
                _set_nested(new_doc, key, val)
            db[memory_collection].insert_one(new_doc)

        logger.info(
            "[MEMORY-REFRESH] %s: updated (baselines=%s, templates=%s)%s",
            module_name,
            detail.baselines_updated,
            detail.templates_updated,
            f" — notes: {response_dict.get('refresh_notes')}"
            if response_dict.get("refresh_notes")
            else "",
        )

    return detail


# ---------------------------------------------------------------------------
# Part 2: Mentions Cleanup
# ---------------------------------------------------------------------------


def _cleanup_mentions(
    db: Any,
    user_id: str,
    now: datetime,
) -> MentionCleanupDetail:
    """Expire and clean up recent mentions in VoiceAIMemory.

    Rules:
    - Expire mentions where expires_at < now
    - Flag mentions with mention_count >= 5 as high frequency
    - Remove mentions that expired more than 7 days ago
    """
    result = MentionCleanupDetail()

    try:
        doc = db["VoiceAIMemory"].find_one(
            {"user_id": user_id},
            {"recent_mentions": 1},
        )

        if not doc or not doc.get("recent_mentions"):
            return result

        mentions = doc["recent_mentions"]
        updated_mentions = []
        seven_days_ago = now - timedelta(days=7)

        for mention in mentions:
            expires_at = mention.get("expires_at")

            # Skip if no expiry set
            if expires_at is None:
                updated_mentions.append(mention)
                continue

            # Ensure timezone-aware comparison
            if isinstance(expires_at, datetime) and expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)

            is_expired = expires_at < now
            is_old_expired = is_expired and expires_at < seven_days_ago

            if is_old_expired:
                # Remove completely — expired more than 7 days ago
                result.mentions_removed += 1
                continue

            if is_expired:
                # Mark as expired but keep for 7 days
                mention["status"] = "expired"
                result.mentions_expired += 1

            # Flag high-frequency mentions
            mention_count = mention.get("mention_count", 0)
            if mention_count >= 5 and not is_expired:
                mention["high_frequency"] = True
                result.mentions_flagged_high_frequency += 1

            updated_mentions.append(mention)

        # Write back if anything changed
        total_changes = (
            result.mentions_expired
            + result.mentions_removed
            + result.mentions_flagged_high_frequency
        )

        if total_changes > 0:
            db["VoiceAIMemory"].update_one(
                {"user_id": user_id},
                {
                    "$set": {
                        "recent_mentions": updated_mentions,
                        "updated_at": now,
                    },
                },
            )

        logger.info(
            "[MEMORY-REFRESH] Mentions cleanup: %d expired, %d removed, %d flagged",
            result.mentions_expired,
            result.mentions_removed,
            result.mentions_flagged_high_frequency,
        )

    except Exception as exc:
        logger.error(
            "[MEMORY-REFRESH] Mentions cleanup failed: %s", exc, exc_info=True,
        )
        result.error = str(exc)

    return result


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _decay_stale_templates(
    db: Any,
    user_id: str,
    module_name: str,
    now: datetime,
) -> int:
    """Decay templates that have 0 events in the last 14 days.

    Pure code — no LLM needed. Sets frequency_14d=0 and status to the
    fading/lapsed equivalent for each template entry that was previously
    non-fading.

    Returns the number of template entries decayed.
    """
    memory_collection = get_memory_collection(module_name)
    doc = db[memory_collection].find_one({"user_id": user_id})

    if not doc:
        return 0

    templates = doc.get("templates", {})
    if not templates:
        return 0

    # Status values that mean "already decayed" across all modules.
    fading_statuses = {"fading", "lapsed", None}

    # Per-module decayed-status value. Each module's template status enum
    # only accepts a fixed set of values; writing the wrong one corrupts the
    # memory. The previous implementation defaulted to "fading" whenever the
    # current status wasn't active/occasional, which broke caffeine /
    # supplements / alcohol (those only allow active/occasional/lapsed).
    #
    # Active/occasional/lapsed modules: alcohol, caffeine, supplements
    # Established/emerging/fading modules: nutrition, recovery, sleep, training
    decayed_status = _module_decayed_status(module_name)

    updated = False
    decay_count = 0

    def _decay_entry(entry: dict) -> bool:
        """Decay a single template entry. Returns True if changed."""
        current_status = entry.get("status")
        current_freq = entry.get("frequency_14d")

        # Skip if already fading/lapsed or has no status
        if current_status in fading_statuses and (current_freq is None or current_freq == 0):
            return False

        # Only decay if it has a frequency or status field (it's a tracked template)
        if current_freq is not None or current_status is not None:
            entry["frequency_14d"] = 0
            entry["status"] = decayed_status
            return True
        return False

    # Walk through templates and decay entries
    for key, value in templates.items():
        if isinstance(value, list):
            # List of template entries (e.g. morning_caffeine, usual_supplements)
            for entry in value:
                if isinstance(entry, dict) and _decay_entry(entry):
                    decay_count += 1
                    updated = True
        elif isinstance(value, dict):
            # Single template entry (e.g. usual_breakfast)
            if _decay_entry(value):
                decay_count += 1
                updated = True

    if updated:
        db[memory_collection].update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "templates": templates,
                    "metadata.last_updated": now,
                    "metadata.last_updated_by": "nightly_job",
                    "updated_at": now,
                },
            },
        )

    return decay_count


def _get_user_timezone(db: Any, user_id: str) -> str:
    """Get user timezone from VoiceAIMemory or default to UTC."""
    try:
        doc = db["VoiceAIMemory"].find_one(
            {"user_id": user_id},
            {"user_profile.timezone": 1, "preferences.timezone": 1},
        )
        if doc:
            tz = (
                doc.get("user_profile", {}).get("timezone")
                or doc.get("preferences", {}).get("timezone")
            )
            if tz:
                return tz
    except Exception:
        pass

    # Fallback: check the most recent conversation for user_timezone
    try:
        conv = db["Conversation"].find_one(
            {"user_id": user_id},
            {"user_timezone": 1},
            sort=[("started_at", -1)],
        )
        if conv and conv.get("user_timezone"):
            return conv["user_timezone"]
    except Exception:
        pass

    return "UTC"


def _set_nested(doc: dict[str, Any], path: str, value: Any) -> None:
    """Set a nested value in a dict using dot-notation path."""
    keys = path.split(".")
    current = doc
    for key in keys[:-1]:
        if key not in current:
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value
