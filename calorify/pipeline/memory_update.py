"""
Flow 4: Memory Update — updates user memory (core profile + module-specific)
based on the completed conversation.

Two phases:
1. Core Memory (always runs) — updates VoiceAIMemory (profile, preferences,
   goals, recent mentions).
2. Module Memory (per affected module) — updates per-module memory documents
   (memory_notes, structured fields). Template status is NEVER updated here.

Input: Conversation + EventStorageResult (from Flow 1) + DB
Output: MemoryUpdateResult
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from calorify.app.conversation.schema import (
    Conversation,
    EventStorageResult,
    MemoryUpdateResult,
    PostProcessingStatus,
)
from calorify.core.llm import get_llm_provider
from calorify.workers.prompts.post_conversation.core_memory_update import (
    CoreMemoryUpdateLLMResponse,
    build_core_memory_update_prompt,
)
from calorify.workers.prompts.post_conversation.module_memory_update import (
    ModuleMemoryUpdateLLMResponse,
    build_module_memory_update_prompt,
)

logger = logging.getLogger(__name__)


def run_memory_update(
    conversation: Conversation,
    event_result: Optional[EventStorageResult],
    db: Any,
) -> MemoryUpdateResult:
    """Execute Flow 4: Memory Update.

    Args:
        conversation: The completed Conversation document.
        event_result: Results from Flow 1 (stored events), may be None.
        db: MongoDB database connection.

    Returns:
        MemoryUpdateResult with update details.
    """
    started_at = time.time()
    result = MemoryUpdateResult(status=PostProcessingStatus.PENDING)
    errors: list[str] = []
    user_id = conversation.user_id

    try:
        # Check for empty transcript
        if not conversation.transcript.speech_chunks:
            logger.info("[MEMORY-UPDATE] Empty transcript, skipping")
            result.status = PostProcessingStatus.SKIPPED
            result.completed_at = datetime.now(timezone.utc)
            return result

        llm = get_llm_provider("openai")

        # ------------------------------------------------------------------
        # Phase 1: Core Memory Update (always runs)
        # ------------------------------------------------------------------
        logger.info("[MEMORY-UPDATE] Phase 1: Core memory update")
        t0 = time.time()

        core_updates = _run_core_memory_update(
            conversation=conversation,
            event_result=event_result,
            user_id=user_id,
            db=db,
            llm=llm,
        )

        if core_updates.get("error"):
            errors.append(f"Core memory: {core_updates['error']}")
        else:
            result.new_mentions_extracted = core_updates.get("new_mentions", 0)
            result.preferences_changed = core_updates.get("preferences_changed", [])

        logger.info(
            "[MEMORY-UPDATE] Phase 1 complete: %.0fms, %d profile updates, "
            "%d preference updates, %d new mentions",
            (time.time() - t0) * 1000,
            core_updates.get("profile_count", 0),
            core_updates.get("preference_count", 0),
            core_updates.get("new_mentions", 0),
        )

        # ------------------------------------------------------------------
        # Phase 2: Per-Module Memory Update (for affected modules)
        # ------------------------------------------------------------------
        modules_updated: list[str] = []

        if event_result and event_result.modules_with_events:
            from concurrent.futures import ThreadPoolExecutor, as_completed

            MAX_PARALLEL = 5  # limit concurrent LLM calls

            affected_modules = event_result.modules_with_events
            logger.info(
                "[MEMORY-UPDATE] Phase 2: Module memory update for %d modules (parallel)",
                len(affected_modules),
            )

            def _update_module(module_name):
                """Update one module's memory (runs in thread)."""
                t1 = time.time()
                try:
                    thread_llm = get_llm_provider("openai")
                    module_result = _run_module_memory_update(
                        module_name=module_name,
                        conversation=conversation,
                        event_result=event_result,
                        user_id=user_id,
                        db=db,
                        llm=thread_llm,
                    )
                    elapsed = (time.time() - t1) * 1000
                    logger.info(
                        "[MEMORY-UPDATE] Phase 2 [%s]: %.0fms, updated=%s",
                        module_name, elapsed,
                        module_result.get("updated", False),
                    )
                    return module_name, module_result
                except Exception as exc:
                    elapsed = (time.time() - t1) * 1000
                    logger.error(
                        "[MEMORY-UPDATE] Phase 2 [%s] failed in %.0fms: %s",
                        module_name, elapsed, exc,
                    )
                    return module_name, {"error": str(exc)}

            with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as executor:
                futures = {
                    executor.submit(_update_module, mn): mn
                    for mn in affected_modules
                }
                for future in as_completed(futures):
                    module_name, module_result = future.result()
                    if module_result.get("error"):
                        errors.append(f"{module_name}: {module_result['error']}")
                    elif module_result.get("updated"):
                        modules_updated.append(module_name)
        else:
            logger.info("[MEMORY-UPDATE] Phase 2: No modules with events, skipping")

        # Build result
        result.status = PostProcessingStatus.COMPLETED
        result.completed_at = datetime.now(timezone.utc)
        result.modules_updated = modules_updated
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        logger.info(
            "[MEMORY-UPDATE] Complete: %d modules updated, %d new mentions, "
            "%.0fms total",
            len(modules_updated),
            result.new_mentions_extracted,
            elapsed,
        )

    except Exception as exc:
        logger.exception("[MEMORY-UPDATE] Flow failed")
        result.status = PostProcessingStatus.FAILED
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Flow failed: {exc}"]

    return result


