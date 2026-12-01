"""
Post-Conversation Worker — SQS-triggered Lambda that runs all 4
post-conversation processing flows sequentially with checkpointing.

Flow 1: Event Storage (transcript → structured events)
Flow 2: Pattern Activation (events → trigger pattern instances)
Flow 3: Pattern Update (update tracking instances with new data)
Flow 4: Memory Update (update user profile, preferences, goals, mentions)

Each flow updates the Conversation document with its results. If the
Lambda crashes mid-way, SQS redelivers the message and the worker
resumes from the next incomplete flow (checkpointing).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import calorify.app._module_imports  # noqa: F401 — populates core.registry for event_storage
from calorify.app.conversation.repository import ConversationRepository
from calorify.app.conversation.schema import (
    Conversation,
    ConversationMode,
    EventStorageResult,
    PostProcessingStatus,
)
from calorify.core.database import get_db
from calorify.pipeline.event_storage import run_event_storage

# Configure root logger at INFO so logger.info() calls from this worker
# and everything it imports (nutrition processor, recovery engine, etc.)
# actually appear in CloudWatch. Without this, Lambda's Python runtime
# defaults to WARNING and our progress logs are silently dropped.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    force=True,
)
logger = logging.getLogger(__name__)


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """SQS-triggered Lambda entry point.

    Processes one conversation per SQS message. Runs all 4 post-conversation
    flows sequentially with checkpointing.

    Message format:
        {"conversation_id": "...", "user_id": "..."}
    """
    results = []

    for record in event.get("Records", []):
        body = json.loads(record["body"])
        job_type = body.get("job_type")

        # Route nutrition analysis jobs to the nutrition processor
        if job_type == "nutrition_analysis":
            try:
                from calorify.app.nutrition.processor import process_nutrition_event
                db = get_db()
                process_nutrition_event(body["event_id"], body["user_id"], db)
                results.append({"success": True, "job_type": "nutrition_analysis", "event_id": body["event_id"]})
            except Exception:
                logger.exception("[POST-CONV] Nutrition analysis failed for event %s", body.get("event_id"))
                results.append({"success": False, "job_type": "nutrition_analysis", "error": "Unhandled exception"})
            continue

        # Route check-in context recompute jobs (triggered on login etc.)
        # — precomputes the expensive pre-conversation LLM calls so voice
        # session start is fast.
        if job_type == "recompute_check_in_context":
            user_id = body.get("user_id")
            reason = body.get("reason", "unknown")
            logger.info(
                "[CHECK-IN-CTX-JOB] START user=%s reason=%s", user_id, reason,
            )
            try:
                from calorify.app.check_in_context.repository import (
                    CheckInContextRepository,
                )
                from calorify.voice.pre_conversation_context import (
                    build_pre_conversation_context,
                )

                db = get_db()
                repo = CheckInContextRepository(db)
                repo.set_in_progress(user_id)
                ctx = build_pre_conversation_context(
                    user_id=user_id, mode="standard", db=db,
                )
                repo.set_ready(user_id, ctx.model_dump(mode="json"))
                logger.info(
                    "[CHECK-IN-CTX-JOB] ✓ DONE user=%s questions=%d",
                    user_id, len(ctx.questions),
                )
                results.append({
                    "success": True,
                    "job_type": "recompute_check_in_context",
                    "user_id": user_id,
                })
            except Exception as exc:
                logger.exception(
                    "[CHECK-IN-CTX-JOB] ✗ FAILED user=%s", user_id,
                )
                try:
                    from calorify.app.check_in_context.repository import (
                        CheckInContextRepository,
                    )
                    CheckInContextRepository(get_db()).set_failed(
                        user_id, str(exc)[:500],
                    )
                except Exception:
                    logger.exception(
                        "[CHECK-IN-CTX-JOB] Could not record failure for %s",
                        user_id,
                    )
                results.append({
                    "success": False,
                    "job_type": "recompute_check_in_context",
                    "user_id": user_id,
                    "error": "Unhandled exception",
                })
            continue

        # Route recovery assessment jobs (triggered by POST /v2/sleep/log)
        # to the morning assessment pipeline. Runs the LLM assessment
        # without blocking the original HTTP response.
        if job_type == "recovery_assessment":
            user_id = body.get("user_id")
            sleep_event_id = body.get("sleep_event_id")
            logger.info(
                "[RECOVERY-JOB] START user=%s sleep_event_id=%s",
                user_id,
                sleep_event_id,
            )
            try:
                from calorify.app.recovery_engine.service import run_morning_assessment

                db = get_db()
                assessment = run_morning_assessment(user_id, db)
                if assessment:
                    logger.info(
                        "[RECOVERY-JOB] ✓ DONE user=%s bank_state=%s readiness=%s",
                        user_id,
                        assessment.bank.state,
                        assessment.readiness.recommendation,
                    )
                    results.append({
                        "success": True,
                        "job_type": "recovery_assessment",
                        "user_id": user_id,
                        "bank_state": assessment.bank.state,
                    })
                else:
                    logger.info(
                        "[RECOVERY-JOB] SKIPPED user=%s (prerequisites not met)",
                        user_id,
                    )
                    results.append({
                        "success": True,
                        "job_type": "recovery_assessment",
                        "user_id": user_id,
                        "skipped": True,
                    })
            except Exception:
                logger.exception(
                    "[RECOVERY-JOB] ✗ FAILED user=%s sleep_event_id=%s",
                    user_id,
                    sleep_event_id,
                )
                results.append({
                    "success": False,
                    "job_type": "recovery_assessment",
                    "error": "Unhandled exception",
                })
            continue

        conversation_id = body["conversation_id"]
        user_id = body["user_id"]

        logger.info(
            "[POST-CONV] Processing conversation %s for user %s",
            conversation_id,
            user_id,
        )

        try:
            result = _process_conversation(conversation_id, user_id)
            results.append(result)
        except Exception:
            logger.exception(
                "[POST-CONV] Failed to process conversation %s",
                conversation_id,
            )
            try:
                _db = get_db()
                from bson import ObjectId as _Oid
                _db["Conversation"].update_one(
                    {"_id": _Oid(conversation_id) if _Oid.is_valid(conversation_id) else conversation_id},
                    {"$set": {"processing_status": "failed", "updated_at": datetime.now(timezone.utc)}},
                )
            except Exception:
                pass
            results.append({
                "success": False,
                "conversation_id": conversation_id,
                "error": "Unhandled exception",
            })

    return {"results": results}


def _process_conversation(conversation_id: str, user_id: str) -> dict[str, Any]:
    """Process a single conversation through all 4 flows."""
    started_at = time.time()
    db = get_db()
    conv_repo = ConversationRepository(db)

    # Fetch conversation document
    conversation = conv_repo.get_by_id(conversation_id)
    if conversation is None:
        logger.error("[POST-CONV] Conversation %s not found", conversation_id)
        return {
            "success": False,
            "conversation_id": conversation_id,
            "error": "Conversation not found",
        }

    post_conv = conversation.post_conversation

    # Mark processing as in-progress
    from bson import ObjectId as _BsonOid
    _conv_oid = _BsonOid(conversation_id) if _BsonOid.is_valid(conversation_id) else conversation_id
    db["Conversation"].update_one(
        {"_id": _conv_oid},
        {"$set": {"processing_status": "processing", "updated_at": datetime.now(timezone.utc)}},
    )

    # Get workout state text if available (for workout mode)
    workout_state_text = None
    if conversation.mode == ConversationMode.WORKOUT:
        # The workout_state_text is stored separately by the WorkoutEngine
        # Check if it's available on the conversation document
        workout_state_text = _get_workout_state_text(conversation, db)

    # ------------------------------------------------------------------
    # Flow 1: Event Storage
    # ------------------------------------------------------------------
    event_result = None
    if post_conv.event_storage.status != PostProcessingStatus.COMPLETED:
        logger.info("[POST-CONV] Running Flow 1: Event Storage")
        event_result = run_event_storage(conversation, workout_state_text)
        _update_flow_result(
            db, conversation_id, "event_storage", event_result,
        )
    else:
        logger.info("[POST-CONV] Flow 1 already completed, skipping")
        event_result = post_conv.event_storage

    has_events = (
        event_result
        and event_result.status == PostProcessingStatus.COMPLETED
        and event_result.events_stored > 0
    )

    # ------------------------------------------------------------------
    # Nutrition Enrichment (after event storage, before pattern activation)
    # ------------------------------------------------------------------
    if has_events and event_result and "nutrition" in (event_result.modules_with_events or []):
        logger.info("[POST-CONV] Nutrition events detected — running food analysis enrichment")
        try:
            _enrich_nutrition_events(conversation, event_result, db)
        except Exception:
            logger.exception("[POST-CONV] Nutrition enrichment failed (non-fatal)")

    # ------------------------------------------------------------------
    # Menstrual Cycle State (instant update on period_start)
    # ------------------------------------------------------------------
    if has_events and event_result and "menstrual_cycle" in (event_result.modules_with_events or []):
        logger.info("[POST-CONV] Menstrual cycle events detected — checking for period_start")
        try:
            _handle_menstrual_cycle_events(conversation, event_result, db)
        except Exception:
            logger.exception("[POST-CONV] Menstrual cycle state update failed (non-fatal)")

    # ------------------------------------------------------------------
    # Supplement Protein Tracking (count protein supplements toward daily total)
    # ------------------------------------------------------------------
    if has_events and event_result and "supplements" in (event_result.modules_with_events or []):
        logger.info("[POST-CONV] Supplement events detected — checking for protein content")
        try:
            _track_supplement_protein(conversation, event_result, db)
        except Exception:
            logger.exception("[POST-CONV] Supplement protein tracking failed (non-fatal)")

    # ------------------------------------------------------------------
    # Training Memory updates (PR cache + streak + routine linkage)
    # ------------------------------------------------------------------
    # When a TrainingEvent was extracted from the voice conversation,
    # update the cached PR records + streak + bump the Routine's
    # times_completed counter if this session followed a saved routine.
    # Non-fatal — the event itself is already stored.
    if has_events and event_result and "training" in (event_result.modules_with_events or []):
        logger.info("[POST-CONV] Training events detected — updating TrainingMemory")
        try:
            _update_training_memory_from_events(conversation, event_result, db)
        except Exception:
            logger.exception("[POST-CONV] TrainingMemory update failed (non-fatal)")

    # ------------------------------------------------------------------
    # Flow 2: Pattern Activation
    # ------------------------------------------------------------------
    # Gated by ``settings.PATTERNS_ENABLED`` — when False (default), the
    # LLM call is skipped entirely and a SKIPPED result is written so the
    # conversation doc still marks the phase as done.
    from calorify.core.config import settings as _settings

    # Initialise the post-flow result handles so the recompute trigger at
    # the bottom of the function can safely inspect them even when a flow
    # was already COMPLETED on a previous run (the conditional blocks
    # below would otherwise leave these unbound).
    activation_result = None
    update_result = None
    memory_result = None
    if post_conv.pattern_activation.status != PostProcessingStatus.COMPLETED:
        if not _settings.PATTERNS_ENABLED:
            logger.info(
                "[POST-CONV] Flow 2: Pattern Activation — DISABLED via PATTERNS_ENABLED"
            )
            activation_result = _skip_result("patterns disabled")
        elif has_events:
            logger.info("[POST-CONV] Running Flow 2: Pattern Activation")
            activation_result = _run_pattern_activation(
                conversation, event_result, db,
            )
        else:
            logger.info("[POST-CONV] Skipping Flow 2: no events extracted")
            activation_result = _skip_result("No events extracted")
        _update_flow_result(
            db, conversation_id, "pattern_activation", activation_result,
        )

        # Notify user if patterns were triggered
        if (
            _settings.PATTERNS_ENABLED
            and activation_result
            and hasattr(activation_result, "patterns_triggered")
            and activation_result.patterns_triggered > 0
        ):
            _send_pattern_notifications(
                db, user_id, activation_result.triggered_pattern_ids,
            )
    else:
        logger.info("[POST-CONV] Flow 2 already completed, skipping")

    # ------------------------------------------------------------------
    # Flow 3: Pattern Update
    # ------------------------------------------------------------------
    if post_conv.pattern_update.status != PostProcessingStatus.COMPLETED:
        if not _settings.PATTERNS_ENABLED:
            logger.info(
                "[POST-CONV] Flow 3: Pattern Update — DISABLED via PATTERNS_ENABLED"
            )
            update_result = _skip_result("patterns disabled")
        elif has_events:
            logger.info("[POST-CONV] Running Flow 3: Pattern Update")
            update_result = _run_pattern_update(
                conversation, event_result, db,
            )
        else:
            logger.info("[POST-CONV] Skipping Flow 3: no events extracted")
            update_result = _skip_result("No events extracted")
        _update_flow_result(
            db, conversation_id, "pattern_update", update_result,
        )
    else:
        logger.info("[POST-CONV] Flow 3 already completed, skipping")

    # ------------------------------------------------------------------
    # Flow 4: Memory Update (ALWAYS runs)
    # ------------------------------------------------------------------
    if post_conv.memory_update.status != PostProcessingStatus.COMPLETED:
        logger.info("[POST-CONV] Running Flow 4: Memory Update")
        memory_result = _run_memory_update(
            conversation, event_result, db,
        )
        _update_flow_result(
            db, conversation_id, "memory_update", memory_result,
        )
    else:
        logger.info("[POST-CONV] Flow 4 already completed, skipping")

    # ------------------------------------------------------------------
    # Onboarding Processing (runs on every conversation if topics pending)
    # ------------------------------------------------------------------
    try:
        from calorify.pipeline.onboarding_processing import run_onboarding_processing

        logger.info(
            "[POST-CONV] Running onboarding processing: conv_id=%s, user_id=%s, mode=%s",
            conversation_id, conversation.user_id, conversation.mode,
        )
        onboarding_result = run_onboarding_processing(conversation, db)
        logger.info(
            "[POST-CONV] Onboarding result: status=%s, topics_extracted=%d, "
            "newly_completed=%s, general=%s, recovery=%s, all=%s, "
            "onboarding_mode_marked=%s, duration=%dms",
            onboarding_result.status,
            onboarding_result.topics_extracted,
            onboarding_result.topics_newly_completed,
            onboarding_result.general_complete,
            onboarding_result.recovery_complete,
            onboarding_result.all_complete,
            getattr(onboarding_result, 'onboarding_mode_marked', 'N/A'),
            onboarding_result.duration_ms,
        )
        if onboarding_result.recovery_complete_changed:
            logger.info("[POST-CONV] Recovery onboarding complete — baseline created")
    except Exception:
        logger.exception("[POST-CONV] Onboarding processing failed (non-fatal)")

    # ------------------------------------------------------------------
    # Workout Summary (if workout session)
    # ------------------------------------------------------------------
    if conversation.mode == ConversationMode.WORKOUT and has_events:
        logger.info("[POST-CONV] Generating workout summary")
        _generate_workout_summary(conversation, event_result, db)

    # ------------------------------------------------------------------
    # Performance Summary (if training events were extracted)
    # ------------------------------------------------------------------
    if has_events and event_result and "training" in (event_result.modules_with_events or []):
        logger.info("[POST-CONV] Generating performance summary")
        try:
            from calorify.pipeline.performance_summary import generate_performance_summary

            perf_summary = generate_performance_summary(conversation, event_result, db)
            if perf_summary:
                logger.info("[POST-CONV] Performance summary generated")
            else:
                logger.info("[POST-CONV] Performance summary skipped (no training data)")
        except Exception:
            logger.exception("[POST-CONV] Performance summary failed (non-fatal)")

    # ------------------------------------------------------------------
    # Recovery Assessment Trigger (if sleep was logged today)
    # ------------------------------------------------------------------
    if has_events and event_result and "sleep" in (event_result.modules_with_events or []):
        logger.info("[POST-CONV] Sleep event detected — triggering recovery assessment")
        try:
            from calorify.app.recovery_engine.service import run_morning_assessment

            assessment = run_morning_assessment(conversation.user_id, db)
            if assessment:
                logger.info(
                    "[POST-CONV] Recovery assessment produced: bank=%s, confidence=%s",
                    assessment.bank.state,
                    assessment.confidence,
                )
            else:
                logger.info("[POST-CONV] Recovery assessment skipped (prerequisites not met)")
        except Exception:
            logger.exception("[POST-CONV] Recovery assessment failed (non-fatal)")

    # ------------------------------------------------------------------
    # Generate UI Summary (final step — formats extracted events for overlay)
    # ------------------------------------------------------------------
    try:
        from calorify.pipeline.ui_summary import generate_ui_summary

        # Re-fetch conversation to get latest state (may have been updated by flows)
        conversation = conv_repo.get_by_id(conversation_id)
        ui_summary = generate_ui_summary(conversation, event_result, db)
        ui_summary_dict = ui_summary.model_dump()
        # Serialize datetime for MongoDB
        if "generated_at" in ui_summary_dict and hasattr(ui_summary_dict["generated_at"], "isoformat"):
            pass  # datetime is fine for MongoDB

        db["Conversation"].update_one(
            {"_id": _conv_oid},
            {"$set": {
                "ui_summary": ui_summary_dict,
                "processing_status": "completed",
                "processing_completed_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            }},
        )
        logger.info(
            "[POST-CONV] UI summary generated: %d items, modules=%s",
            len(ui_summary.items),
            ui_summary.modules_involved,
        )

        # Send push notification to user
        _send_completion_notification(
            db, user_id, conversation_id,
            mode=ui_summary.mode,
            events_logged=ui_summary.events_logged,
            modules=ui_summary.modules_involved,
        )
    except Exception:
        logger.exception("[POST-CONV] UI summary generation failed")
        db["Conversation"].update_one(
            {"_id": _conv_oid},
            {"$set": {
                "processing_status": "failed",
                "updated_at": datetime.now(timezone.utc),
            }},
        )

    elapsed = (time.time() - started_at) * 1000

    # Build event storage summary for caller
    es_summary = {}
    if event_result and hasattr(event_result, "events_stored"):
        es_summary = {
            "events_stored": event_result.events_stored,
            "modules_with_events": event_result.modules_with_events or [],
        }

    logger.info(
        "[POST-CONV] Conversation %s processed in %.0fms — "
        "events=%d, modules=%s",
        conversation_id,
        elapsed,
        es_summary.get("events_stored", 0),
        es_summary.get("modules_with_events", []),
    )

    # Trigger async recompute of check-in context so the next voice
    # session sees fresh questions reflecting the events / memory /
    # patterns just written. BaseService already invalidated the cache
    # per-event; this enqueues the background recompute so the cache is
    # hot by the next session.
    #
    # The trigger fires whenever ANY post-conversation flow produced a
    # state change — not just events. A conversation that only updated
    # the user's preferences or goals (no events) still changes what the
    # next call's question engine should see.
    events_changed = es_summary.get("events_stored", 0) > 0
    memory_changed = bool(
        memory_result and (
            (isinstance(memory_result, dict) and memory_result.get("updated"))
            or getattr(memory_result, "updated", False)
        )
    )
    patterns_changed = any(
        bool(
            r and (
                (isinstance(r, dict) and r.get("updated"))
                or getattr(r, "updated", False)
            )
        )
        for r in (activation_result, update_result)
    )
    if events_changed or memory_changed or patterns_changed:
        try:
            from calorify.app.check_in_context import CheckInContextOrchestrator
            reason_bits = []
            if events_changed:
                reason_bits.append("events")
            if memory_changed:
                reason_bits.append("memory")
            if patterns_changed:
                reason_bits.append("patterns")
            CheckInContextOrchestrator().request_recompute(
                user_id, reason=f"post_conversation_{'_'.join(reason_bits)}",
            )
        except Exception:
            logger.debug(
                "[POST-CONV] Check-in context recompute trigger failed for %s",
                user_id, exc_info=True,
            )

    return {
        "success": True,
        "conversation_id": conversation_id,
        "duration_ms": round(elapsed),
        "event_storage": es_summary,
    }


# ---------------------------------------------------------------------------
# Flow stubs (to be implemented)
# ---------------------------------------------------------------------------


def _run_pattern_activation(
    conversation: Conversation,
    event_result: EventStorageResult,
    db: Any,
) -> Any:
    """Flow 2: Pattern Activation."""
    from calorify.pipeline.pattern_activation import run_pattern_activation

    return run_pattern_activation(conversation, event_result, db)


def _run_pattern_update(
    conversation: Conversation,
    event_result: EventStorageResult,
    db: Any,
) -> Any:
    """Flow 3: Pattern Update."""
    from calorify.pipeline.pattern_update import run_pattern_update

    return run_pattern_update(conversation, event_result, db)


def _run_memory_update(
    conversation: Conversation,
    event_result: Any,
    db: Any,
) -> Any:
    """Flow 4: Memory Update."""
    from calorify.pipeline.memory_update import run_memory_update

    return run_memory_update(conversation, event_result, db)


def _generate_workout_summary(
    conversation: Conversation,
    event_result: EventStorageResult,
    db: Any,
) -> None:
    """Generate workout summary from extracted training events."""
    from calorify.pipeline.workout_summary import generate_workout_summary as gen_summary

    gen_summary(conversation, event_result, db)


def _enrich_nutrition_events(
    conversation: Conversation,
    event_result: EventStorageResult,
    db: Any,
) -> None:
    """Run food analysis on voice-extracted nutrition events.

    Voice extraction captures what the user said about food, but doesn't
    do detailed nutritional analysis. This step runs the same food analysis
    pipeline used for image/text events to get full macro breakdown.
    """
    from calorify.app.nutrition.food_analysis.service import FoodAnalysisService
    from calorify.app.nutrition.food_analysis.helpers import convert_llm_meal_to_event_data
    from calorify.app.protein.service import update_daily_protein
    from bson import ObjectId

    service = FoodAnalysisService()

    for event_id in event_result.event_ids:
        oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
        event_doc = db["CalorieEvent"].find_one({"_id": oid})
        if not event_doc or event_doc.get("module") != "nutrition":
            continue

        # Build description from extracted data
        description = event_doc.get("meal_description") or event_doc.get("user_instructions")
        if not description:
            foods = event_doc.get("foods", [])
            description = ", ".join(
                f.get("food_name", "") for f in foods if f.get("food_name")
            )
        if not description:
            continue

        try:
            result = service.analyze_text(description)
            foods, totals = convert_llm_meal_to_event_data(result)

            db["CalorieEvent"].update_one(
                {"_id": oid},
                {"$set": {
                    "foods": [f.model_dump() for f in foods],
                    "total_calories": totals["total_calories"],
                    "total_protein_g": totals["total_protein"],
                    "total_carbs_g": totals["total_carbohydrates"],
                    "total_fat_g": totals["total_fats"],
                    "is_food": result.is_food,
                    "meal_name": result.meal_name,
                    "raw_analysis": result.model_dump(),
                    "processing_status": "completed",
                    "processing_completed_at": datetime.now(timezone.utc),
                }},
            )

            logger.info(
                "[NUTRITION-ENRICH] Enriched event %s: %.0f cal",
                event_id, totals["total_calories"],
            )

            # Update protein tracking — pass the meal's event_date so the
            # bucket lands on the user's local day, not UTC.
            if totals["total_protein"] > 0:
                update_daily_protein(
                    conversation.user_id,
                    event_id,
                    totals["total_protein"],
                    db,
                    event_date=event_doc.get("event_date"),
                )

        except Exception as exc:
            logger.error("[NUTRITION-ENRICH] Failed for event %s: %s", event_id, exc)


def _handle_menstrual_cycle_events(
    conversation: Conversation,
    event_result: Any,
    db: Any,
) -> None:
    """Handle period_start detection + cycle_id stamping on all extracted
    menstrual events.

    Two responsibilities:
    1. If a period_start event was extracted, run ``on_period_start()`` to
       generate a new ``cycle_id`` and reset cycle state.
    2. Stamp ``cycle_id`` on EVERY extracted menstrual event (including
       the period_start itself) so they're all linked to the correct cycle.

    Ordering: period_start fires first → new cycle_id generated → all
    events (including period_start + any co-extracted symptoms) get the
    new cycle_id. For non-period_start-only batches, the existing
    cycle_id from memory is used.
    """
    from calorify.pipeline.menstrual_cycle_state import on_period_start

    user_id = conversation.user_id

    # Collect all menstrual event IDs from this extraction batch
    menstrual_event_oids = []
    period_start_event = None

    for event_id in event_result.event_ids:
        oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
        event_doc = db["MenstrualCycleEvent"].find_one({"_id": oid})
        if not event_doc or event_doc.get("module") != "menstrual_cycle":
            continue
        menstrual_event_oids.append(oid)
        if event_doc.get("event_type") == "period_start" and period_start_event is None:
            period_start_event = event_doc

    if not menstrual_event_oids:
        return

    # Step 1: If period_start exists, fire on_period_start to generate
    # the new cycle_id
    cycle_id = None
    if period_start_event:
        event_date = period_start_event.get("event_date", datetime.now(timezone.utc))
        result = on_period_start(user_id, db, event_date)
        cycle_id = result.get("cycle_id")
        logger.info(
            "[MENSTRUAL] Period start detected — cycle reset: day %d, "
            "cycle_id=%s, next predicted: %s",
            result.get("current_day", 1),
            cycle_id,
            result.get("next_period_predicted", "unknown"),
        )

    # Step 2: If no period_start, read the existing cycle_id from memory
    if not cycle_id:
        mem_doc = db["MenstrualCycleMemory"].find_one(
            {"user_id": user_id},
            {"current_cycle.cycle_id": 1},
        )
        if mem_doc:
            cycle_id = (mem_doc.get("current_cycle") or {}).get("cycle_id")

    # Step 3: Stamp cycle_id on all extracted menstrual events
    if cycle_id and menstrual_event_oids:
        result = db["MenstrualCycleEvent"].update_many(
            {"_id": {"$in": menstrual_event_oids}, "cycle_id": None},
            {"$set": {"cycle_id": cycle_id}},
        )
        logger.info(
            "[MENSTRUAL] Stamped cycle_id=%s on %d/%d extracted events",
            cycle_id, result.modified_count, len(menstrual_event_oids),
        )


def _track_supplement_protein(
    conversation: Conversation,
    event_result: Any,
    db: Any,
) -> None:
    """Track protein from supplement events (e.g., whey protein shake).

    If a SupplementItem has protein_g set, count it toward daily protein total.
    """
    from bson import ObjectId
    from calorify.app.protein.service import update_daily_protein

    for event_id in event_result.event_ids:
        oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
        event_doc = db["SupplementEvent"].find_one({"_id": oid})
        if not event_doc or event_doc.get("module") != "supplements":
            continue

        total_protein = 0.0
        for supp in event_doc.get("supplements_taken", []):
            protein = supp.get("protein_g")
            if protein and protein > 0:
                total_protein += protein

        if total_protein > 0:
            update_daily_protein(
                conversation.user_id,
                event_id,
                total_protein,
                db,
                event_date=event_doc.get("event_date"),
            )
            logger.info(
                "[SUPPLEMENT-PROTEIN] Tracked %.1fg protein from supplements (event %s)",
                total_protein, event_id,
            )


def _update_training_memory_from_events(
    conversation: Conversation,
    event_result: Any,
    db: Any,
) -> None:
    """After TrainingEvent extraction, update PR records + streak + link
    to the saved Routine (if the workout session used one).

    - Stamps routine_id + routine_name on the TrainingEvent (read from
      ``Conversation.workout_state.routine_id``).
    - Calls ``on_training_event_created`` which:
      * Upserts any new PRs into ``TrainingMemory.pr_records``
      * Updates the training streak
      * Increments ``Routine.times_completed`` if routine_id is set
    """
    from bson import ObjectId
    from calorify.app.training.memory_updater import on_training_event_created
    from calorify.app.training.schema import TrainingEvent

    # Pull routine_id from the conversation's workout_state if present
    routine_id: str | None = None
    routine_name: str | None = None
    workout_state = getattr(conversation, "workout_state", None)
    if workout_state:
        routine_id = getattr(workout_state, "routine_id", None)
        # Routine name lives on the first block if the conversation came
        # from a routine-driven session.
        blocks = getattr(workout_state, "blocks", []) or []
        if blocks:
            routine_name = getattr(blocks[0], "name", None)

    for event_id in event_result.event_ids:
        try:
            oid = ObjectId(event_id) if ObjectId.is_valid(event_id) else event_id
            event_doc = db["TrainingEvent"].find_one({"_id": oid})
            if not event_doc or event_doc.get("module") != "training":
                continue

            # Stamp routine linkage on the TrainingEvent doc
            if routine_id and not event_doc.get("routine_id"):
                db["TrainingEvent"].update_one(
                    {"_id": oid},
                    {
                        "$set": {
                            "routine_id": routine_id,
                            "routine_name": routine_name,
                        },
                    },
                )
                event_doc["routine_id"] = routine_id
                event_doc["routine_name"] = routine_name

            # Hydrate into the Pydantic model for the memory updater.
            # Mongo returns _id as ObjectId; the Pydantic schema declares it
            # as str. Stringify before validation.
            try:
                event_doc_for_model = dict(event_doc)
                event_doc_for_model["_id"] = str(event_doc_for_model["_id"])
                training_event = TrainingEvent.model_validate(event_doc_for_model)
            except Exception:
                logger.warning(
                    "[TRAINING-MEMORY] Could not validate TrainingEvent %s, skipping",
                    event_id, exc_info=True,
                )
                continue

            result = on_training_event_created(
                db, conversation.user_id, training_event, event_id,
            )
            logger.info(
                "[TRAINING-MEMORY] Post-event update for %s: PRs=%s, streak=%s, "
                "routine_logged=%s",
                event_id,
                result.get("prs"),
                result.get("streak"),
                result.get("routine_logged"),
            )
        except Exception:
            logger.exception(
                "[TRAINING-MEMORY] Failed to process training event %s",
                event_id,
            )


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------


def _send_pattern_notifications(
    db: Any,
    user_id: str,
    triggered_pattern_ids: list[str],
) -> None:
    """Send FCM push notification for each newly triggered pattern."""
    try:
        user_doc = db["User"].find_one({"user_id": user_id}, {"fcm_tokens": 1})
        if not user_doc:
            return
        tokens = user_doc.get("fcm_tokens", [])
        if not tokens:
            return

        from calorify.core.notifications import send_pattern_detected_notification
        from bson import ObjectId

        for pattern_id in triggered_pattern_ids:
            # Look up pattern name
            pattern_name = "New pattern"
            try:
                pattern_doc = db["Pattern"].find_one(
                    {"pattern_id": pattern_id},
                    {"pattern_name": 1},
                )
                if pattern_doc:
                    pattern_name = pattern_doc.get("pattern_name", "New pattern")
            except Exception:
                pass

            result = send_pattern_detected_notification(
                tokens=tokens,
                pattern_id=pattern_id,
                pattern_name=pattern_name,
            )

            # Clean up invalid tokens on first failure
            if result.invalid_tokens:
                valid = [t for t in tokens if t not in result.invalid_tokens]
                db["User"].update_one(
                    {"user_id": user_id},
                    {"$set": {"fcm_tokens": valid}},
                )
                tokens = valid  # Use cleaned list for remaining patterns
                if not tokens:
                    break

        logger.info(
            "[FCM] Pattern notifications sent for %d patterns to user %s",
            len(triggered_pattern_ids),
            user_id,
        )
    except Exception:
        logger.warning("[FCM] Failed to send pattern notifications for %s", user_id, exc_info=True)


def _send_completion_notification(
    db: Any,
    user_id: str,
    conversation_id: str,
    mode: str,
    events_logged: int,
    modules: list[str],
) -> None:
    """Send FCM push notification when post-conversation processing completes."""
    try:
        # Look up user's FCM tokens
        user_doc = db["User"].find_one({"user_id": user_id}, {"fcm_tokens": 1})
        if not user_doc:
            return
        tokens = user_doc.get("fcm_tokens", [])
        if not tokens:
            logger.debug("[FCM] No tokens for user %s, skipping notification", user_id)
            return

        from calorify.core.notifications import send_post_conversation_notification

        result = send_post_conversation_notification(
            tokens=tokens,
            conversation_id=conversation_id,
            mode=mode,
            events_logged=events_logged,
            modules=modules,
        )

        # Clean up invalid tokens
        if result.invalid_tokens:
            valid = [t for t in tokens if t not in result.invalid_tokens]
            db["User"].update_one(
                {"user_id": user_id},
                {"$set": {"fcm_tokens": valid}},
            )
            logger.info("[FCM] Cleaned %d invalid tokens for user %s", len(result.invalid_tokens), user_id)

    except Exception:
        logger.warning("[FCM] Failed to send completion notification for %s", user_id, exc_info=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _update_flow_result(
    db: Any,
    conversation_id: str,
    flow_name: str,
    result: Any,
) -> None:
    """Update the Conversation document with a flow's result (checkpointing)."""
    from bson import ObjectId as _ObjId

    try:
        result_dict = result.model_dump() if hasattr(result, "model_dump") else result
        # Try both ObjectId and string — seed may use either format
        oid = _ObjId(conversation_id) if _ObjId.is_valid(conversation_id) else conversation_id
        db["Conversation"].update_one(
            {"_id": oid},
            {
                "$set": {
                    f"post_conversation.{flow_name}": result_dict,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
    except Exception:
        logger.exception(
            "[POST-CONV] Failed to checkpoint %s result for %s",
            flow_name,
            conversation_id,
        )


def _skip_result(reason: str) -> Any:
    """Create a generic skipped result."""
    from calorify.app.conversation.schema import PatternActivationResult

    return PatternActivationResult(
        status=PostProcessingStatus.SKIPPED,
        completed_at=datetime.now(timezone.utc),
        errors=[reason],
    )


def _get_workout_state_text(conversation: Conversation, db: Any) -> str | None:
    """Retrieve the workout_state_text from the conversation document.

    The WorkoutEngine stores this as a separate field during the session.
    """
    try:
        doc = db["Conversation"].find_one(
            {"_id": conversation.id},
            {"workout_state_text": 1},
        )
        if doc:
            return doc.get("workout_state_text")
    except Exception:
        logger.debug("[POST-CONV] Could not fetch workout_state_text")
    return None
