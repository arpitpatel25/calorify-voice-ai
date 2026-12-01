"""
Voice Terminal App — local voice testing for the calorify voice pipeline.

Connects your microphone and speaker to the full production pipeline
(STT → Turn Detection → LLM → TTS) running locally against a real MongoDB.

Usage:
    cd calorify_ai/
    STAGE=dev ./venv/bin/python -m calorify.voice.tests.interactive.terminal_app

    Options:
        --mode standard|workout|onboarding  (default: standard)
        --seed                              Seed the test user before starting
        --user-id USER_ID                   Override test user ID
        --stt elevenlabs|cartesia           STT provider (default: elevenlabs)
        --time "2026-03-10T08:00:00"        Simulate a specific time of day

Requirements:
    pip install pyaudio python-dotenv
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from typing import Optional

# ---------------------------------------------------------------------------
# Bootstrap: load env vars before any calorify imports
# ---------------------------------------------------------------------------

def _bootstrap_env():
    """Load .env.dev and set required env vars."""
    from dotenv import load_dotenv

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../.."))

    # Try .env.dev first, fall back to .env
    for env_name in [".env.dev", ".env"]:
        env_file = os.path.join(project_root, env_name)
        if os.path.exists(env_file):
            load_dotenv(env_file, override=True)
            print(f"Loaded env from {env_file}")
            break
    else:
        print(f"WARNING: No .env.dev or .env found in {project_root}, relying on existing env vars")

    # Set STAGE if not set
    os.environ.setdefault("STAGE", "dev")

    # Ensure GROQ_API_KEY is set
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
from calorify.app.conversation.schema import ConversationMode, WorkoutEndTrigger
from calorify.core.database import get_db
from calorify.voice.pipeline.core.events import (
    EventType,
    LLMCompleteEvent,
    TurnCompleteEvent,
)
from calorify.voice.session_factory import build_session, create_workout_engine
from calorify.voice.tests.interactive.audio_adapter import AudioAdapter
from calorify.voice.tests.interactive.seed_triathlete import (
    TEST_USER_ID,
    seed_triathlete,
)
from calorify.voice.tests.interactive.session_recorder import SessionRecorder

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)

# Quiet down noisy loggers
for noisy in ["httpx", "httpcore", "websockets", "urllib3", "pymongo"]:
    logging.getLogger(noisy).setLevel(logging.WARNING)

logger = logging.getLogger("terminal_app")


# ---------------------------------------------------------------------------
# Transcript display
# ---------------------------------------------------------------------------

class TranscriptDisplay:
    """Prints transcript turns to the terminal in real-time."""

    def __init__(self, event_bus):
        self._bus = event_bus
        self._turn_count = 0

    async def start(self):
        self._bus.subscribe(EventType.TURN_COMPLETE, self._on_user_speech)
        self._bus.subscribe(EventType.LLM_COMPLETE, self._on_ai_response)

    async def stop(self):
        self._bus.unsubscribe(EventType.TURN_COMPLETE, self._on_user_speech)
        self._bus.unsubscribe(EventType.LLM_COMPLETE, self._on_ai_response)

    async def _on_user_speech(self, event: TurnCompleteEvent):
        if event.text:
            self._turn_count += 1
            print(f"\n  \033[96mYou:\033[0m {event.text}")

    async def _on_ai_response(self, event: LLMCompleteEvent):
        if event.text:
            print(f"  \033[93mAI:\033[0m {event.text}")
            if event.tool_calls:
                for tc in event.tool_calls:
                    name = tc.get("function", {}).get("name", "?")
                    print(f"      \033[90m[tool: {name}]\033[0m")


# ---------------------------------------------------------------------------
# Context display
# ---------------------------------------------------------------------------

def _print_pre_conversation_context(pre_ctx, user_context, questions, opener):
    """Print detailed pre-conversation context for debugging."""
    print("\n" + "=" * 60)
    print("  PRE-CONVERSATION CONTEXT")
    print("=" * 60)

    # User context
    print(f"\n  \033[1mUser:\033[0m {user_context.name or '(unknown)'}")
    if user_context.tone_preference:
        print(f"  Tone: {user_context.tone_preference}")
    if user_context.topics_to_avoid:
        print(f"  Avoid: {', '.join(user_context.topics_to_avoid)}")

    # Raw intents (Phase 4 output — before LLM formatting)
    raw_intents = getattr(pre_ctx, "raw_intents", []) if pre_ctx else []
    if raw_intents:
        print(f"\n  \033[1mRaw Question Intents ({len(raw_intents)}):\033[0m")
        for i, intent in enumerate(raw_intents):
            src = intent.source.value if hasattr(intent.source, "value") else intent.source
            tier = intent.priority_tier.name if hasattr(intent.priority_tier, "name") else intent.priority_tier
            framing = intent.framing.value if hasattr(intent.framing, "value") else intent.framing
            print(f"    {i+1}. [{intent.module}] {intent.data_needed}")
            print(f"       \033[90msource={src}  priority={tier}  framing={framing}\033[0m")
            print(f"       \033[90mreason: {intent.reason}\033[0m")
            if intent.memory_hint:
                print(f"       \033[90mmemory_hint: {intent.memory_hint}\033[0m")
    else:
        print("\n  \033[1mRaw Question Intents:\033[0m None")

    # LLM-generated questions (Phase 5 output)
    if questions:
        print(f"\n  \033[1mFormatted Questions ({len(questions)}):\033[0m")
        for i, q in enumerate(questions):
            module = q.get("related_module", "?")
            priority = q.get("priority", "?")
            hint = q.get("memory_hint", "")
            print(f"    {i+1}. [{module}] (P{priority}) {q['question_text']}")
            if hint:
                print(f"       \033[90mhint: {hint}\033[0m")
    else:
        print("\n  \033[1mFormatted Questions:\033[0m None generated")

    # Opener
    if opener:
        print(f"\n  \033[1mConversation opener:\033[0m")
        print(f"    \"{opener}\"")

    # Raw context details (if available)
    if pre_ctx:
        if hasattr(pre_ctx, "on_the_fly_insights") and pre_ctx.on_the_fly_insights:
            print(f"\n  \033[1mOn-the-fly insights:\033[0m")
            for insight in pre_ctx.on_the_fly_insights:
                print(f"    - {insight}")

        if hasattr(pre_ctx, "active_patterns") and pre_ctx.active_patterns:
            print(f"\n  \033[1mActive patterns ({len(pre_ctx.active_patterns)}):\033[0m")
            for p in pre_ctx.active_patterns:
                name = p.get("pattern_name", p) if isinstance(p, dict) else str(p)
                print(f"    - {name}")

    print("=" * 60)


# ---------------------------------------------------------------------------
# Main session runner
# ---------------------------------------------------------------------------

async def run_session(
    mode_str: str = "standard",
    user_id: str = TEST_USER_ID,
    do_seed: bool = False,
    stt_provider: str = "elevenlabs",
    fake_time: Optional[str] = None,
    workout_mode: str = "ambient",
    routine_name: Optional[str] = None,
    record: bool = False,
) -> None:
    """Run an interactive voice session."""

    # Install time override if requested (MUST be done before pre-conversation)
    simulated_utc = None
    if fake_time:
        from calorify.voice.tests.interactive.time_override import install_time_override
        simulated_utc = install_time_override(fake_time, timezone="Asia/Kolkata")

    db = get_db()
    logger.info("Connected to MongoDB: %s", db.name)

    # Optionally seed test user
    if do_seed:
        print("\n--- Seeding triathlete test user ---")
        seed_triathlete(db, reset=True, reference_time=simulated_utc)
        print("-----------------------------------\n")

    mode = ConversationMode(mode_str)

    # ------------------------------------------------------------------
    # Build session + pipeline via session_factory (same as prod)
    # ------------------------------------------------------------------
    print(f"\nStarting {mode.value} session for user: {user_id}")
    print("Running pre-conversation phase...")

    session_ended = False

    async def _on_auto_end():
        nonlocal session_ended
        session_ended = True

    from calorify.core.config import settings as _settings
    setup = await build_session(
        db=db, user_id=user_id, mode=mode,
        stt_provider=stt_provider,
        routine_name=routine_name, workout_mode=workout_mode,
        on_auto_end=_on_auto_end,
        speaker_gate_enabled=_settings.VOICE_SPEAKER_GATE_ENABLED,
    )

    session = setup.session
    pipeline = setup.pipeline
    conversation_id = setup.conversation_id
    conversation_opener = setup.conversation_opener
    routine = setup.routine

    # Terminal-only: print pre-conversation debug info
    _print_pre_conversation_context(
        pre_ctx=None,
        user_context=session.user_context,
        questions=setup.pre_conversation_questions,
        opener=conversation_opener,
    )

    # Terminal-only: print routine details if loaded
    if routine:
        print(f"\n  Routine: {routine.name}")
        print(f"  Blocks: {len(routine.blocks)}, Steps: {routine.total_steps}")
        for block in routine.blocks:
            print(f"    [{block.name}]")
            for step in block.steps:
                parts = [step.exercise_name]
                if step.sets:
                    parts.append(f"{step.sets} sets")
                if step.reps:
                    parts.append(f"{step.reps} reps")
                if step.weight:
                    parts.append(step.weight)
                if step.distance:
                    parts.append(step.distance)
                if step.duration:
                    parts.append(step.duration)
                print(f"      - {', '.join(parts)}")

    # ------------------------------------------------------------------
    # Workout Engine setup (uses session_factory)
    # ------------------------------------------------------------------
    workout_engine = None
    _engine_starting = False  # guard against concurrent starts

    async def _start_workout_engine():
        nonlocal workout_engine, _engine_starting
        if workout_engine is not None or _engine_starting:
            return
        _engine_starting = True
        workout_engine = await create_workout_engine(
            pipeline=pipeline, session=session,
            db=db, user_id=user_id,
            conversation_id=conversation_id,
            routine=routine, routine_id=setup.routine_id,
            on_auto_end=_on_auto_end,
        )
        print("\n  [WorkoutEngine started]\n")

    # Wire phase transition callback
    def _on_prompt_refresh(new_prompt, new_tools):
        if mode == ConversationMode.WORKOUT and session.workout_state:
            from calorify.app.conversation.schema import WorkoutPhase
            if session.workout_state.phase == WorkoutPhase.AMBIENT and workout_engine is None:
                # PRE_WORKOUT → AMBIENT: start WorkoutEngine
                asyncio.get_event_loop().create_task(_start_workout_engine())
                return
        # Standard path: just refresh prompts/tools
        pipeline.update_system_prompt(new_prompt)
        pipeline.update_tool_definitions(new_tools)
        logger.info("Pipeline prompt/tools refreshed after phase transition")

    session.set_prompt_refresh_callback(_on_prompt_refresh)

    # ------------------------------------------------------------------
    # Create audio adapter and transcript display
    # ------------------------------------------------------------------
    recorder: Optional[SessionRecorder] = None
    if record:
        recorder = SessionRecorder()

    audio_adapter = AudioAdapter(
        event_bus=pipeline.bus,
        send_audio_fn=pipeline.send_audio,
        recorder=recorder,
    )

    transcript_display = TranscriptDisplay(pipeline.bus)

    # ------------------------------------------------------------------
    # Start everything
    # ------------------------------------------------------------------
    print("\n" + "=" * 60)
    print("  VOICE SESSION ACTIVE")
    print("  Speak into your microphone. Press Ctrl+C to end.")
    print("=" * 60 + "\n")

    try:
        await pipeline.start()
        await audio_adapter.start()
        await transcript_display.start()

        if recorder:
            recorder.start()
            print("  Recording enabled — audio will be saved on exit.\n")

        # For workout mode with routine: start WorkoutEngine immediately
        # (skip pre-workout — the routine is already selected)
        if mode == ConversationMode.WORKOUT and routine:
            # Transition session to ambient phase
            session.transition_to_ambient()
            # WorkoutEngine will be started via _on_prompt_refresh callback
            # Wait a moment for the engine to start
            await asyncio.sleep(0.5)

            # WorkoutEngine speaks its own greeting, so skip the default
            if workout_engine is None:
                # Fallback if engine didn't start via callback
                await _start_workout_engine()
        else:
            # Standard/quick call: AI speaks opener
            greeting = conversation_opener or _get_greeting(mode)
            print(f"  \033[93mAI:\033[0m {greeting}")
            await pipeline.speak(greeting)
            session.add_transcript_entry("ai", greeting)

        # Keep running until Ctrl+C or auto-end
        while not session_ended:
            await asyncio.sleep(0.5)

    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\n\nSession interrupted by user.")
    except Exception:
        logger.exception("Session error")
    finally:
        print("\nCleaning up...")

        if recorder:
            recorder.stop()

        if workout_engine:
            await workout_engine.stop()

        await transcript_display.stop()
        await audio_adapter.stop()
        await pipeline.stop()

        # Save recording
        if recorder:
            from datetime import datetime as _dt

            timestamp = _dt.now().strftime("%Y%m%d_%H%M%S")
            rec_filename = f"session_recording_{mode_str}_{timestamp}.wav"
            recorder.save(rec_filename)

        # Remove time override if installed
        if fake_time:
            from calorify.voice.tests.interactive.time_override import remove_time_override
            remove_time_override()

        # Determine end trigger
        end_trigger = None
        if mode == ConversationMode.WORKOUT:
            if workout_engine and workout_engine.is_ending:
                end_trigger = WorkoutEndTrigger.VOICE_COMMAND
            elif session_ended:
                end_trigger = WorkoutEndTrigger.INACTIVITY
            else:
                end_trigger = WorkoutEndTrigger.VOICE_COMMAND

        await session.end(status="completed", end_trigger=end_trigger)

        # Print session summary
        transcript = session.get_transcript()
        duration = session.session_duration_minutes

        print("\n" + "=" * 60)
        print("  SESSION SUMMARY")
        print("=" * 60)
        print(f"  Conversation ID: {conversation_id}")
        print(f"  Mode: {mode.value}")
        print(f"  Duration: {duration:.1f} minutes")
        print(f"  Turns: {len(transcript)}")

        # Question tracking summary
        pending = session.question_tracking.pending
        covered = session.question_tracking.covered
        print(f"\n  \033[1mQuestion Tracking:\033[0m")
        print(f"    Covered: {len(covered)}")
        if covered:
            for q in covered:
                print(f"      - {q.get('question_text', q.get('intent_id', '?'))}")
        print(f"    Still pending: {len(pending)}")
        if pending:
            for q in pending:
                print(f"      - {q.get('question_text', q.get('intent_id', '?'))}")

        # Workout state summary — use engine's state if available (it may have been updated)
        ws = workout_engine.workout_state if workout_engine else session.workout_state
        if ws:
            print(f"\n  \033[1mWorkout State:\033[0m")
            print(f"    Phase: {ws.phase.value}")
            print(f"    Total exercises: {ws.total_exercises}")
            print(f"    Total entries: {ws.total_entries}")

            if ws.plans:
                print(f"    Plans:")
                for p in ws.plans:
                    print(f"      - {p.text}")

            if ws.all_exercises:
                print(f"\n  \033[1mExercises Logged:\033[0m")
                for ex in ws.all_exercises:
                    notes_str = f" — {ex.notes}" if ex.notes else ""
                    planned_str = " (unplanned)" if not ex.is_planned else ""
                    status_str = f" [{ex.status.value}]" if hasattr(ex.status, 'value') else ""
                    print(f"    {ex.name}{planned_str}{status_str}{notes_str} ({len(ex.entries)} entries)")
                    for idx, entry in enumerate(ex.entries):
                        parts = []
                        if entry.reps:
                            parts.append(f"{entry.reps} reps")
                        if entry.weight:
                            parts.append(f"@ {entry.weight}")
                        if entry.duration_seconds:
                            parts.append(f"{entry.duration_seconds}s")
                        if entry.distance:
                            parts.append(entry.distance)
                        if entry.pace:
                            parts.append(entry.pace)
                        if entry.heart_rate:
                            parts.append(f"HR {entry.heart_rate}")
                        if entry.power_watts:
                            parts.append(f"{entry.power_watts}W")
                        if entry.cadence:
                            parts.append(f"cad {entry.cadence}")
                        if entry.rpe:
                            parts.append(f"RPE {entry.rpe}")
                        if entry.detail:
                            parts.append(f'"{entry.detail}"')
                        entry_str = ", ".join(parts) if parts else "(empty)"
                        print(f"      [{idx + 1}] {entry_str}")
            else:
                print(f"    (no exercises logged)")

            if ws.tool_log:
                print(f"\n  \033[1mTool Log ({len(ws.tool_log)} calls):\033[0m")
                for tl in ws.tool_log:
                    status = "error" if tl.result.get("is_error") else "ok"
                    print(f"    {tl.tool_name} -> {status}")

        # Use engine history for workout mode (includes classification)
        display_transcript = (
            workout_engine.history if workout_engine
            else transcript
        )
        if display_transcript:
            print(f"\n  \033[1mTranscript ({len(display_transcript)} turns):\033[0m")
            for t in display_transcript:
                speaker = "You" if t.get("speaker") == "user" else "AI"
                text = t.get("text", "")[:120] + ("..." if len(t.get("text", "")) > 120 else "")
                cls = t.get("classification", "")
                cls_str = f" [{cls}]" if cls else ""
                print(f"    [{speaker}]{cls_str} {text}")

        print("=" * 60)


def _get_greeting(mode: ConversationMode) -> str:
    if mode == ConversationMode.WORKOUT:
        return "Hey! Ready when you are. Let me know what you're working on today."
    elif mode == ConversationMode.ONBOARDING:
        return "Hey there! Welcome. I'd love to learn a bit about you so I can help you better."
    else:
        return "Hey! How's it going? What's been happening today?"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Voice Terminal App — local pipeline testing")
    parser.add_argument("--mode", choices=["standard", "workout", "onboarding"], default="standard", help="Conversation mode")
    parser.add_argument("--seed", action="store_true", help="Seed triathlete test user before starting")
    parser.add_argument("--user-id", default=TEST_USER_ID, help="User ID to use")
    parser.add_argument("--stt", choices=["cartesia", "deepgram", "elevenlabs"], default="elevenlabs", help="STT provider (default: elevenlabs)")
    parser.add_argument("--time", dest="fake_time", default=None, help="Simulate time of day, e.g. '2026-03-10T08:00:00' (timezone: Asia/Kolkata)")
    parser.add_argument("--workout-mode", choices=["ambient", "assist"], default="ambient", help="Workout mode (default: ambient). Only relevant when --mode workout.")
    parser.add_argument("--routine-name", default=None, help="Name of routine to load for assist mode (e.g. 'Push Day A')")
    parser.add_argument("--record", action="store_true", help="Record session audio to a WAV file (stereo: left=you, right=AI)")
    args = parser.parse_args()

    try:
        asyncio.run(run_session(
            mode_str=args.mode,
            user_id=args.user_id,
            do_seed=args.seed,
            stt_provider=args.stt,
            fake_time=args.fake_time,
            workout_mode=args.workout_mode,
            routine_name=args.routine_name,
            record=args.record,
        ))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