# ---------------------------------------------------------------------------
# Phase 1: Core Memory
# ---------------------------------------------------------------------------


def _run_core_memory_update(
    conversation: Conversation,
    event_result: Optional[EventStorageResult],
    user_id: str,
    db: Any,
    llm: Any,
) -> dict[str, Any]:
    """Fetch VoiceAIMemory, call LLM, apply updates.

    Returns a summary dict with counts and any error.
    """
    try:
        # Fetch current core memory
        current_memory = db["VoiceAIMemory"].find_one({"user_id": user_id})
        if current_memory is None:
            logger.warning(
                "[MEMORY-UPDATE] No VoiceAIMemory found for user %s", user_id,
            )
            current_memory = {}

        # Build prompt and call LLM
        messages, response_model = build_core_memory_update_prompt(
            conversation=conversation,
            current_memory=current_memory,
            event_result=event_result,
        )

        response = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(response, dict):
            response = CoreMemoryUpdateLLMResponse(**response)

        # Apply updates to MongoDB.
        #
        # IMPORTANT: the LLM returns `new_value: str` for every FieldUpdate,
        # regardless of the target field's declared type. Previously we
        # $set the raw string straight into Mongo, which corrupted list/
        # enum/bool/int fields (see Bug #6 RCA). Now we validate each
        # update against the VoiceAIMemory schema BEFORE writing, coerce
        # the string to the target type where possible, and drop the
        # update (with a warning log) when coercion fails.
        update_ops: dict[str, Any] = {}
        preferences_changed: list[str] = []
        rejected_count = 0

        # Profile updates
        for update in response.profile_updates:
            coerced = _coerce_memory_field_update(
                update.field_path, update.new_value,
            )
            if coerced is _REJECTED:
                logger.warning(
                    "[MEMORY-UPDATE] rejected profile_update %s='%s' — field unknown or value not coercible",
                    update.field_path, update.new_value,
                )
                rejected_count += 1
                continue
            update_ops[update.field_path] = coerced

        # Preference updates
        for update in response.preference_updates:
            coerced = _coerce_memory_field_update(
                update.field_path, update.new_value,
            )
            if coerced is _REJECTED:
                logger.warning(
                    "[MEMORY-UPDATE] rejected preference_update %s='%s' — field unknown or value not coercible",
                    update.field_path, update.new_value,
                )
                rejected_count += 1
                continue
            update_ops[update.field_path] = coerced
            preferences_changed.append(update.field_path)

        if rejected_count > 0:
            logger.warning(
                "[MEMORY-UPDATE] %d LLM update(s) rejected by schema validation",
                rejected_count,
            )

        # Goal updates — new goals
        goal_push_ops: list[dict[str, Any]] = []
        for goal in response.goal_updates.new_goals:
            goal_push_ops.append(goal.model_dump())

        # Goal updates — status changes (update in-place via targeted update)
        for status_change in response.goal_updates.status_changes:
            # We store the status change; the actual array update is done
            # with a targeted query below
            _apply_goal_status_change(db, user_id, status_change)

        # Goal updates — focus changes
        for focus_change in response.goal_updates.focus_changes:
            _apply_focus_change(db, user_id, focus_change)

        # Mention updates — new mentions
        new_mention_ops: list[dict[str, Any]] = []
        for mention in response.recent_mention_updates.new_mentions:
            mention_doc = mention.model_dump()
            mention_doc["first_mentioned"] = datetime.now(timezone.utc)
            mention_doc["last_mentioned"] = datetime.now(timezone.utc)
            new_mention_ops.append(mention_doc)

        # Mention updates — re-mentions (update last_mentioned timestamp)
        for re_mention in response.recent_mention_updates.re_mentions:
            _update_re_mention(db, user_id, re_mention)

        # Execute the main $set + $push update
        mongo_update: dict[str, Any] = {}

        if update_ops:
            mongo_update["$set"] = update_ops

        if goal_push_ops:
            mongo_update.setdefault("$push", {})
            mongo_update["$push"]["goals.active_goals"] = {"$each": goal_push_ops}

        if new_mention_ops:
            mongo_update.setdefault("$push", {})
            mongo_update["$push"]["recent_mentions"] = {"$each": new_mention_ops}

        if mongo_update:
            # Always update the timestamp
            mongo_update.setdefault("$set", {})
            mongo_update["$set"]["updated_at"] = datetime.now(timezone.utc)

            db["VoiceAIMemory"].update_one(
                {"user_id": user_id},
                mongo_update,
            )

        return {
            "profile_count": len(response.profile_updates),
            "preference_count": len(response.preference_updates),
            "new_mentions": len(response.recent_mention_updates.new_mentions),
            "preferences_changed": preferences_changed,
        }

    except Exception as exc:
        logger.error("[MEMORY-UPDATE] Core memory update failed: %s", exc, exc_info=True)
        return {"error": str(exc)}


