"""
Flow 1: Event Storage — extracts structured events from a conversation
transcript and stores them in the appropriate module collections.

Two steps:
1. Module Identification — LLM identifies which modules have loggable data
2. Per-Module Extraction — LLM extracts structured events for each module

Input: Conversation document (with transcript)
Output: EventStorageResult (stored event IDs, modules, counts)
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from calorify.app.conversation.schema import (
    Conversation,
    ConversationMode,
    EventStorageResult,
    PostProcessingStatus,
)
from calorify.core.database import get_db
from calorify.core.enums import EventSource, ModuleName
from calorify.core.llm import get_llm_provider
from calorify.core.registry import registry
from calorify.workers.prompts.post_conversation.event_extraction import (
    build_event_extraction_prompt,
)
from calorify.workers.prompts.post_conversation.module_identification import (
    ModuleIdentificationLLMResponse,
    build_module_identification_prompt,
)

logger = logging.getLogger(__name__)


def run_event_storage(
    conversation: Conversation,
    workout_state_text: Optional[str] = None,
) -> EventStorageResult:
    """Execute Flow 1: Event Storage.

    Args:
        conversation: The completed Conversation document.
        workout_state_text: For workout sessions, the final workout state text
            from the WorkoutEngine. Used for training event extraction.

    Returns:
        EventStorageResult with stored event details.
    """
    started_at = time.time()
    result = EventStorageResult(status=PostProcessingStatus.PENDING)
    errors: list[str] = []

    try:
        # Check for empty transcript
        if not conversation.transcript.speech_chunks:
            logger.info("[EVENT-STORAGE] Empty transcript, skipping")
            result.status = PostProcessingStatus.SKIPPED
            return result

        # Skip standard event extraction for onboarding conversations.
        # Onboarding extraction (onboarding_processing.py) handles event
        # creation separately with logged_via=ONBOARDING. Running the
        # standard pipeline too would create duplicate events.
        from calorify.app.conversation.schema import ConversationMode

        if conversation.mode == ConversationMode.ONBOARDING:
            logger.info("[EVENT-STORAGE] Onboarding conversation — skipping standard extraction (handled by onboarding_processing)")
            result.status = PostProcessingStatus.COMPLETED
            return result

        # ----- Step 1: Module Identification -----
        logger.info("[EVENT-STORAGE] Step 1: Identifying modules with events")
        t0 = time.time()

        llm = get_llm_provider("openai")
        messages, response_model = build_module_identification_prompt(conversation)

        identification = llm.complete_structured(
            messages=messages,
            response_model=response_model,
        )

        if isinstance(identification, dict):
            identification = ModuleIdentificationLLMResponse(**identification)

        logger.info(
            "[EVENT-STORAGE] Step 1 complete: %.0fms, %d modules identified, no_events=%s",
            (time.time() - t0) * 1000,
            len(identification.modules_with_events),
            identification.no_events_found,
        )

        if identification.no_events_found or not identification.modules_with_events:
            logger.info("[EVENT-STORAGE] No events found in transcript")
            result.status = PostProcessingStatus.SKIPPED
            return result

        # Validate module names
        valid_modules = []
        for match in identification.modules_with_events:
            try:
                ModuleName(match.module_name)
                valid_modules.append(match)
            except ValueError:
                logger.warning(
                    "[EVENT-STORAGE] Invalid module name '%s', skipping",
                    match.module_name,
                )
                errors.append(f"Invalid module: {match.module_name}")

        if not valid_modules:
            logger.info("[EVENT-STORAGE] No valid modules after validation")
            result.status = PostProcessingStatus.SKIPPED
            result.errors = errors
            return result

        # Deduplicate by module name — the identification LLM sometimes
        # returns the same module multiple times, which causes duplicate
        # extraction threads and duplicate stored events.
        seen_modules: set[str] = set()
        deduped_modules = []
        for match in valid_modules:
            if match.module_name not in seen_modules:
                seen_modules.add(match.module_name)
                deduped_modules.append(match)
        if len(deduped_modules) < len(valid_modules):
            logger.info(
                "[EVENT-STORAGE] Deduped modules: %d → %d (%s)",
                len(valid_modules), len(deduped_modules),
                [m.module_name for m in deduped_modules],
            )
        valid_modules = deduped_modules

        # ----- Step 2: Per-Module Extraction (parallel) -----
        logger.info(
            "[EVENT-STORAGE] Step 2: Extracting events for %d modules (parallel): %s",
            len(valid_modules),
            [m.module_name for m in valid_modules],
        )

        db = get_db()
        conversation_date = conversation.started_at or datetime.now(timezone.utc)
        user_timezone = conversation.user_timezone or "UTC"
        all_event_ids: list[str] = []
        modules_with_events: list[str] = []
        total_extracted = 0
        total_stored = 0

        # Fetch the user's most recent body weight once. Used by the
        # training extraction prompt to populate weight_kg for bodyweight
        # exercises (push-ups, pull-ups, etc.) so volume math is correct.
        # See docs/VOICE_ASSIST_FIXES.md training extraction notes.
        user_body_weight_kg = _get_latest_body_weight_kg(db, conversation.user_id)

        # Extract all modules in parallel using ThreadPoolExecutor
        from concurrent.futures import ThreadPoolExecutor, as_completed

        MAX_PARALLEL = 5  # limit concurrent LLM calls to avoid rate limits

        def _extract_module(match):
            """Extract events for a single module (runs in thread)."""
            module_name = match.module_name
            t1 = time.time()
            try:
                messages, response_model = build_event_extraction_prompt(
                    module_name=module_name,
                    relevant_snippet=match.relevant_snippet,
                    conversation=conversation,
                    conversation_date=conversation_date,
                    user_timezone=user_timezone,
                    workout_state_text=workout_state_text,
                    user_body_weight_kg=user_body_weight_kg,
                )

                # Each thread gets its own LLM provider instance
                thread_llm = get_llm_provider("openai")
                extraction_result = thread_llm.complete_structured(
                    messages=messages,
                    response_model=response_model,
                )

                if isinstance(extraction_result, dict):
                    events_data = extraction_result.get("events", [])
                    extraction_notes = extraction_result.get("extraction_notes")
                else:
                    events_data = extraction_result.events
                    extraction_notes = extraction_result.extraction_notes

                elapsed = (time.time() - t1) * 1000
                logger.info(
                    "[EVENT-STORAGE] %s: extracted %d events in %.0fms%s",
                    module_name,
                    len(events_data),
                    elapsed,
                    f" (notes: {extraction_notes})" if extraction_notes else "",
                )
                return module_name, events_data, None

            except Exception as exc:
                elapsed = (time.time() - t1) * 1000
                logger.error(
                    "[EVENT-STORAGE] Failed to extract %s events in %.0fms: %s",
                    module_name, elapsed, exc,
                )
                return module_name, [], str(exc)

        # Run extractions in parallel
        extraction_results = {}
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL) as executor:
            futures = {
                executor.submit(_extract_module, match): match.module_name
                for match in valid_modules
            }
            for future in as_completed(futures):
                module_name, events_data, error = future.result()
                extraction_results[module_name] = (events_data, error)
                if error:
                    errors.append(f"{module_name}: extraction failed — {error}")

        # Store extracted events (sequential — DB writes are fast)
        for match in valid_modules:
            module_name = match.module_name
            events_data, error = extraction_results.get(module_name, ([], None))

            if error or not events_data:
                continue

            total_extracted += len(events_data)

            module = registry.get(module_name)
            stored_any = False

            for event_data in events_data:
                try:
                    # Ensure it's a dict
                    if hasattr(event_data, "model_dump"):
                        event_data = event_data.model_dump()
                    elif not isinstance(event_data, dict):
                        event_data = dict(event_data)

                    # Add system fields
                    event_data["user_id"] = conversation.user_id
                    event_data["conversation_id"] = conversation.id
                    event_data["module"] = module_name

                    # --- Training aggregate roll-up ---
                    # LLM extractors reliably produce per-set data but often
                    # leave total_volume_kg / total_sets / total_reps null.
                    # Compute them deterministically so downstream analytics
                    # (weekly volume, PR board, session stats) always have
                    # roll-ups regardless of LLM output quality.
                    if module_name == "training":
                        _fill_training_aggregates(event_data)

                    # --- Recovery dual-type routing ---
                    # The recovery module uses a combined LLM schema that
                    # returns both check-ins and actions in one extraction
                    # call. The ``event_type`` discriminator tells us which
                    # repo / entity class to use.
                    if module_name == "recovery":
                        event_id = _store_recovery_event(
                            module, db, event_data, conversation.user_id,
                        )
                    else:
                        repo = module.create_repository(db)
                        service = module.create_service(repo)
                        event_id = service.create(
                            event_data=event_data,
                            user_id=conversation.user_id,
                            source=EventSource.VOICE_CONVERSATION,
                        )

                    all_event_ids.append(event_id)
                    total_stored += 1
                    stored_any = True

                except Exception as store_err:
                    logger.error(
                        "[EVENT-STORAGE] Failed to store %s event: %s",
                        module_name,
                        store_err,
                    )
                    errors.append(f"{module_name}: store failed — {store_err}")

            if stored_any:
                modules_with_events.append(module_name)

        # Build result
        result.status = PostProcessingStatus.COMPLETED
        result.completed_at = datetime.now(timezone.utc)
        result.events_extracted = total_extracted
        result.events_stored = total_stored
        result.event_ids = all_event_ids
        result.modules_with_events = modules_with_events
        result.errors = errors

        elapsed = (time.time() - started_at) * 1000
        logger.info(
            "[EVENT-STORAGE] Complete: %d events extracted, %d stored, "
            "%d modules, %.0fms total",
            total_extracted,
            total_stored,
            len(modules_with_events),
            elapsed,
        )

    except Exception as exc:
        logger.exception("[EVENT-STORAGE] Flow failed")
        result.status = PostProcessingStatus.FAILED
        result.completed_at = datetime.now(timezone.utc)
        result.errors = errors + [f"Flow failed: {exc}"]

    return result


# ---------------------------------------------------------------------------
# User body-weight lookup (for bodyweight-exercise extraction)
# ---------------------------------------------------------------------------


def _get_latest_body_weight_kg(db: Any, user_id: str) -> Optional[float]:
    """Return the user's most recently logged body weight in kg, or None.

    Reads the latest ``BodyCompositionEvent`` for the user. Used by the
    training extraction prompt so bodyweight exercises (push-ups,
    pull-ups, etc.) get a numeric weight_kg populated, making volume
    math meaningful. Returns ``None`` if the user has never logged a
    body composition event — extraction prompt will instruct the LLM
    to leave weight_kg null in that case (no fabrication).
    """
    if db is None:
        return None
    try:
        doc = db["BodyCompositionEvent"].find_one(
            {"user_id": user_id, "weight_kg": {"$ne": None}},
            {"weight_kg": 1, "event_date": 1},
            sort=[("event_date", -1)],
        )
        if doc:
            w = doc.get("weight_kg")
            if isinstance(w, (int, float)) and w > 0:
                return float(w)
    except Exception:
        logger.debug(
            "[EVENT-STORAGE] Could not fetch latest body weight for %s",
            user_id, exc_info=True,
        )
    return None


# ---------------------------------------------------------------------------
# Training aggregate roll-up
# ---------------------------------------------------------------------------


def _fill_training_aggregates(event_data: dict) -> None:
    """Populate ``strength_data.total_volume_kg / total_sets / total_reps``
    from the per-set data. Overwrites any null/missing aggregates; never
    overwrites non-null LLM-provided aggregates (trusts them).

    Mutates ``event_data`` in place. Safe to call with cardio-only or
    empty events — it just no-ops.
    """
    strength = event_data.get("strength_data")
    if not isinstance(strength, dict):
        return

    exercises = strength.get("exercises") or []
    if not exercises:
        return

    total_sets = 0
    total_reps = 0
    total_volume_kg = 0.0

    for ex in exercises:
        if not isinstance(ex, dict):
            continue
        sets = ex.get("sets") or []
        total_sets += len(sets)
        for s in sets:
            if not isinstance(s, dict):
                continue
            reps = s.get("reps")
            weight_kg = s.get("weight_kg")
            if isinstance(reps, (int, float)):
                total_reps += int(reps)
                if isinstance(weight_kg, (int, float)) and weight_kg > 0:
                    total_volume_kg += float(reps) * float(weight_kg)

    # Only fill gaps — respect LLM-provided values when present
    if strength.get("total_sets") is None:
        strength["total_sets"] = total_sets
    if strength.get("total_reps") is None:
        strength["total_reps"] = total_reps
    if strength.get("total_volume_kg") is None and total_volume_kg > 0:
        strength["total_volume_kg"] = round(total_volume_kg, 2)


# ---------------------------------------------------------------------------
# Recovery dual-type routing
# ---------------------------------------------------------------------------


def _store_recovery_event(
    module: Any,
    db: Any,
    event_data: dict[str, Any],
    user_id: str,
) -> str:
    """Route a combined recovery extraction result to the correct repo.

    The combined ``RecoveryCombinedEventLLMResponse`` has an ``event_type``
    field (``"checkin"`` or ``"action"``). This helper:
    1. Reads ``event_type`` and strips it from the dict (it's not a field
       on the actual event schemas).
    2. Creates the appropriate repo + service.
    3. Calls ``service.create()`` with the cleaned dict.

    If ``event_type`` is missing or unrecognised, falls back to check-in.
    """
    event_type = event_data.pop("event_type", "checkin")

    if event_type == "action":
        repo = module.create_action_repository(db)
    else:
        repo = module.create_repository(db)

    service = module.create_service(repo)
    event_id = service.create(
        event_data=event_data,
        user_id=user_id,
        source=EventSource.VOICE_CONVERSATION,
    )

    logger.info(
        "[EVENT-STORAGE] recovery/%s: stored event_id=%s",
        event_type,
        event_id,
    )
    return event_id
