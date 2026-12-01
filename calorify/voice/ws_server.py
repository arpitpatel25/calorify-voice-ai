"""
WebSocket Server — exposes the voice pipeline over WebSocket for Flutter app.

Supports both standard (quick conversation) and workout modes, and
supports session resume after a transient disconnect (pause button,
phone call, network blip, app backgrounded) for a grace window.

Protocol — new connection:
    1. Client connects to ws://<host>:<port>/ws/voice
    2. Client sends JSON config message:
       {"type": "config", "mode": "workout", "user_id": "...", ...}
    3. Server sends JSON ready message:
       {"type": "ready", "conversation_id": "...", "routine": {...}}
    4. Audio exchange (binary PCM16 16kHz mono both ways)
    5. Server sends transcript events:
       {"type": "transcript", "speaker": "user"|"ai", "text": "..."}

Protocol — resume (reconnect within grace window):
    1. Client connects with config including resume_conversation_id:
       {"type": "config", "resume_conversation_id": "...", "user_id": "..."}
    2a. Server sends {"type": "resumed", "conversation_id": "...", ...}
        and the audio loop continues against the existing pipeline/engine.
    2b. OR server sends {"type": "resume_failed", "reason": "..."} and
        closes. The client must start a fresh session.
        Reasons: not_found | forbidden | already_active | conversation_finalized

Protocol — explicit end:
    Client sends {"type": "end"} or {"type": "end_conversation"} — this
    finalizes the session immediately (post-processing runs, conversation
    is committed). Any disconnect WITHOUT an explicit end message is
    treated as a transient drop: the session hibernates in memory for
    the grace window (default 20 min) and can be resumed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Optional

# ---------------------------------------------------------------------------
# Bootstrap: load env vars before any calorify imports
# ---------------------------------------------------------------------------

def _bootstrap_env():
    """Load .env.dev and set required env vars."""
    from dotenv import load_dotenv

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))

    for env_name in [".env.dev", ".env"]:
        env_file = os.path.join(project_root, env_name)
        if os.path.exists(env_file):
            load_dotenv(env_file, override=True)
            print(f"Loaded env from {env_file}")
            break
    else:
        print(f"WARNING: No .env.dev or .env found in {project_root}, relying on existing env vars")

    os.environ.setdefault("STAGE", "dev")

    if not os.environ.get("GROQ_API_KEY"):
        print("WARNING: GROQ_API_KEY not set — add it to your .env file")


_bootstrap_env()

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

# Now safe to import calorify modules
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
import uvicorn

from calorify.app.conversation.schema import ConversationMode, WorkoutEndTrigger
from calorify.app.routine.service import RoutineService
from calorify.app.user.repository import UserRepository
from calorify.core.database import get_db
from calorify.voice.pipeline.core.events import (
    BargeInEvent,
    EventType,
    LLMCompleteEvent,
    PhaseChangedEvent,
    TTSChunkEvent,
    TurnCompleteEvent,
    make_infra_event,
)
from calorify.voice.pipeline.components.ui_event_emitter import UIEventEmitter
from calorify.voice.session_factory import build_session, create_workout_engine, SessionSetupResult
from calorify.voice.session_registry import (
    DEFAULT_GRACE_SECONDS,
    ResumeError,
    SessionEntry,
    get_registry,
)
# seed_triathlete is a dev-only test helper that lives in tests/ (excluded
# from production deploys via rsync --exclude 'tests'). Import it lazily
# so the server starts on EC2 even without the test fixtures.
#
# TEST_USER_ID is intentionally None when the seed module is missing — the
# /workout-test/seed and /workout-test/routines endpoints below require the
# seed module to be present, and the production WebSocket path refuses to
# start a session without a real user_id from the client config message.
TEST_USER_ID: str | None = None
try:
    from calorify.voice.tests.interactive.seed_triathlete import (
        TEST_USER_ID,
        seed_triathlete,
    )
except ImportError:
    seed_triathlete = None  # type: ignore

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)

for noisy in ["httpx", "httpcore", "websockets", "urllib3", "pymongo"]:
    logging.getLogger(noisy).setLevel(logging.WARNING)

logger = logging.getLogger("ws_server")

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Audio format — no conversion needed
# ---------------------------------------------------------------------------
# Flutter sends PCM16 16kHz mono. Pipeline now uses PCM16 16kHz natively.
# No more mulaw/8kHz conversion (Twilio legacy removed).


app = FastAPI(title="Calorify Voice Test Server", version="1.0.0")


@app.get("/health")
async def health():
    return {"status": "ok", "build": "2026-04-28-sleep-dedup-cache-inv"}


@app.post("/workout-test/seed")
async def seed_user():
    """Seed the triathlete test user (dev only)."""
    if seed_triathlete is None:
        return JSONResponse(status_code=404, content={"error": "Seed not available in production"})
    try:
        db = get_db()
        user_id = seed_triathlete(db, reset=True)
        return {"status": "ok", "user_id": user_id}
    except Exception as e:
        logger.exception("Seed failed")
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/workout-test/routines")
async def list_routines(user_id: str):
    """List available routines for a user. user_id is required."""
    try:
        db = get_db()
        routine_service = RoutineService(db)
        routines = routine_service.list_routines(user_id)
        return {
            "routines": [
                {
                    "id": r.id,
                    "name": r.name,
                    "description": r.description,
                    "tags": r.tags,
                    "blocks": len(r.blocks),
                    "total_steps": r.total_steps,
                }
                for r in routines
            ]
        }
    except Exception as e:
        logger.exception("List routines failed")
        return JSONResponse(status_code=500, content={"error": str(e)})


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@app.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket):
    """Production-compatible endpoint — same as workout-test but at /ws/voice."""
    await workout_test_ws(websocket)


@app.websocket("/ws/workout-test")
async def workout_test_ws(websocket: WebSocket):
    """WebSocket endpoint with session-resume support.

    Two paths:
    - New session: config message has no `resume_conversation_id`
      → build pipeline+engine+session, register in SessionRegistry, run loop
    - Resume: config message has `resume_conversation_id`
      → look up entry in registry, rebind ws_holder, skip setup, run loop
    """
    await websocket.accept()
    logger.info("[WS] Client connected")

    # Step 1: read config
    try:
        raw = await websocket.receive_text()
        config_msg = json.loads(raw)
    except Exception:
        logger.warning("[WS] Failed to read config message")
        try:
            await websocket.close()
        except Exception:
            pass
        return

    if config_msg.get("type") != "config":
        try:
            await websocket.send_text(json.dumps(make_infra_event(
                "config_error",
                {"message": "Expected config message"},
            )))
            await websocket.close()
        except Exception:
            pass
        return

    # user_id is mandatory — no fallback. Reject the connection if the
    # client didn't send a Firebase UID.
    user_id = config_msg.get("user_id")
    if not user_id:
        logger.warning("[WS] Rejected connection: config message missing user_id")
        try:
            await websocket.send_text(json.dumps(make_infra_event(
                "config_error",
                {"message": "user_id is required in config message"},
            )))
            await websocket.close()
        except Exception:
            pass
        return

    resume_conv_id = config_msg.get("resume_conversation_id")
    registry = get_registry()

    logger.info(
        "[WS] Config parsed: user_id='%s', mode=%s, resume=%s",
        user_id,
        config_msg.get("mode"),
        resume_conv_id,
    )

    # Speaker-ID one-time enrollment flow — not a conversation session.
    if config_msg.get("mode") == "enrollment":
        await _handle_enrollment_ws(
            websocket,
            user_id=user_id,
            device_key=config_msg.get("device_key"),
            device_label=config_msg.get("device_label"),
        )
        return

    if resume_conv_id:
        await _handle_resume(websocket, resume_conv_id, user_id, registry)
    else:
        await _handle_new_session(websocket, config_msg, user_id, registry)


# ---------------------------------------------------------------------------
# Session-resume helpers
# ---------------------------------------------------------------------------


async def _handle_resume(
    websocket: WebSocket,
    resume_conv_id: str,
    user_id: str,
    registry,
) -> None:
    """Attempt to rebind an existing hibernated session to this new WebSocket."""
    entry, err = await registry.resume(resume_conv_id, user_id)
    if err is not None:
        logger.info(
            "[WS] Resume rejected for conv=%s user=%s reason=%s",
            resume_conv_id,
            user_id,
            err.value,
        )
        try:
            await websocket.send_text(json.dumps(make_infra_event(
                "resume_failed",
                {"reason": err.value, "conversation_id": resume_conv_id},
            )))
            await websocket.close()
        except Exception:
            pass
        return

    # Rebind the WS holder so bus subscribers from the original handler now
    # target this new socket.
    ws_holder = entry.context.get("ws_holder")
    if ws_holder is None:
        # Shouldn't happen — means the session was registered without
        # a holder. Fail safely.
        logger.error(
            "[WS] Resume entry %s missing ws_holder context — aborting",
            resume_conv_id,
        )
        await registry.finalize_explicit(resume_conv_id)
        try:
            await websocket.send_text(json.dumps(make_infra_event(
                "resume_failed",
                {"reason": "conversation_finalized", "conversation_id": resume_conv_id},
            )))
            await websocket.close()
        except Exception:
            pass
        return

    ws_holder["ws"] = websocket
    entry.context["explicit_end"] = False
    entry.context["session_ended"] = False

    # Send resumed event with a state snapshot so the client can refresh UI.
    resumed_payload: dict = {
        "conversation_id": entry.conversation_id,
        "user_id": user_id,
        "resume_count": entry.resume_count,
    }
    workout_engine = entry.workout_engine
    if workout_engine is not None:
        resumed_payload["workout_state_text"] = workout_engine.workout_state_text
        resumed_payload["is_ending"] = workout_engine.is_ending
    routine_info = entry.context.get("routine_info")
    if routine_info:
        resumed_payload["routine"] = routine_info

    try:
        await websocket.send_text(json.dumps(make_infra_event("resumed", resumed_payload)))
    except Exception:
        logger.warning("[WS] Failed to send resumed event for %s", resume_conv_id)

    logger.info(
        "[WS] Session %s resumed (resume_count=%d)",
        entry.conversation_id,
        entry.resume_count,
    )

    # Re-enable inactivity monitor (grace-reset was done by on_resume callback,
    # but calling again is harmless and makes the handler path explicit).
    pipeline = entry.pipeline
    if pipeline is not None:
        pipeline.resume_inactivity_monitor()

    # Run the audio loop against the existing runtime objects.
    explicit_end = await _run_audio_loop(websocket, entry)

    # Loop exit — either explicit end or implicit disconnect.
    await _post_loop_transition(entry, registry, explicit_end)

    try:
        await websocket.close()
    except Exception:
        pass


async def _handle_new_session(
    websocket: WebSocket,
    config_msg: dict,
    user_id: str,
    registry,
) -> None:
    """Build a fresh session + pipeline + engine and register for resume."""
    conversation_mode = config_msg.get("mode", "workout")
    workout_mode = config_msg.get("workout_mode", "ambient")
    routine_name = config_msg.get("routine_name")
    do_seed = config_msg.get("seed", False)
    # STT provider precedence: server-side env var override (for A/B
    # rollouts) > client-supplied stt_provider > default.
    from calorify.core.config import settings as _settings
    server_override = (_settings.VOICE_STT_PROVIDER or "").strip().lower()
    if server_override:
        stt_provider = server_override
        logger.info(
            "[WS] STT provider overridden by VOICE_STT_PROVIDER=%s "
            "(client requested %r)",
            server_override, config_msg.get("stt_provider"),
        )
    else:
        stt_provider = config_msg.get("stt_provider", "elevenlabs")
    # LLM provider/model come from calorify.voice.models, not client config.

    logger.info(
        "[WS] New session config: mode=%s, workout_mode=%s, routine=%s, seed=%s",
        conversation_mode, workout_mode, routine_name, do_seed,
    )

    db = get_db()

    if do_seed and seed_triathlete is not None:
        logger.info("[WS] Seeding test user...")
        seed_triathlete(db, reset=True)
        logger.info("[WS] Seed complete")

    if conversation_mode == "standard":
        mode = ConversationMode.STANDARD
    elif conversation_mode == "onboarding":
        mode = ConversationMode.ONBOARDING
    else:
        mode = ConversationMode.WORKOUT

    # Guard: clean up ALL stale conversations for this user so they don't
    # block the new session.  Two categories:
    #   1. "active" orphans — WebSocket dropped without End button, server
    #      restarted before grace expiry. Mark abandoned immediately.
    #   2. "completed" but post-processing never finished — enqueue to SQS
    #      for async processing instead of running inline (inline takes
    #      5-10s and causes a TTS/ready race condition on Flutter).
    try:
        from bson import ObjectId as _ObjId
        now = datetime.now(timezone.utc)

        # 1. Force-close active orphans
        active_orphans = list(db["Conversation"].find(
            {"user_id": user_id, "status": "active"},
            {"_id": 1, "created_at": 1},
        ))
        if active_orphans:
            orphan_ids = [c["_id"] for c in active_orphans]
            db["Conversation"].update_many(
                {"_id": {"$in": orphan_ids}},
                {"$set": {
                    "status": "abandoned",
                    "ended_at": now,
                    "processing_status": "skipped",
                }},
            )
            logger.info(
                "[WS] Abandoned %d active orphan(s): %s",
                len(orphan_ids),
                [str(oid) for oid in orphan_ids],
            )

        # 2. Enqueue completed-but-unprocessed conversations (don't run inline)
        stale_completed = list(db["Conversation"].find(
            {
                "user_id": user_id,
                "status": "completed",
                "processing_status": {"$ne": "completed"},
            },
            {"_id": 1},
        ))
        if stale_completed:
            stale_ids = [str(c["_id"]) for c in stale_completed]
            logger.info(
                "[WS] Found %d completed-but-unprocessed conversation(s): %s",
                len(stale_ids), stale_ids,
            )
            try:
                await websocket.send_text(json.dumps(make_infra_event(
                    "processing_previous",
                    {"message": "Processing your last conversation..."},
                )))
            except Exception:
                pass
            # Enqueue each for async processing via SQS
            for stale_id in stale_ids:
                try:
                    from calorify.core.queue import SQSClient
                    queue = SQSClient()
                    queue.send_event_job(
                        user_id=user_id,
                        payload={
                            "conversation_id": stale_id,
                            "user_id": user_id,
                        },
                    )
                    logger.info("[WS] Enqueued stale conversation %s for async processing", stale_id)
                except Exception:
                    # SQS not available (local dev) — mark as skipped rather
                    # than blocking the new session with inline processing.
                    db["Conversation"].update_one(
                        {"_id": _ObjId(stale_id)},
                        {"$set": {"processing_status": "skipped"}},
                    )
                    logger.warning("[WS] Could not enqueue %s — marked as skipped", stale_id)
    except Exception as guard_exc:
        logger.warning("[WS] Session guard check failed: %s", guard_exc)

    # Mutable WS holder — bus subscribers read through this so resume can
    # swap the active WebSocket without re-subscribing.
    ws_holder: dict = {"ws": websocket}
    # Shared flags across first handler and any resume handlers.
    shared_flags: dict = {"explicit_end": False, "session_ended": False}

    async def _on_auto_end():
        """Inactivity auto-end → finalize (not hibernate). Signals loop to exit."""
        shared_flags["session_ended"] = True
        # This path is a terminal end — treat like explicit end so we
        # finalize rather than hibernate.
        shared_flags["explicit_end"] = True
        current_ws = ws_holder.get("ws")
        if current_ws is not None:
            try:
                await current_ws.send_text(json.dumps(make_infra_event(
                    "session_end",
                    {"reason": "auto"},
                )))
            except Exception:
                pass

    # --- Shared session setup (pre-conversation, routine, session, pipeline) ---
    try:
        from calorify.core.config import settings as _settings
        setup: SessionSetupResult = await build_session(
            db=db, user_id=user_id, mode=mode,
            stt_provider=stt_provider,
            routine_name=routine_name, workout_mode=workout_mode,
            on_auto_end=_on_auto_end,
            speaker_gate_enabled=_settings.VOICE_SPEAKER_GATE_ENABLED,
            device_key=config_msg.get("device_key"),
        )
    except ValueError as e:
        await websocket.send_text(json.dumps(make_infra_event(
            "setup_error",
            {"message": str(e)},
        )))
        return

    session = setup.session
    pipeline = setup.pipeline
    conversation_id = setup.conversation_id
    conversation_opener = setup.conversation_opener
    routine = setup.routine
    routine_id = setup.routine_id
    pre_conversation_questions = setup.pre_conversation_questions

    routine_info = None
    if routine is not None:
        routine_info = {
            "name": routine.name,
            "blocks": len(routine.blocks),
            "total_steps": routine.total_steps,
        }

    # Workout engine holder so the phase-transition callback can populate it
    # and the bus closures can read it through this dict.
    engine_holder: dict = {"engine": None}
    # Latch so PhaseChangedEvent (workout.started) fires exactly once even if
    # transition_to_ambient is called multiple times (e.g. tool-call path).
    workout_started_emitted: dict = {"value": False}

    async def _start_workout_engine():
        if engine_holder["engine"] is not None:
            return
        # Set a sentinel immediately so the second call site (prompt-refresh
        # task vs explicit call) sees a truthy value and bails out while the
        # first caller is still awaiting create_workout_engine().
        engine_holder["engine"] = ...  # sentinel — replaced below

        engine = await create_workout_engine(
            pipeline=pipeline,
            session=session,
            db=db,
            user_id=user_id,
            conversation_id=conversation_id,
            routine=routine,
            routine_id=routine_id,
            on_auto_end=_on_auto_end,
        )
        engine_holder["engine"] = engine

    async def _emit_workout_started_and_start_engine():
        """Single point of truth for PRE_WORKOUT → AMBIENT side-effects.

        Fires PhaseChangedEvent (UI emitter forwards `workout.started`) and
        starts the workout engine. Idempotent — the latch + engine_holder
        sentinel make repeat calls cheap.

        Triggered from `_on_prompt_refresh` whenever the session's phase has
        just flipped to AMBIENT, regardless of who flipped it (explicit
        no-pre-questions kickoff OR the LLM's `log_exercise_start` tool
        call going through tool_executor's auto-transition).
        """
        if not workout_started_emitted["value"]:
            workout_started_emitted["value"] = True
            await pipeline.bus.publish(PhaseChangedEvent(
                from_phase="pre",
                to_phase="ambient",
                workout_mode=workout_mode,
                routine_name=routine.name if routine else None,
            ))
        # Brief delay so workout.started UI event reaches the client before
        # the engine starts logging into the same conversation.
        await asyncio.sleep(0.5)
        if engine_holder["engine"] is None:
            await _start_workout_engine()

    def _on_prompt_refresh(new_prompt, new_tools):
        if session.workout_state:
            from calorify.app.conversation.schema import WorkoutPhase
            if (
                session.workout_state.phase == WorkoutPhase.AMBIENT
                and engine_holder["engine"] is None
            ):
                asyncio.get_event_loop().create_task(
                    _emit_workout_started_and_start_engine()
                )
                return
        pipeline.update_system_prompt(new_prompt)
        pipeline.update_tool_definitions(new_tools)
        logger.info("[WS] Pipeline prompt/tools refreshed after phase transition")

    session.set_prompt_refresh_callback(_on_prompt_refresh)

    # Bus subscribers — capture ws_holder/session/engine_holder, NOT websocket
    # directly. This is what allows a resume handler to swap the live WS
    # without re-subscribing or restarting the pipeline.
    async def _on_user_speech(event: TurnCompleteEvent):
        if not event.text:
            return
        session.add_transcript_entry("user", event.text)
        current_ws = ws_holder.get("ws")
        if current_ws is None:
            return  # hibernating — drop outbound messages silently
        try:
            await current_ws.send_text(json.dumps(make_infra_event(
                "transcript",
                {"speaker": "user", "text": event.text},
            )))
        except Exception:
            pass

    async def _on_ai_response(event: LLMCompleteEvent):
        if not event.text:
            return
        session.add_transcript_entry("ai", event.text)
        current_ws = ws_holder.get("ws")
        if current_ws is None:
            return
        try:
            payload: dict = {"speaker": "ai", "text": event.text}
            if event.tool_calls:
                payload["tool_calls"] = [
                    tc.get("function", {}).get("name", "?")
                    for tc in event.tool_calls
                ]
            await current_ws.send_text(json.dumps(make_infra_event(
                "transcript",
                payload,
            )))
        except Exception:
            pass

    async def _on_tts_chunk(event: TTSChunkEvent):
        if not event.audio_data:
            return
        current_ws = ws_holder.get("ws")
        if current_ws is None:
            return
        try:
            await current_ws.send_bytes(event.audio_data)
        except Exception:
            pass

    async def _on_barge_in(event: BargeInEvent):
        """Forward barge-in event to Flutter so it can flush its audio buffer
        and stop playback immediately. Without this, Flutter keeps playing
        buffered TTS audio even after the backend has stopped generating."""
        current_ws = ws_holder.get("ws")
        if current_ws is None:
            return
        try:
            await current_ws.send_text(json.dumps(make_infra_event(
                "barge_in",
                {"interrupted_text": event.interrupted_text[:100]},
            )))
            logger.info("[WS] Sent barge_in event to Flutter")
        except Exception:
            pass

    pipeline.bus.subscribe(EventType.TURN_COMPLETE, _on_user_speech)
    pipeline.bus.subscribe(EventType.LLM_COMPLETE, _on_ai_response)
    pipeline.bus.subscribe(EventType.TTS_CHUNK, _on_tts_chunk)
    pipeline.bus.subscribe(EventType.BARGE_IN, _on_barge_in)

    # UI event emitter — forwards workout-mode UI events as JSON envelopes
    # to the WebSocket. Subscribes to internal pipeline events
    # (WorkoutStateChangedEvent, PhaseChangedEvent, TimerStartedEvent,
    # TimerAlertEvent, TimerCancelledEvent, WorkoutErrorEvent) and emits
    # the corresponding `category: "ui"` events. Holds the speech behavior
    # table that decides whether AI speech accompanies each event.
    ui_emitter = UIEventEmitter(
        event_bus=pipeline.bus,
        ws_holder=ws_holder,
        speak_fn=pipeline._tts_component.speak if hasattr(pipeline, "_tts_component") else None,
    )
    await ui_emitter.start()

    # Start pipeline and trigger workout engine if this is an assist session.
    await pipeline.start()

    if mode == ConversationMode.WORKOUT and routine:
        # ASSIST mode with a routine. Two paths, both routed through the
        # phase-transition machinery (no separate kickoff function):
        #   (a) pre-questions exist → ask them first; the LLM emits
        #       log_exercise_start once questions are covered, the tool
        #       executor auto-transitions PRE_WORKOUT → AMBIENT, and
        #       _on_prompt_refresh runs _emit_workout_started_and_start_engine.
        #   (b) no pre-questions    → call session.transition_to_ambient()
        #       directly; the same _on_prompt_refresh path handles the rest.
        #
        # The strong signal is the LLM's tool call (same mechanism ambient
        # mode uses). QuestionTracker is no longer in the kickoff path —
        # it stalls when questions are hard to cover and previously left
        # assist mode stuck in PRE_WORKOUT forever.
        # See docs/VOICE_ASSIST_FIXES.md issue #75 (and the follow-up that
        # replaced the tracker-callback gate with a tool-call gate).
        if pre_conversation_questions:
            logger.info(
                "[WS] Assist + %d pre-question(s) — kickoff will fire when "
                "the LLM calls log_exercise_start with the routine's first exercise",
                len(pre_conversation_questions),
            )
            # Trigger the LLM to greet and ask the first pre-question. The
            # assist-mode pre-workout system prompt (LAYER_2_WORKOUT_PRE +
            # LAYER_2_WORKOUT_PRE_ASSIST_KICKOFF) already instructs it to
            # call log_exercise_start with the routine's first exercise
            # after all pre-questions are covered.
            await pipeline.bus.publish(TurnCompleteEvent(
                text=(
                    "(session started — greet the user and ask the first "
                    "pre-workout question from your tracking list. After "
                    "all questions are covered, call log_exercise_start with "
                    "the routine's first exercise to begin assist tracking.)"
                ),
                confidence=1.0,
                user_state="DONE",
            ))
        else:
            # No pre-questions — flip phase immediately. _on_prompt_refresh
            # will emit workout.started + start the engine.
            session.transition_to_ambient()
    else:
        # No separate greeting TTS call. Instead, trigger a single
        # synthetic turn that lets the LLM generate the greeting +
        # first question as one utterance. This eliminates:
        # - Greeting/response overlap (two TTS streams colliding)
        # - The asyncio.sleep timing guesswork
        # - The "(ready to start)" text triggering the skip condition
        #   in LAYER_2_WORKOUT_PRE
        #
        # The LLM has the conversation opener context in the system
        # prompt (Layer 2 mode behavior + Layer 6 question tracking)
        # and will naturally greet + ask the first pending question.
        await pipeline.bus.publish(TurnCompleteEvent(
            text="(session started — greet the user and ask the first question from your tracking list)",
            confidence=1.0,
            user_state="DONE",
        ))

    # Register the session with the resume registry BEFORE sending ready,
    # so the client could (in theory) reconnect the instant it sees ready.
    entry = _build_session_entry(
        conversation_id=conversation_id,
        user_id=user_id,
        session=session,
        pipeline=pipeline,
        engine_holder=engine_holder,
        ws_holder=ws_holder,
        shared_flags=shared_flags,
        routine_info=routine_info,
        registry=registry,
    )
    await registry.register(entry)

    # Ready message (fresh session)
    try:
        await websocket.send_text(json.dumps(make_infra_event(
            "ready",
            {
                "conversation_id": conversation_id,
                "user_id": user_id,
                "routine": routine_info,
                "grace_seconds": DEFAULT_GRACE_SECONDS,
            },
        )))
    except Exception:
        logger.warning("[WS] Failed to send ready message")

    logger.info("[WS] Session active — waiting for audio")

    # Audio loop
    explicit_end = await _run_audio_loop(websocket, entry)

    # Loop exit: decide between hibernate and finalize.
    await _post_loop_transition(entry, registry, explicit_end)

    try:
        await websocket.close()
    except Exception:
        pass


def _build_session_entry(
    *,
    conversation_id: str,
    user_id: str,
    session,
    pipeline,
    engine_holder: dict,
    ws_holder: dict,
    shared_flags: dict,
    routine_info: Optional[dict],
    registry,
) -> SessionEntry:
    """Construct the SessionEntry with hibernate/resume/finalize callbacks."""

    def _on_hibernate() -> None:
        """Called inside registry lock when the session enters grace."""
        ws_holder["ws"] = None
        try:
            pipeline.pause_inactivity_monitor()
        except Exception:
            logger.exception("[WS] pause_inactivity_monitor failed")

    def _on_resume() -> None:
        """Called inside registry lock when a new socket rebinds."""
        # The new handler sets ws_holder["ws"] after this callback returns.
        # We only reset the inactivity monitor here.
        try:
            pipeline.resume_inactivity_monitor()
        except Exception:
            logger.exception("[WS] resume_inactivity_monitor failed")

    async def _finalize() -> None:
        """Full teardown — invoked on explicit end OR grace expiry.

        Runs the original finally-block logic: stop engine + pipeline,
        flush session, enqueue post-processing. Idempotent — can only
        fire once because the registry guards state transitions.
        """
        logger.info("[WS] Finalizing conversation %s", conversation_id)

        engine = engine_holder.get("engine")
        if engine is not None:
            try:
                await engine.stop()
            except Exception:
                logger.exception("[WS] engine.stop failed")

        try:
            await pipeline.stop()
        except Exception:
            logger.exception("[WS] pipeline.stop failed")

        # Determine end trigger
        if engine is not None and engine.is_ending:
            end_trigger = WorkoutEndTrigger.VOICE_COMMAND
        elif shared_flags.get("session_ended"):
            end_trigger = WorkoutEndTrigger.INACTIVITY
        else:
            end_trigger = WorkoutEndTrigger.VOICE_COMMAND

        try:
            await session.end(status="completed", end_trigger=end_trigger)
        except Exception:
            logger.exception("[WS] session.end failed")

        # If SQS wasn't configured, fall back to inline post-processing so
        # local dev still works. In production SQS is always configured.
        if not getattr(session, "_sqs_enqueued", False):
            try:
                from calorify.workers.post_conversation_worker import _process_conversation
                logger.info(
                    "[WS] Inline post-processing fallback for %s",
                    conversation_id,
                )
                _process_conversation(conversation_id, user_id)
            except Exception as proc_exc:
                logger.warning("[WS] Inline post-processing failed: %s", proc_exc)

        # Try to send a final summary to whichever WS is currently bound
        # (there may be none if the client is gone).
        current_ws = ws_holder.get("ws")
        if current_ws is not None:
            summary = {
                "conversation_id": conversation_id,
                "duration_minutes": round(session.session_duration_minutes, 1),
                "turns": len(session.get_transcript()),
                "post_processing": {
                    "enqueued": getattr(session, "_sqs_enqueued", False),
                },
            }
            if engine is not None:
                summary["workout"] = {
                    "workout_state_text": engine.workout_state_text,
                    "conversation_summary": engine.conversation_summary,
                }
            try:
                await current_ws.send_text(json.dumps(make_infra_event(
                    "session_summary",
                    {"summary": summary},
                )))
            except Exception:
                pass

        logger.info("[WS] Finalize complete for %s", conversation_id)

    entry = SessionEntry(
        conversation_id=conversation_id,
        user_id=user_id,
        session=session,
        pipeline=pipeline,
        workout_engine=engine_holder.get("engine"),  # may be None pre-ambient
        finalize_cb=_finalize,
        on_hibernate=_on_hibernate,
        on_resume=_on_resume,
    )
    entry.context["ws_holder"] = ws_holder
    entry.context["engine_holder"] = engine_holder
    entry.context["shared_flags"] = shared_flags
    entry.context["routine_info"] = routine_info
    # Allow late binding of workout_engine on the entry once it's created.
    entry.context["refresh_engine_ref"] = lambda: setattr(
        entry, "workout_engine", engine_holder.get("engine"),
    )
    return entry


ENROLLMENT_PROMPTS = [
    "Say: My name is <your name> and I train regularly.",
    "Say: Today I am logging my workout with Calorify.",
    "Say: Bench press, squats, and deadlifts are my main lifts.",
]
ENROLLMENT_MIN_SECS = 10.0


async def _handle_enrollment_ws(
    websocket: WebSocket,
    user_id: str,
    device_key: Optional[str] = None,
    device_label: Optional[str] = None,
) -> None:
    """Per-device speaker-ID enrollment over WebSocket.

    Flow is unchanged from the original single-fingerprint flow except
    that the resulting embeddings are stored against a specific device.
    ``device_key`` is the slug Flutter computed from the OS audio
    productName (e.g. ``"airpods-pro"``); ``device_label`` is the
    human-readable form (``"AirPods Pro"``) shown in the settings UI.

    Backwards-compat: when ``device_key`` is missing, we enrol into a
    ``"default"`` device — same behaviour the legacy path produced.

    Protocol:
      1. Server → client: {"type": "enrollment_prompt", "prompts": [...], "min_seconds": N}
      2. Client streams binary PCM16 @ 16kHz (same as voice session).
         Between prompts client sends {"type": "clip_end"}. Server replies
         {"type": "clip_accepted", "total_seconds": X, "ready": bool}.
      3. When ready, client sends {"type": "done"}.
         Server computes the centroid, persists it on the User doc, and
         replies {"type": "enrollment_complete", "fingerprint_id": "..."}.
         On failure: {"type": "enrollment_failed", "reason": "..."}.
    """
    from calorify.voice.speaker_id.enrollment import EnrollmentSession
    from calorify.voice.speaker_id.verifier import DEFAULT_THRESHOLD

    norm_device_key = (device_key or "default").strip() or "default"
    norm_device_label = (device_label or norm_device_key).strip() or norm_device_key

    try:
        await websocket.send_text(json.dumps({
            "type": "enrollment_prompt",
            "prompts": ENROLLMENT_PROMPTS,
            "min_seconds": ENROLLMENT_MIN_SECS,
        }))
    except Exception:
        logger.warning("[ENROLLMENT] Failed to send prompt for user=%s", user_id)
        return

    session = EnrollmentSession(min_total_secs=ENROLLMENT_MIN_SECS)
    current_clip = bytearray()

    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=60.0)
            except asyncio.TimeoutError:
                logger.info("[ENROLLMENT] Timed out waiting for user=%s", user_id)
                try:
                    await websocket.send_text(json.dumps({
                        "type": "enrollment_failed",
                        "reason": "timeout",
                    }))
                except Exception:
                    pass
                return

            if message.get("type") == "websocket.disconnect":
                logger.info("[ENROLLMENT] Client disconnected before done (user=%s)", user_id)
                return

            if "bytes" in message and message["bytes"]:
                current_clip.extend(message["bytes"])
                continue

            text = message.get("text")
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                continue
            ptype = payload.get("type")

            if ptype == "clip_end":
                if current_clip:
                    session.add_chunk(bytes(current_clip))
                    current_clip = bytearray()
                try:
                    await websocket.send_text(json.dumps({
                        "type": "clip_accepted",
                        "total_seconds": session.total_seconds(),
                        "ready": session.is_ready(),
                    }))
                except Exception:
                    return

            elif ptype == "done":
                if current_clip:
                    session.add_chunk(bytes(current_clip))
                try:
                    embeddings = session.finalize_topk()
                except ValueError as e:
                    logger.info("[ENROLLMENT] Finalize failed for %s: %s", user_id, e)
                    try:
                        await websocket.send_text(json.dumps({
                            "type": "enrollment_failed",
                            "reason": str(e),
                        }))
                    except Exception:
                        pass
                    return

                try:
                    db = get_db()
                    fp_id = UserRepository(db).upsert_voice_fingerprint(
                        user_id=user_id,
                        device_key=norm_device_key,
                        device_label=norm_device_label,
                        embeddings=embeddings,
                        threshold=DEFAULT_THRESHOLD,
                    )
                except Exception:
                    logger.exception("[ENROLLMENT] Persist failed for %s", user_id)
                    try:
                        await websocket.send_text(json.dumps({
                            "type": "enrollment_failed",
                            "reason": "persist_failed",
                        }))
                    except Exception:
                        pass
                    return

                try:
                    await websocket.send_text(json.dumps({
                        "type": "enrollment_complete",
                        "fingerprint_id": fp_id,
                        "device_key": norm_device_key,
                        "device_label": norm_device_label,
                    }))
                except Exception:
                    pass
                logger.info(
                    "[ENROLLMENT] user=%s enrolled fingerprint=%s "
                    "device_key=%s (%.1fs audio)",
                    user_id, fp_id, norm_device_key, session.total_seconds(),
                )
                return

    except WebSocketDisconnect:
        logger.info("[ENROLLMENT] WebSocketDisconnect (user=%s)", user_id)
    except Exception:
        logger.exception("[ENROLLMENT] Unexpected error (user=%s)", user_id)


async def _run_audio_loop(websocket: WebSocket, entry: SessionEntry) -> bool:
    """Run the WS receive loop.

    Returns True if the client sent an explicit end message (finalize).
    Returns False on any other exit path (disconnect, exception, etc.)
    so the caller hibernates rather than finalizes.
    """
    pipeline = entry.pipeline
    shared_flags = entry.context.get("shared_flags", {})
    explicit_end = False
    audio_chunk_count = 0

    try:
        while True:
            # If an auto-end path set the session_ended flag, it also set
            # explicit_end=True so the caller will finalize.
            if shared_flags.get("session_ended"):
                explicit_end = shared_flags.get("explicit_end", True)
                break

            try:
                message = await asyncio.wait_for(
                    websocket.receive(), timeout=1.0,
                )
            except asyncio.TimeoutError:
                continue

            if message["type"] == "websocket.disconnect":
                logger.info("[WS] Client disconnected (loop exit, no explicit end)")
                break

            if "bytes" in message and message["bytes"]:
                raw = message["bytes"]
                audio_chunk_count += 1
                # Log audio characteristics (sampled)
                if audio_chunk_count <= 3 or audio_chunk_count % 100 == 0:
                    import struct
                    max_val = 0
                    if len(raw) >= 2:
                        samples = struct.unpack(f'<{len(raw)//2}h', raw)
                        max_val = max(abs(s) for s in samples) if samples else 0
                    is_silence = max_val < 10
                    tag = "SILENCE" if is_silence else "AUDIO"
                    logger.info(
                        "[WS-AUDIO] chunk #%d [%s] %d bytes, max=%d",
                        audio_chunk_count, tag, len(raw), max_val,
                    )
                await pipeline.send_audio(raw)

            elif "text" in message and message["text"]:
                try:
                    ctrl = json.loads(message["text"])
                except json.JSONDecodeError:
                    continue
                ctrl_type = ctrl.get("type")
                if ctrl_type in ("end", "end_conversation"):
                    logger.info(
                        "[WS] Client requested explicit end (type=%s)",
                        ctrl_type,
                    )
                    explicit_end = True
                    break

                if ctrl_type == "user_interrupted":
                    # Client-side barge-in: Flutter detected user speaking
                    # during AI playback and stopped the audio. The client
                    # tells us how many ms of audio the user actually heard.
                    audio_played_ms = ctrl.get("audio_played_ms", 0)
                    logger.info(
                        "[WS] Client barge-in: user_interrupted, audio_played_ms=%d",
                        audio_played_ms,
                    )
                    # Force the barge-in component to reset its playback tracking
                    if pipeline and hasattr(pipeline, '_barge_in') and pipeline._barge_in:
                        pipeline._barge_in.force_stop()
                    # Stop TTS if still generating
                    if pipeline:
                        try:
                            from calorify.voice.pipeline.core.events import BargeInEvent
                            await pipeline.bus.publish(BargeInEvent(
                                interrupted_text=f"[client barge-in at {audio_played_ms}ms]",
                            ))
                        except Exception:
                            logger.debug("[WS] Failed to publish BargeInEvent for client barge-in")

    except WebSocketDisconnect:
        logger.info("[WS] WebSocketDisconnect raised during loop")
    except Exception:
        logger.exception("[WS] Audio loop error")

    return explicit_end


async def _post_loop_transition(
    entry: SessionEntry,
    registry,
    explicit_end: bool,
) -> None:
    """Decide whether to finalize or hibernate after the audio loop exits."""
    # Keep entry.workout_engine in sync with the holder (engine is started
    # lazily after pipeline is already running).
    refresh = entry.context.get("refresh_engine_ref")
    if callable(refresh):
        try:
            refresh()
        except Exception:
            pass

    if explicit_end:
        logger.info(
            "[WS] Explicit end for %s — finalizing immediately",
            entry.conversation_id,
        )
        await registry.finalize_explicit(entry.conversation_id)
    else:
        logger.info(
            "[WS] Implicit disconnect for %s — hibernating (grace=%ds)",
            entry.conversation_id,
            DEFAULT_GRACE_SECONDS,
        )
        hibernated = await registry.hibernate(entry.conversation_id)
        if not hibernated:
            # Race: already finalized / finalizing elsewhere. Safe to drop.
            logger.info(
                "[WS] Hibernate skipped for %s (already finalized)",
                entry.conversation_id,
            )


@app.get("/sessions")
async def list_sessions():
    """Diagnostic endpoint — list hibernated/active sessions in the registry."""
    registry = get_registry()
    return {"sessions": await registry.snapshot()}


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Voice WebSocket Test Server")
    parser.add_argument("--port", type=int, default=8001, help="Server port (default: 8001)")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    args = parser.parse_args()

    print(f"\n{'=' * 60}")
    print(f"  CALORIFY VOICE TEST SERVER")
    print(f"  Listening on {args.host}:{args.port}")
    print(f"")
    print(f"  Endpoints:")
    print(f"    WebSocket: ws://<your-ip>:{args.port}/ws/workout-test")
    print(f"    Seed:      POST http://<your-ip>:{args.port}/workout-test/seed")
    print(f"    Routines:  GET  http://<your-ip>:{args.port}/workout-test/routines")
    print(f"    Health:    GET  http://<your-ip>:{args.port}/health")
    print(f"{'=' * 60}\n")

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