def _apply_goal_status_change(db: Any, user_id: str, status_change: Any) -> None:
    """Update the status of an existing goal in VoiceAIMemory."""
    try:
        # Try goals.specific_goals first (primary path), fallback to goals.active_goals
        result = db["VoiceAIMemory"].update_one(
            {
                "user_id": user_id,
                "goals.specific_goals.description": status_change.goal_description,
            },
            {
                "$set": {
                    "goals.specific_goals.$.status": status_change.new_status,
                    "goals.specific_goals.$.status_reason": status_change.reason,
                    "goals.specific_goals.$.status_changed_at": datetime.now(timezone.utc),
                },
            },
        )
        if result.modified_count == 0:
            # Fallback: fuzzy match — LLM may have slightly reworded the description
            doc = db["VoiceAIMemory"].find_one({"user_id": user_id})
            if doc:
                matched = False
                goal_desc_lower = status_change.goal_description.lower()
                # Search specific_goals
                for i, goal in enumerate(doc.get("goals", {}).get("specific_goals", [])):
                    existing_desc = goal.get("description", "").lower()
                    if (goal_desc_lower in existing_desc or existing_desc in goal_desc_lower
                            or _fuzzy_goal_match(goal_desc_lower, existing_desc)):
                        db["VoiceAIMemory"].update_one(
                            {"user_id": user_id},
                            {"$set": {
                                f"goals.specific_goals.{i}.status": status_change.new_status,
                                f"goals.specific_goals.{i}.status_reason": status_change.reason,
                                f"goals.specific_goals.{i}.status_changed_at": datetime.now(timezone.utc),
                            }},
                        )
                        matched = True
                        break
                if not matched:
                    # Search active_goals
                    for i, goal in enumerate(doc.get("goals", {}).get("active_goals", [])):
                        existing_desc = goal.get("description", "").lower()
                        if (goal_desc_lower in existing_desc or existing_desc in goal_desc_lower
                                or _fuzzy_goal_match(goal_desc_lower, existing_desc)):
                            db["VoiceAIMemory"].update_one(
                                {"user_id": user_id},
                                {"$set": {
                                    f"goals.active_goals.{i}.status": status_change.new_status,
                                    f"goals.active_goals.{i}.status_reason": status_change.reason,
                                    f"goals.active_goals.{i}.status_changed_at": datetime.now(timezone.utc),
                                }},
                            )
                            break
    except Exception:
        logger.warning(
            "[MEMORY-UPDATE] Failed to update goal status for '%s'",
            status_change.goal_description,
        )


