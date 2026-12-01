"""
Voice Session Manager — holds in-memory state for a live voice session.

One instance per active WebSocket connection. Manages:
- Conversation document lifecycle (via ConversationService)
- WorkoutState in-memory tracking + periodic DB flush
- Transcript accumulation
- Question tracking (Layer 6 of system prompt)
- System prompt rebuilding per-turn
- Tool executor wiring

This is the "glue" between the voice pipeline components and the
business logic (tools, prompts, schemas).
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo.database import Database

from calorify.app.conversation.schema import (
    BlockStatus,
    ConversationMode,
    LiveBlock,
    LiveExercise,
    WorkoutEndTrigger,
    WorkoutMode,
    WorkoutPhase,
    WorkoutState,
)
from calorify.app.conversation.service import ConversationService
from calorify.app.routine.schema import Routine, RoutineStep
from calorify.app.routine.service import RoutineService
from calorify.voice.prompt_builder import (
    QuestionTrackingState,
    UserContext,
    build_system_prompt,
)
from calorify.voice.tools.executor import ToolExecutor, get_allowed_tools

logger = logging.getLogger(__name__)

# Flush workout state to DB every N seconds
FLUSH_INTERVAL_SECONDS = 60


class VoiceSession:
    """In-memory state for a live voice session."""

    def __init__(
        self,
        *,
        db: Database,
        user_id: str,
        mode: ConversationMode,
        user_context: Optional[UserContext] = None,
        pre_conversation_questions: Optional[list[dict[str, Any]]] = None,
        training_type_hint: Optional[str] = None,
        user_timezone: Optional[str] = None,
        routine_id: Optional[str] = None,
    ) -> None:
        self.db = db
        self.user_id = user_id
        self.mode = mode
        self.user_context = user_context or UserContext(name="")
        self.user_timezone = user_timezone

        # Conversation service for DB operations
        self._conv_service = ConversationService(db)
        self.conversation_id: Optional[str] = None
        self._sqs_enqueued: bool = False

        # Workout state (only for workout mode)
        self.workout_state: Optional[WorkoutState] = None
        if mode == ConversationMode.WORKOUT:
            self.workout_state = WorkoutState(
                phase=WorkoutPhase.PRE_WORKOUT,
                training_type_hint=training_type_hint,
            )

            # Assist mode — load routine and hydrate blocks
            if routine_id is not None:
                self._hydrate_routine(routine_id)

        # Tool executor
        phase = self.workout_state.phase if self.workout_state else None
        self.tool_executor = ToolExecutor(
            db=db,
            user_id=user_id,
            mode=mode,
            phase=phase,
            workout_state=self.workout_state,
            on_phase_transition=self._handle_phase_transition,
        )

        # Callback for pipeline to refresh prompt/tools after phase transition
        self._on_prompt_refresh: Optional[Any] = None

        # Question tracking — each entry is a dict with intent_id, question_text, memory_hint
        self.question_tracking = QuestionTrackingState(
            pending=[
                {
                    "intent_id": q.get("intent_id", f"q_{i}"),
                    "question_text": q.get("question_text", ""),
                    "memory_hint": q.get("memory_hint") or q.get("follow_up_on"),
                }
                for i, q in enumerate(pre_conversation_questions or [])
            ],
            covered=[],
        )

        # Transcript
        self._transcript: list[dict[str, Any]] = []
        self._sequence_number = 0

        # Session timing
        self._session_start = time.time()
        self._last_flush = time.time()
        self._flush_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    def start(self, pre_conversation_snapshot: Optional[Any] = None) -> str:
        """Create the conversation document and return conversation_id."""
        self.conversation_id = self._conv_service.start_session(
            user_id=self.user_id,
            mode=self.mode,
            user_timezone=self.user_timezone,
            pre_conversation_context=pre_conversation_snapshot,
            training_type_hint=(
                self.workout_state.training_type_hint if self.workout_state else None
            ),
        )
        # Start periodic flush for workout mode
        if self.mode == ConversationMode.WORKOUT:
            self._flush_task = asyncio.get_event_loop().create_task(
                self._periodic_flush()
            )
        return self.conversation_id

    async def end(
        self,
        status: str = "completed",
        end_trigger: Optional[WorkoutEndTrigger] = None,
    ) -> None:
        """Finalize the session — flush state, update DB, stop flush loop."""
        if self._flush_task:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass

        if self.workout_state and end_trigger:
            self.workout_state.end_trigger = end_trigger

        if self.conversation_id:
            metrics = {
                "user_messages_count": sum(
                    1 for t in self._transcript if t["speaker"] == "user"
                ),
                "ai_messages_count": sum(
                    1 for t in self._transcript if t["speaker"] == "ai"
                ),
                "questions_asked": len(self.question_tracking.covered),
            }
            self._conv_service.end_session(
                self.conversation_id,
                status=status,
                metrics=metrics,
                workout_state=self.workout_state,
            )

        # Set processing_status=pending and enqueue to SQS
        if self.conversation_id and status == "completed":
            # Mark as pending processing
            try:
                from bson import ObjectId
                self._db["Conversation"].update_one(
                    {"_id": ObjectId(self.conversation_id)},
                    {"$set": {"processing_status": "pending"}},
                )
            except Exception:
                pass

            # Enqueue to SQS (Lambda picks it up for background processing)
            try:
                from calorify.core.queue import SQSClient
                queue = SQSClient()
                queue.send_event_job(
                    user_id=self.user_id,
                    payload={
                        "conversation_id": str(self.conversation_id),
                        "user_id": self.user_id,
                    },
                )
                self._sqs_enqueued = True
                logger.info(
                    "Enqueued post-conversation processing for %s",
                    self.conversation_id,
                )
            except Exception:
                self._sqs_enqueued = False
                logger.info(
                    "SQS enqueue skipped for %s (queue not configured, "
                    "ws_server will run inline)",
                    self.conversation_id,
                )

        logger.info(
            "Session %s ended with status=%s", self.conversation_id, status
        )

    # ------------------------------------------------------------------
    # Transcript
    # ------------------------------------------------------------------

    def add_transcript_entry(
        self,
        speaker: str,
        text: str,
        duration_seconds: Optional[float] = None,
    ) -> None:
        """Append a transcript turn and persist to DB."""
        self._sequence_number += 1
        entry = {
            "speaker": speaker,
            "text": text,
            "sequence_number": self._sequence_number,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if duration_seconds is not None:
            entry["duration_seconds"] = duration_seconds
        self._transcript.append(entry)

        # Persist to DB
        if self.conversation_id:
            self._conv_service.append_speech_chunk(
                self.conversation_id,
                speaker=speaker,
                text=text,
                sequence_number=self._sequence_number,
                duration_seconds=duration_seconds,
            )

    def get_transcript(self) -> list[dict[str, Any]]:
        return list(self._transcript)

    # ------------------------------------------------------------------
    # System prompt
    # ------------------------------------------------------------------

    def build_system_prompt(self) -> str:
        """Rebuild the full system prompt for the current turn.

        Called before each LLM call to inject fresh workout state,
        question tracking, and user context.
        """
        return build_system_prompt(
            mode=self.mode,
            phase=self.workout_state.phase if self.workout_state else None,
            user_context=self.user_context,
            workout_state=self.workout_state,
            question_tracking=self.question_tracking,
        )

    def get_tool_definitions(self) -> Optional[list[dict[str, Any]]]:
        """Return tool definitions for the current mode/phase.

        Returns None if no tools are available (e.g. pre_workout, ending, onboarding).
        """
        allowed = get_allowed_tools(
            self.mode,
            self.workout_state.phase if self.workout_state else None,
        )
        if not allowed:
            return None
        return self._build_tool_schemas(allowed)

    # ------------------------------------------------------------------
    # Workout phase transitions
    # ------------------------------------------------------------------

    def _handle_phase_transition(self, target_phase: WorkoutPhase) -> None:
        """Callback for tool executor to trigger phase transitions."""
        if target_phase == WorkoutPhase.AMBIENT:
            self.transition_to_ambient()
        elif target_phase == WorkoutPhase.ENDING:
            self.transition_to_ending()

    def set_prompt_refresh_callback(self, callback) -> None:
        """Set callback for pipeline to refresh prompt/tools after phase transitions."""
        self._on_prompt_refresh = callback

    def transition_to_ambient(self) -> None:
        """Transition workout from pre_workout to ambient phase."""
        if not self.workout_state:
            return
        self.workout_state.phase = WorkoutPhase.AMBIENT
        self.tool_executor.update_phase(WorkoutPhase.AMBIENT)
        # Clear question tracking — ambient mode has no question list
        self.question_tracking = QuestionTrackingState(pending=[], covered=[])
        if self.conversation_id:
            self._conv_service.transition_workout_phase(
                self.conversation_id, WorkoutPhase.AMBIENT
            )
        logger.info("Session %s transitioned to AMBIENT", self.conversation_id)
        self._notify_prompt_refresh()

    def transition_to_ending(self) -> None:
        """Transition workout to ending phase."""
        if not self.workout_state:
            return
        self.workout_state.phase = WorkoutPhase.ENDING
        self.tool_executor.update_phase(WorkoutPhase.ENDING)
        if self.conversation_id:
            self._conv_service.transition_workout_phase(
                self.conversation_id, WorkoutPhase.ENDING
            )
        logger.info("Session %s transitioned to ENDING", self.conversation_id)
        self._notify_prompt_refresh()

    def _notify_prompt_refresh(self) -> None:
        """Notify pipeline to refresh system prompt and tool definitions."""
        if self._on_prompt_refresh:
            new_prompt = self.build_system_prompt()
            new_tools = self.get_tool_definitions()
            self._on_prompt_refresh(new_prompt, new_tools)

    # ------------------------------------------------------------------
    # Periodic flush
    # ------------------------------------------------------------------

    async def _periodic_flush(self) -> None:
        """Periodically flush WorkoutState to DB."""
        while True:
            try:
                await asyncio.sleep(FLUSH_INTERVAL_SECONDS)
                self._flush_workout_state()
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Periodic flush error")

    def _flush_workout_state(self) -> None:
        if self.conversation_id and self.workout_state:
            self._conv_service.flush_workout_state(
                self.conversation_id, self.workout_state
            )
            self._last_flush = time.time()

    # ------------------------------------------------------------------
    # Session info
    # ------------------------------------------------------------------

    @property
    def session_duration_seconds(self) -> float:
        return time.time() - self._session_start

    @property
    def session_duration_minutes(self) -> float:
        return self.session_duration_seconds / 60.0

    # ------------------------------------------------------------------
    # Routine hydration (assist mode)
    # ------------------------------------------------------------------

    def _hydrate_routine(self, routine_id: str) -> None:
        """Load a routine from DB and hydrate WorkoutState blocks for assist mode."""
        routine_service = RoutineService(self.db)
        routine = routine_service.get_routine(routine_id)

        self.workout_state.workout_mode = WorkoutMode.ASSIST
        self.workout_state.routine_id = routine_id

        # Clear the default ambient block created by model_post_init
        self.workout_state.blocks.clear()

        # Hydrate routine blocks into LiveBlocks with LiveExercises
        for block in routine.blocks:
            live_block = LiveBlock(name=block.name, status=BlockStatus.PENDING)
            for step in block.steps:
                live_ex = LiveExercise(
                    name=step.exercise_name,
                    routine_step_id=step.step_id,
                    is_planned=True,
                    skipped=False,
                    superset_group=step.superset_group,
                    target_description=self._format_step_target(step),
                )
                live_block.exercises.append(live_ex)
            self.workout_state.blocks.append(live_block)

        # Set the first block to IN_PROGRESS
        if self.workout_state.blocks:
            self.workout_state.blocks[0].status = BlockStatus.IN_PROGRESS

        logger.info(
            "Hydrated routine '%s' (%s) into workout state: %d blocks, %d exercises",
            routine.name,
            routine_id,
            len(self.workout_state.blocks),
            len(self.workout_state.all_exercises),
        )

    @staticmethod
    def _format_step_target(step: RoutineStep) -> str:
        """Build a human-readable target string from a routine step."""
        parts: list[str] = []
        if step.sets:
            reps_str = f" of {step.reps}" if step.reps else ""
            parts.append(f"{step.sets} sets{reps_str}")
        elif step.reps:
            parts.append(f"{step.reps} reps")
        if step.weight:
            parts.append(f"at {step.weight}")
        if step.distance:
            parts.append(step.distance)
        if step.duration:
            parts.append(step.duration)
        if step.pace:
            parts.append(f"pace {step.pace}")
        if step.rest_between_sets:
            parts.append(f"rest {step.rest_between_sets}")
        return ", ".join(parts) if parts else ""

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_tool_schemas(allowed_tools: frozenset[str]) -> list[dict[str, Any]]:
        """Build OpenAI-compatible tool definitions for allowed tools.

        These are the JSON schemas the LLM uses for function calling.
        """
        schemas: list[dict[str, Any]] = []

        tool_schemas: dict[str, dict[str, Any]] = {
            # Standard tools
            "fetch_memory": {
                "name": "fetch_memory",
                "description": "Fetch a user's memory document for a specific health module.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "module": {
                            "type": "string",
                            "description": "Module name (e.g. nutrition, sleep, training, etc.)",
                        },
                    },
                    "required": ["module"],
                },
            },
            "query_recent_events": {
                "name": "query_recent_events",
                "description": "Query recent events from one or more collections.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "collections": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Collection names to query.",
                        },
                        "days_back": {
                            "type": "integer",
                            "description": "How many days back to look (max 14).",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Max results to return (max 50).",
                        },
                    },
                    "required": ["collections"],
                },
            },
            "calculate_average": {
                "name": "calculate_average",
                "description": "Calculate average, min, max, count for a numeric field.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "collection": {"type": "string"},
                        "field": {"type": "string"},
                        "days_back": {"type": "integer", "description": "Max 30."},
                    },
                    "required": ["collection", "field"],
                },
            },
            "compare_periods": {
                "name": "compare_periods",
                "description": "Compare averages of a field between two time periods.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "collection": {"type": "string"},
                        "field": {"type": "string"},
                        "period_1": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "days_back_start": {"type": "integer"},
                                "days_back_end": {"type": "integer"},
                            },
                            "required": ["days_back_start", "days_back_end"],
                        },
                        "period_2": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string"},
                                "days_back_start": {"type": "integer"},
                                "days_back_end": {"type": "integer"},
                            },
                            "required": ["days_back_start", "days_back_end"],
                        },
                    },
                    "required": ["collection", "field", "period_1", "period_2"],
                },
            },
            "find_correlation": {
                "name": "find_correlation",
                "description": "Find correlation between two metrics over time.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "metric_a": {
                            "type": "object",
                            "properties": {
                                "collection": {"type": "string"},
                                "field": {"type": "string"},
                            },
                            "required": ["collection", "field"],
                        },
                        "metric_b": {
                            "type": "object",
                            "properties": {
                                "collection": {"type": "string"},
                                "field": {"type": "string"},
                            },
                            "required": ["collection", "field"],
                        },
                        "days_back": {"type": "integer"},
                    },
                    "required": ["metric_a", "metric_b"],
                },
            },
            # Workout tools
            "log_exercise_start": {
                "name": "log_exercise_start",
                "description": "Start tracking a new exercise.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "exercise": {
                            "type": "string",
                            "description": "Exercise name as stated by user.",
                        },
                    },
                    "required": ["exercise"],
                },
            },
            "log_entry": {
                "name": "log_entry",
                "description": (
                    "Log a set, interval, lap, or round for the current exercise. "
                    "Include everything the user said in the detail field: reps, weight, "
                    "distance, time, RPE, effort level, number of sets — all in one string."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "detail": {
                            "type": "string",
                            "description": "Exactly what the user said (e.g. '10 reps at 60kg', '3 sets of 8 at 80kg RPE 7', '400m in 3:20').",
                        },
                    },
                    "required": ["detail"],
                },
            },
            "correct_entry": {
                "name": "correct_entry",
                "description": "Correct the most recent entry or exercise name.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "field": {
                            "type": "string",
                            "enum": ["detail", "rpe", "exercise_name"],
                        },
                        "new_value": {
                            "type": "string",
                            "description": "The corrected value.",
                        },
                    },
                    "required": ["field", "new_value"],
                },
            },
            "start_timer": {
                "name": "start_timer",
                "description": "Start a countdown rest timer.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "seconds": {
                            "type": "integer",
                            "description": "Timer duration in seconds (max 600).",
                        },
                    },
                    "required": ["seconds"],
                },
            },
            "recall_session": {
                "name": "recall_session",
                "description": "Get a formatted summary of the current workout session.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "include_plan": {
                            "type": "boolean",
                            "description": "Include user's stated plan for comparison.",
                        },
                    },
                },
            },
            "store_plan": {
                "name": "store_plan",
                "description": "Store the user's stated workout plan.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "plan_text": {
                            "type": "string",
                            "description": "The workout plan as described by user.",
                        },
                    },
                    "required": ["plan_text"],
                },
            },
        }

        for tool_name in allowed_tools:
            if tool_name in tool_schemas:
                schemas.append(
                    {
                        "type": "function",
                        "function": tool_schemas[tool_name],
                    }
                )

        return schemas if schemas else None