def _apply_focus_change(db: Any, user_id: str, focus_change: Any) -> None:
    """Add or remove a focus area in VoiceAIMemory."""
    try:
        if focus_change.action == "add":
            db["VoiceAIMemory"].update_one(
                {"user_id": user_id},
                {"$addToSet": {"goals.focus_areas": focus_change.focus_area}},
            )
        elif focus_change.action == "remove":
            db["VoiceAIMemory"].update_one(
                {"user_id": user_id},
                {"$pull": {"goals.focus_areas": focus_change.focus_area}},
            )
    except Exception:
        logger.warning(
            "[MEMORY-UPDATE] Failed to %s focus area '%s'",
            focus_change.action,
            focus_change.focus_area,
        )


def _update_re_mention(db: Any, user_id: str, mention_text: str) -> None:
    """Update last_mentioned timestamp for a re-mentioned topic."""
    try:
        db["VoiceAIMemory"].update_one(
            {
                "user_id": user_id,
                "recent_mentions.mention": mention_text,
            },
            {
                "$set": {
                    "recent_mentions.$.last_mentioned": datetime.now(timezone.utc),
                },
            },
        )
    except Exception:
        logger.warning(
            "[MEMORY-UPDATE] Failed to update re-mention '%s'",
            mention_text,
        )


# ---------------------------------------------------------------------------
# Phase 2: Per-Module Memory
# ---------------------------------------------------------------------------


def _run_module_memory_update(
    module_name: str,
    conversation: Conversation,
    event_result: EventStorageResult,
    user_id: str,
    db: Any,
    llm: Any,
) -> dict[str, Any]:
    """Fetch module memory, call LLM, apply updates.

    Returns a summary dict with updated flag and any error.
    """
    try:
        # Build collection name: module_name → PascalCase + "Memory"
        collection_name = _module_to_collection(module_name)

        # Fetch current module memory
        current_memory = db[collection_name].find_one({"user_id": user_id})
        if current_memory is None:
            logger.info(
                "[MEMORY-UPDATE] No %s found for user %s, will create on update",
                collection_name,
                user_id,
            )
            current_memory = {}

        # Build events summary for this module
        events_summary = _build_module_events_summary(module_name, event_result)

        # Build prompt and call LLM
        messages, response_model = build_module_memory_update_prompt(
            module_name=module_name,
            current_module_memory=current_memory,
            events_summary=events_summary,
            conversation=conversation,
        )

        response = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(response, dict):
            response = ModuleMemoryUpdateLLMResponse(**response)

        # ENFORCE: template_status_updates must be empty
        if response.template_status_updates:
            logger.warning(
                "[MEMORY-UPDATE] LLM returned %d template_status_updates for %s — "
                "DISCARDING (template_status is never updated here)",
                len(response.template_status_updates),
                module_name,
            )
            response.template_status_updates = []

        # Check if there are any actual updates
        has_updates = (
            response.memory_notes_updates or response.structured_field_updates
        )

        if not has_updates:
            return {"updated": False}

        # Apply updates to MongoDB
        mongo_update: dict[str, Any] = {"$set": {"updated_at": datetime.now(timezone.utc)}}

        # Apply memory_notes updates — memory_notes is a flat string, not a dict.
        # Collect all note updates and build a single string.
        if response.memory_notes_updates:
            # Read current notes to merge with updates
            current_notes = ""
            if current_memory and hasattr(current_memory, "memory_notes"):
                current_notes = current_memory.memory_notes if isinstance(current_memory.memory_notes, str) else ""
            # Parse existing notes into key-value pairs
            existing: dict[str, str] = {}
            for line in current_notes.strip().split("\n"):
                if ": " in line:
                    k, v = line.split(": ", 1)
                    existing[k.strip()] = v.strip()
                elif line.strip():
                    existing[line.strip()] = ""
            # Apply updates
            for note_update in response.memory_notes_updates:
                if note_update.action in ("add", "update"):
                    existing[note_update.key] = str(note_update.value) if note_update.value else ""
                elif note_update.action == "remove":
                    existing.pop(note_update.key, None)
            # Serialize back to flat string
            merged = "\n".join(
                f"{k}: {v}" if v else k for k, v in existing.items()
            )
            mongo_update["$set"]["memory_notes"] = merged

        # Apply structured field updates — COERCE every LLM-provided string
        # against the module memory's schema before persisting. Previously
        # we $set the raw string into Mongo, which corrupted typed fields
        # (e.g. ``weight_kg = "bodyweight"`` on TrainingMemory). The
        # ``_coerce_memory_field_update`` helper, used by the core memory
        # path since 2026-Q1, now also gates module memory writes.
        memory_cls = _module_memory_class(module_name)
        rejected_module_updates = 0
        for field_update in response.structured_field_updates:
            coerced = _coerce_memory_field_update(
                field_update.field_path,
                field_update.new_value,
                model_cls=memory_cls,
            )
            if coerced is _REJECTED:
                logger.warning(
                    "[MEMORY-UPDATE] rejected module_update %s.%s='%s' — "
                    "field unknown or value not coercible against %s",
                    module_name,
                    field_update.field_path,
                    field_update.new_value,
                    memory_cls.__name__ if memory_cls else "<unknown>",
                )
                rejected_module_updates += 1
                continue
            mongo_update["$set"][field_update.field_path] = coerced

        if rejected_module_updates > 0:
            logger.warning(
                "[MEMORY-UPDATE] %s: %d structured field update(s) rejected by schema",
                module_name, rejected_module_updates,
            )

        # Pre-write validation tripwire: simulate the post-update document
        # in memory and confirm it round-trips through the module's Pydantic
        # schema. Catches bad writes BEFORE they touch Mongo, so corruption
        # can't reach the next read.
        if memory_cls is not None and mongo_update["$set"]:
            base_doc = dict(current_memory) if current_memory else {"user_id": user_id}
            simulated = dict(base_doc)
            for key, val in mongo_update["$set"].items():
                _set_nested(simulated, key, val)
            try:
                memory_cls.model_validate(simulated)
            except Exception as exc:
                # Don't persist a write we already know will fail the next
                # read. Log loudly so the bad field path is obvious.
                logger.error(
                    "[MEMORY-UPDATE] %s: post-write validation FAILED — "
                    "aborting write. user_id=%s, error=%s, paths=%s",
                    module_name,
                    user_id,
                    str(exc)[:300],
                    list(mongo_update["$set"].keys()),
                )
                return {"error": f"post_write_validation_failed: {exc}"}

        # Execute update (upsert in case document doesn't exist yet)
        if current_memory:
            db[collection_name].update_one(
                {"user_id": user_id},
                mongo_update,
            )
        else:
            # Create the document with updates applied
            new_doc: dict[str, Any] = {"user_id": user_id}
            for key, val in mongo_update.get("$set", {}).items():
                _set_nested(new_doc, key, val)
            db[collection_name].insert_one(new_doc)

        return {"updated": True}

    except Exception as exc:
        logger.error(
            "[MEMORY-UPDATE] Module memory update for %s failed: %s",
            module_name,
            exc,
            exc_info=True,
        )
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _module_to_collection(module_name: str) -> str:
    """Convert module name to PascalCase collection name.

    Examples:
        "nutrition" → "NutritionMemory"
        "mental_state" → "MentalStateMemory"
        "body_composition" → "BodyCompositionMemory"
    """
    parts = module_name.split("_")
    pascal = "".join(part.capitalize() for part in parts)
    return f"{pascal}Memory"


def _build_module_events_summary(
    module_name: str,
    event_result: EventStorageResult,
) -> str:
    """Build a concise summary of events stored for a specific module."""
    if module_name not in event_result.modules_with_events:
        return "(no events stored for this module)"

    return (
        f"{event_result.events_stored} event(s) stored across "
        f"{len(event_result.modules_with_events)} module(s). "
        f"Event IDs: {', '.join(event_result.event_ids)}"
    )


def _fuzzy_goal_match(desc_a: str, desc_b: str) -> bool:
    """Check if two goal descriptions refer to the same goal via keyword overlap."""
    # Extract significant words (skip short/common words)
    def _keywords(s: str) -> set[str]:
        return {w for w in s.split() if len(w) > 2 and w not in {"the", "for", "and", "with"}}

    ka, kb = _keywords(desc_a), _keywords(desc_b)
    if not ka or not kb:
        return False
    overlap = ka & kb
    # Match if at least 50% of the smaller set overlaps
    return len(overlap) >= max(1, len(min(ka, kb, key=len)) * 0.5)


def _set_nested(doc: dict[str, Any], path: str, value: Any) -> None:
    """Set a nested value in a dict using dot-notation path."""
    keys = path.split(".")
    current = doc
    for key in keys[:-1]:
        if key not in current:
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value


# ---------------------------------------------------------------------------
# Schema-aware coercion of LLM FieldUpdate → VoiceAIMemory field value.
# Used by _run_core_memory_update to reject / coerce LLM outputs before
# they hit MongoDB. See Bug #6 RCA for why this exists.
# ---------------------------------------------------------------------------


# Sentinel returned by _coerce_memory_field_update when the update
# should be dropped. We use an object identity check (`is _REJECTED`)
# rather than `None`, because `None` is a legitimate value for
# Optional fields (clearing an enum, etc.).
_REJECTED = object()


def _module_memory_class(module_name: str) -> Optional[type]:
    """Resolve a module name to its memory Pydantic class.

    Uses the existing module registry. Returns None if the module isn't
    registered or doesn't have a memory schema (in which case callers
    skip pre-write validation — better than blocking the write entirely).
    """
    try:
        from calorify.core.registry import registry
    except Exception:
        return None

    for module in registry.get_with_memory():
        try:
            if module.name.value == module_name:
                return module.memory_schema
        except Exception:
            continue
    return None


def _coerce_memory_field_update(
    field_path: str,
    new_value: str,
    model_cls: Optional[type] = None,
) -> Any:
    """Coerce an LLM-provided string value to the target field's type.

    Walks ``model_cls`` (defaulting to ``VoiceAIMemory`` for backwards
    compatibility with the core-memory call sites) to find the field at
    ``field_path`` and converts ``new_value`` to the declared type:

    * `str` / `Optional[str]` → pass through
    * `int` → int(new_value), reject on ValueError
    * `float` → float(new_value), reject on ValueError
    * `bool` → parse "true"/"false"/"yes"/"no"/"1"/"0", reject anything else
    * `list[str]` → JSON decode if it looks like a list, else wrap as [value]
    * Enum → must be a valid member value, else reject
    * Unknown / unresolvable field path → reject

    Returns the coerced value, or ``_REJECTED`` if the update is unsafe
    to persist. An empty-string update becomes ``None`` for Optional
    fields (clearing the value) and is rejected for required fields.
    """
    from enum import Enum
    from typing import get_args, get_origin, Union
    import json

    if model_cls is None:
        from calorify.app.voice_ai_memory.schema import VoiceAIMemory
        model_cls = VoiceAIMemory

    # Traverse the nested pydantic model hierarchy along the dot path.
    keys = field_path.split(".")
    if not keys:
        return _REJECTED

    current_model: Any = model_cls
    field_type: Any = None

    for i, key in enumerate(keys):
        if not hasattr(current_model, "model_fields"):
            return _REJECTED
        fields = current_model.model_fields  # pydantic v2
        if key not in fields:
            return _REJECTED
        field_info = fields[key]
        field_type = field_info.annotation

        # Not the last segment — descend into the nested BaseModel.
        if i < len(keys) - 1:
            inner = _unwrap_optional(field_type)
            if isinstance(inner, type) and hasattr(inner, "model_fields"):
                current_model = inner
                continue
            # Dict or other container — can't descend safely.
            return _REJECTED

    target = _unwrap_optional(field_type)

    # Empty string → None for Optional fields, reject otherwise.
    if new_value == "" and _is_optional(field_type):
        return None
    if new_value == "":
        return _REJECTED

    # --- Enum ---
    if isinstance(target, type) and issubclass(target, Enum):
        valid_values = {m.value for m in target}
        if new_value in valid_values:
            return new_value
        # Try case-insensitive + common normalisations
        normalised = new_value.strip().lower().replace(" ", "_").replace("-", "_")
        if normalised in valid_values:
            return normalised
        return _REJECTED

    # --- bool ---
    if target is bool:
        v = new_value.strip().lower()
        if v in {"true", "yes", "1", "y"}:
            return True
        if v in {"false", "no", "0", "n"}:
            return False
        return _REJECTED

    # --- int ---
    if target is int:
        try:
            return int(new_value.strip())
        except (ValueError, TypeError):
            return _REJECTED

    # --- float ---
    if target is float:
        try:
            return float(new_value.strip())
        except (ValueError, TypeError):
            return _REJECTED

    # --- list[...] ---
    origin = get_origin(target)
    if origin in (list, tuple):
        item_args = get_args(target)
        item_type: Any = item_args[0] if item_args else str

        # Common LLM mistake: stringifying a list
        stripped = new_value.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    if item_type is str:
                        return [str(x) for x in parsed]
                    return parsed
            except (ValueError, TypeError):
                pass
        # Fallback — wrap single value
        if item_type is str:
            return [new_value]
        return _REJECTED

    # --- str (default) ---
    if target is str:
        return new_value

    # Unknown type — reject rather than corrupt
    return _REJECTED


def _unwrap_optional(tp: Any) -> Any:
    """Strip `Optional[X]` / `Union[X, None]` to return X."""
    from typing import get_args, get_origin, Union

    origin = get_origin(tp)
    if origin is Union:
        non_none = [a for a in get_args(tp) if a is not type(None)]  # noqa: E721
        if len(non_none) == 1:
            return non_none[0]
    return tp


def _is_optional(tp: Any) -> bool:
    """True if tp is `Optional[X]` / `Union[X, None]`."""
    from typing import get_args, get_origin, Union

    if get_origin(tp) is Union:
        return type(None) in get_args(tp)
    return False
