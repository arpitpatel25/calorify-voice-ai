"""Text-based Workout Engine — simplified alternative to tool-calling engine.

Instead of maintaining a complex WorkoutState with tool-calling mutations,
this engine keeps two text summaries that the LLM updates on each turn:
1. workout_state_text — current state of the workout (exercises, sets, reps)
2. conversation_summary — chronological summary of what happened

The classifier routes utterances (SILENT_LOG, NEEDS_LLM, IGNORE).
Service actions (timer, stopwatch) are LLM-routed: the text LLM decides
when to trigger them and the engine executes deterministically.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from calorify.app.conversation.schema import (
    ActivityTimerState,
    WorkoutEndTrigger,
    WorkoutMode,
    WorkoutPhase,
    WorkoutState,
)
from calorify.app.routine.schema import Routine
from calorify.voice.llm.base import BaseLLMProvider, LLMProviderError
from calorify.voice.pipeline.core.event_bus import EventBus
from calorify.voice.pipeline.core.events import (
    ActivityTimerStartedEvent,
    ActivityTimerStoppedEvent,
    EventType,
    PhaseChangedEvent,
    SilenceDetectedEvent,
    SpeechStartedEvent,
    STTPartialEvent,
    ToolResultEvent,
    TurnCompleteEvent,
    WorkoutErrorEvent,
    WorkoutStateChangedEvent,
)
from calorify.voice.pipeline.utils.noise_filter import is_noise_only, strip_noise_annotations
from calorify.voice.workout.classifier import TurnClassifier
from calorify.voice.workout.handoff import PreWorkoutHandoff
from calorify.voice.workout.schemas import ClassificationType, ServiceActionType
from calorify.voice.workout.responder import (
    StructuredWorkoutData,
    TextUpdateResult,
    WorkoutResponder,
)
from calorify.voice.workout.state_updater import WorkoutStateUpdater, WorkoutStateUpdate

logger = logging.getLogger(__name__)

# End-of-workout patterns (reused from engine.py)
_END_WORKOUT_PATTERNS = [
    # "I'm done" / "I am done" — but NOT "I'm done with [exercise]"
    re.compile(r"\bi(?:'?m|\s+am)\s+done\s*[.!]?\s*$", re.I),
    re.compile(r"\bi(?:'?m|\s+am)\s+done\s+with\s+(?:the\s+)?(?:workout|session|training)\b", re.I),
    re.compile(r"\bthat'?s\s+it\s*[.!]?\s*$", re.I),
    re.compile(r"\bend\s+(?:the\s+)?workout\b", re.I),
    re.compile(r"\bdone\s+with\s+(?:the\s+)?(?:workout|session|training)\b", re.I),
    re.compile(r"\bfinish\s+up\s*[.!]?\s*$", re.I),
    re.compile(r"\bwrap\s+(?:it\s+)?up\b", re.I),
    re.compile(r"\bwrapping\s+up\b", re.I),
    re.compile(r"\bgood\s+to\s+wrap\s+up\b", re.I),
    re.compile(r"\bthat'?s\s+the\s+session\b", re.I),
    re.compile(r"\blet'?s\s+stop\s*[.!]?\s*$", re.I),
]


# Safety-net vocabulary used when the classifier emitted needs_llm only.
# If a needs_llm-only utterance contains any of these tokens it likely
# carries embedded state signal the classifier failed to surface (the
# Substep 5d compound-question rule should have fired but didn't). When
# this matches we run state_updater before responder so state stays
# in sync. False positives are cheap — state_updater is conservative and
# returns no changes when there's nothing to update.
_STATE_CHANGE_VOCAB = re.compile(
    r"\b("
    r"\d+"
    r"|one|two|three|four|five|six|seven|eight|nine|ten"
    r"|eleven|twelve|thirteen|fourteen|fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    r"|first|second|third|fourth|fifth"
    r"|rep|reps|set|sets|rpe"
    r"|kg|kilo|kilos|kilogram|lb|lbs|pound|pounds"
    r"|done|finished|completed|complete|starting|started|skip|skipped|extending"
    r"|bench|squat|deadlift|press|row|curl|pull-?ups?|push-?ups?|plank|lunge|lunges"
    r")\b",
    re.IGNORECASE,
)


def _has_state_change_vocab(utterance: str) -> bool:
    """Lightweight check used by the engine's needs_llm safety net."""
    return bool(_STATE_CHANGE_VOCAB.search(utterance))


class WorkoutEngine:
    """Workout orchestrator — runs three LLM calls per turn:

    1. TurnClassifier: routes utterance (SILENT_LOG / NEEDS_LLM / IGNORE)
    2. WorkoutResponder: generates spoken reply + conversation summary
    3. WorkoutStateUpdater: updates structured workout state buffers
    """

    def __init__(
        self,
        llm: BaseLLMProvider,
        bus: EventBus,
        workout_state: WorkoutState,
        *,
        classifier_llm: Optional[BaseLLMProvider] = None,
        responder_llm: Optional[BaseLLMProvider] = None,
        state_llm_provider: Optional[BaseLLMProvider] = None,
        classifier_model: Optional[str] = None,
        responder_model: Optional[str] = None,
        state_model: Optional[str] = None,
        state_reasoning_effort: Optional[str] = None,
        classifier_reasoning_effort: Optional[str] = None,
        classifier_strict: bool = False,
        responder_reasoning_effort: Optional[str] = None,
        db: Any = None,
        user_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        routine: Optional[Routine] = None,
        handoff: Optional[PreWorkoutHandoff] = None,
        speak_fn: Optional[Any] = None,
        on_session_end: Optional[Callable] = None,
    ) -> None:
        self._llm = llm
        self._bus = bus
        self._workout_state = workout_state  # minimal — only for phase/timer/stopwatch
        self._db = db
        self._user_id = user_id
        self._conversation_id = conversation_id
        self._routine = routine
        self._handoff = handoff
        self._speak_fn = speak_fn
        self._on_session_end = on_session_end

        # Concurrency
        self._processing_lock = asyncio.Lock()
        self._is_ending = False

        # Conversation history
        self._history: list[dict[str, str]] = []

        # TEXT-BASED STATE — the core simplification
        self._workout_state_text: str = ""
        self._conversation_summary: str = ""
        self._routine_text: str = ""

        # Build routine text and seed initial workout state
        if routine:
            self._routine_text = self._build_routine_text(routine)
            self._workout_state_text = self._build_initial_state(routine)

        # User context from handoff
        self._user_context = self._build_user_context()

        # Components
        self._classifier = TurnClassifier(
            classifier_llm or llm,
            model=classifier_model,
            reasoning_effort=classifier_reasoning_effort,
            strict=classifier_strict,
        )
        self._responder = WorkoutResponder(
            responder_llm or llm,
            model=responder_model,
            reasoning_effort=responder_reasoning_effort,
        )

        # Structured workout state buffers — updated per turn by the state LLM
        self._turn_counter: int = 0
        self._current_exercise_text: str = ""
        self._finished_text: str = ""
        self._pending_text: str = ""
        self._state_updater = WorkoutStateUpdater(
            state_llm_provider or llm,
            routine=routine,
            model=state_model,
            reasoning_effort=state_reasoning_effort,
        )

        # Mid-exercise switch clarification state (see
        # docs/VOICE_ASSIST_FIXES.md issue #79). Populated by state_updater
        # when an in-progress set guard fires; cleared on resolution.
        from calorify.voice.workout.state_updater import ClarificationContext
        self._ClarificationContext = ClarificationContext  # for type access
        self._awaiting_clarification: Optional[ClarificationContext] = None
        # Seed initial state from routine
        if routine:
            self._current_exercise_text, self._pending_text = self._build_initial_buffers(routine)
        self._finished_text = "(none yet)"

        # Deduplication
        self._last_processed_utterance = ""
        self._last_processed_time = 0.0
        self._dedup_window_seconds = 3.0

        # Speculation (simplified — just classifier, no parallel LLM)
        self._current_partial_transcript = ""
        self._speculation_task: Optional[asyncio.Task] = None

        # Eval capture (teacher-LLM monitoring layer). Side-channel — does
        # not affect the live loop. Returns None when VOICE_TEACHER_ENABLED
        # is False or prerequisites (db/user/conv) are missing.
        from calorify.app.eval.capture import make_capture_service
        self._eval_capture = make_capture_service(
            db=self._db,
            user_id=self._user_id,
            conversation_id=self._conversation_id,
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the engine — subscribe to events, fire phase change, speak opening."""
        self._bus.subscribe(EventType.TURN_COMPLETE, self._on_turn_complete)
        self._bus.subscribe(EventType.STT_PARTIAL, self._on_stt_partial)

        prev_phase = self._workout_state.phase
        self._workout_state.phase = WorkoutPhase.AMBIENT

        # Fire phase change only if we actually transitioned. ws_server
        # may have already called `session.transition_to_ambient()` before
        # creating the engine (assist + routine path). In that case prev
        # is already AMBIENT and ws_server fires the event itself —
        # firing here too would double-emit. The richer greeting (with
        # first exercise + target) is spoken via `_speak_fn` below; the
        # speech table for `workout.started` is silent to avoid
        # double-speaking.
        if prev_phase != WorkoutPhase.AMBIENT:
            await self._bus.publish(
                PhaseChangedEvent(
                    from_phase=prev_phase.value if prev_phase else "pre",
                    to_phase="ambient",
                    workout_mode=self._workout_state.workout_mode.value,
                    routine_name=self._routine.name if self._routine else None,
                )
            )

        greeting = self._build_greeting()
        if greeting and self._speak_fn:
            await self._speak_fn(greeting)
            await self._add_to_history("ai", greeting)

        logger.info(
            "[WORKOUT-ENGINE] Started (mode=%s, routine=%s)",
            self._workout_state.workout_mode.value,
            self._routine.name if self._routine else "none",
        )

    async def stop(self) -> None:
        """Stop the engine."""
        self._bus.unsubscribe(EventType.TURN_COMPLETE, self._on_turn_complete)
        self._bus.unsubscribe(EventType.STT_PARTIAL, self._on_stt_partial)
        if self._speculation_task:
            self._speculation_task.cancel()
        await self._flush_state()
        logger.info("[WORKOUT-ENGINE] Stopped")

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def workout_state(self) -> WorkoutState:
        return self._workout_state

    @property
    def workout_state_text(self) -> str:
        return self._workout_state_text

    @property
    def conversation_summary(self) -> str:
        return self._conversation_summary

    @property
    def history(self) -> list[dict[str, str]]:
        return self._history

    @property
    def is_ending(self) -> bool:
        return self._is_ending

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    async def _on_stt_partial(self, event: STTPartialEvent) -> None:
        self._current_partial_transcript = event.text

    async def _on_turn_complete(self, event: TurnCompleteEvent) -> None:
        """Handle a confirmed user utterance."""
        import time as _time

        utterance = event.text
        if not utterance or not utterance.strip():
            return
        if self._is_ending:
            return

        # Defense-in-depth: strip noise before any processing
        utterance = strip_noise_annotations(utterance)
        if not utterance:
            logger.debug("[WORKOUT-ENGINE] Dropped noise-only utterance")
            return

        # Fix 1: TTS echo pre-filter — drop before wasting a classifier call
        if self._is_echo(utterance):
            logger.info("[WORKOUT-ENGINE] Dropped echo: '%s'", utterance[:60])
            return

        t_start = _time.time()
        logger.info("[TIMING] ──── Turn received: '%s'", utterance[:60])

        # Dedup
        normalized = re.sub(r"\s+", " ", utterance.strip().lower())
        now = _time.time()
        if (
            normalized == self._last_processed_utterance
            and (now - self._last_processed_time) < self._dedup_window_seconds
        ):
            return
        self._last_processed_utterance = normalized
        self._last_processed_time = now

        # Acquire lock with timeout to prevent starvation
        try:
            await asyncio.wait_for(self._processing_lock.acquire(), timeout=15.0)
        except asyncio.TimeoutError:
            logger.error(
                "[WORKOUT-ENGINE] Lock timeout (15s) — dropping turn: '%s'",
                utterance[:60],
            )
            return

        try:
            # Derive utterance_turn_state from the turn detector's verdict.
            # event.user_state == "DONE" means the turn detector recognized
            # the user as finished. Anything else (MID_SENTENCE, THINKING,
            # HIGH_CONFIDENCE_THINKING) means the turn fired via timeout
            # while in a non-DONE state — i.e., a fragment.
            turn_state = (
                "DONE" if event.user_state == "DONE" else "MID_SENTENCE_TIMEOUT"
            )
            await self._process_utterance(
                utterance,
                voice_score=event.voice_score,
                turn_state=turn_state,
            )
            logger.info("[TIMING] ──── Turn complete: %.0fms total", (_time.time() - t_start) * 1000)
        finally:
            self._processing_lock.release()

    async def _process_utterance(
        self,
        utterance: str,
        *,
        voice_score: Optional[float] = None,
        turn_state: str = "DONE",
    ) -> None:
        """Classify and route the utterance."""
        import time as _time

        # Check for end-of-workout
        if self._is_end_workout(utterance):
            await self._handle_ending(utterance)
            return

        # Classify
        t0 = _time.time()
        last_ai_msg = self._get_last_ai_message()
        current_ex = self._get_current_exercise_from_text()
        ex_progress = self._get_exercise_progress()
        classifier_history = self._build_classifier_history()

        # Time-into-session (minutes since the first history entry, which
        # is the greeting at session start). Used as a soft prior by the
        # classifier (interaction I4). Falls back to 0.0 when history is
        # empty (very first turn of the session).
        time_into_session_minutes = 0.0
        if self._history:
            first_ts = self._history[0].get("timestamp")
            if first_ts is not None:
                elapsed = (datetime.now(timezone.utc) - first_ts).total_seconds()
                time_into_session_minutes = round(max(0.0, elapsed) / 60.0, 1)

        # Routine exercises — ASSIST-mode only. AMBIENT mode does not
        # have a routine; the classifier prompt expects "(none — ambient
        # workout, no routine)" in that case.
        if (
            self._workout_state.workout_mode.value == "assist"
            and self._routine_text
        ):
            routine_exercises = self._routine_text
        else:
            routine_exercises = "(none — ambient workout, no routine)"

        # Workout state blocks — combine finished + pending so the
        # classifier sees the full state, not just the current exercise.
        finished_block = self._finished_text or "(none)"
        pending_block = self._pending_text or "(none)"
        workout_state_blocks = (
            f"FINISHED:\n  {finished_block}\n"
            f"PENDING:\n  {pending_block}"
        )

        voice_band = (
            "CONFIDENT" if voice_score is not None and voice_score >= 0.5
            else "AMBIGUOUS" if voice_score is not None
            else "n/a"
        )
        logger.info(
            "[CLASSIFIER-CONTEXT] utterance='%s' | current_exercise='%s' | "
            "progress='%s' | mode=%s | history_turns=%d | voice_score=%s | "
            "voice_band=%s | turn_state=%s | time_into_session=%.1fmin",
            utterance[:80],
            current_ex or "none",
            ex_progress[:60] if ex_progress else "none",
            self._workout_state.workout_mode.value,
            len(classifier_history) if classifier_history else 0,
            f"{voice_score:.2f}" if voice_score is not None else "n/a",
            voice_band,
            turn_state,
            time_into_session_minutes,
        )

        # Build a one-line summary of any active clarification so the
        # classifier prompt's AWAITING-CLARIFICATION rule can fire.
        if self._awaiting_clarification is not None:
            ac = self._awaiting_clarification
            if ac.clarification_type == "target_met_advance":
                awaiting_summary = (
                    f"asked user whether to move on to {ac.candidate_exercise} "
                    f"or do one more set of {ac.in_progress_exercise} "
                    f"(target met at set {ac.in_progress_set_index}); "
                    f"ask_count={ac.ask_count}"
                )
            else:
                awaiting_summary = (
                    f"asked user to confirm switch from {ac.in_progress_exercise} "
                    f"(set {ac.in_progress_set_index} in progress) to "
                    f"{ac.candidate_exercise}; ask_count={ac.ask_count}"
                )
        else:
            awaiting_summary = None

        # Capture sink — fire-and-forget Mongo write + SQS enqueue for the
        # teacher LLM. None when VOICE_TEACHER_ENABLED is False.
        classifier_capture_sink = None
        if self._eval_capture is not None:
            _captured_turn_index = self._turn_counter
            classifier_capture_sink = lambda meta: self._eval_capture.capture_classifier(  # noqa: E731
                meta, turn_index=_captured_turn_index
            )

        result = await self._classifier.classify(
            utterance,
            last_ai_message=last_ai_msg,
            current_exercise=current_ex,
            exercise_progress=ex_progress,
            workout_mode=self._workout_state.workout_mode.value,
            recent_turns=classifier_history,
            voice_score=voice_score,
            awaiting_clarification_summary=awaiting_summary,
            routine_exercises=routine_exercises,
            workout_state_blocks=workout_state_blocks,
            time_into_session_minutes=time_into_session_minutes,
            utterance_turn_state=turn_state,
            on_capture=classifier_capture_sink,
        )
        t_classify = _time.time()
        logger.info(
            "[TIMING] Classifier: %.0fms → %s (conf=%.2f, reason=%s)",
            (t_classify - t0) * 1000,
            [c.value for c in result.classes],
            result.confidence,
            result.reasoning[:80] if result.reasoning else "none",
        )
        # Single-line decision telemetry for offline analysis (C4).
        logger.info(
            "[CLASSIFIER-DECISION] utt=%r voice=%s band=%s mode=%s "
            "exercise=%s decision=%s reason=%r",
            utterance[:80],
            f"{voice_score:.2f}" if voice_score is not None else "n/a",
            voice_band,
            self._workout_state.workout_mode.value,
            current_ex or "none",
            "+".join(c.value for c in result.classes),
            (result.reasoning or "")[:120],
        )

        classes = result.classes
        classification_str = ",".join(c.value for c in classes)

        if ClassificationType.NEEDS_LLM in classes:
            if ClassificationType.SILENT_LOG in classes:
                await self._handle_silent_log(utterance, voice_score=voice_score)
            elif _has_state_change_vocab(utterance):
                # Safety net: classifier emitted needs_llm only, but the
                # utterance carries state-change vocabulary (counts, units,
                # completion words, or a known lift). The compound rule
                # (Substep 5d) should have fired; it didn't. Run
                # state_updater anyway so responder uses fresh state.
                logger.info(
                    "[STATE-SAFETY-NET] needs_llm-only utterance has "
                    "state-change vocab; running state_updater"
                )
                await self._handle_silent_log(utterance, voice_score=voice_score)
            await self._handle_needs_llm(utterance, voice_score=voice_score)
            await self._add_to_history(
                "user", utterance,
                classification=classification_str,
                voice_score=voice_score,
            )

        elif ClassificationType.SILENT_LOG in classes:
            await self._handle_silent_log(utterance, voice_score=voice_score)
            await self._add_to_history(
                "user", utterance,
                classification=classification_str,
                voice_score=voice_score,
            )

        elif ClassificationType.IGNORE in classes:
            # Add ignored utterances to conversation history so the
            # classifier (and any downstream LLM) sees a continuous
            # timeline on subsequent turns. Without this, dropping
            # non-actionable utterances creates context gaps that
            # confuse the LLM ("user said A, then ?, then C").
            await self._add_to_history(
                "user", utterance,
                classification=classification_str,
                voice_score=voice_score,
            )
            logger.info("[TIMING] IGNORE: %.0fms", (_time.time() - t0) * 1000)

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    async def _handle_silent_log(
        self, utterance: str, *, voice_score: Optional[float] = None,
    ) -> None:
        """SILENT_LOG: update workout state via the state updater LLM."""
        await self._handle_silent_log_v3(utterance, voice_score=voice_score)

    async def _handle_silent_log_v3(
        self, utterance: str, *, voice_score: Optional[float] = None,
    ) -> None:
        """Run the state updater LLM — no tools, no state manager.

        The LLM receives three text blocks (current, finished, pending)
        and returns whichever blocks changed. State is just strings.
        ``voice_score`` is forwarded so the LLM can be conservative on
        AMBIGUOUS-band utterances (gym partner / podcast bleed).
        """
        import time as _time

        assert self._state_updater is not None

        try:
            t0 = _time.time()
            self._turn_counter += 1
            current_turn = self._turn_counter

            # Log context
            logger.info(
                "[STATE-CONTEXT] Turn %d | utterance='%s' | current='%s' | "
                "finished_len=%d | pending_len=%d | history_turns=%d",
                current_turn,
                utterance[:80],
                self._current_exercise_text[:80] if self._current_exercise_text else "none",
                len(self._finished_text),
                len(self._pending_text),
                len(self._history[-5:]) if self._history else 0,
            )

            # Call the text state LLM
            # Capture sink — side-channel for the teacher LLM. None when
            # VOICE_TEACHER_ENABLED is False.
            state_capture_sink = None
            if self._eval_capture is not None:
                _captured_turn_index = current_turn
                state_capture_sink = lambda meta: self._eval_capture.capture_state_updater(  # noqa: E731
                    meta, turn_index=_captured_turn_index
                )

            update = await self._state_updater.process_utterance(
                utterance=utterance,
                current_exercise=self._current_exercise_text,
                finished=self._finished_text,
                pending=self._pending_text,
                routine=self._routine_text,
                last_ai_message=self._get_last_ai_message(),
                awaiting_clarification=self._awaiting_clarification,
                on_capture=state_capture_sink,
            )

            t1 = _time.time()

            text_changes = (
                update.current_exercise is not None
                or update.finished is not None
                or update.pending is not None
            )
            timer_changes = (
                update.start_activity_timer
                or update.stop_activity_timer
                or update.auto_rest_seconds is not None
            )
            skip_changes = update.skipped_exercise is not None
            clarification_changes = (
                update.set_awaiting_clarification is not None
                or update.clear_awaiting_clarification
                or update.clarification_speak is not None
            )

            if not text_changes and not timer_changes and not skip_changes and not clarification_changes:
                logger.info(
                    "[WORKOUT-ENGINE] Turn %d | no_change: %s | %.0fms",
                    current_turn, update.reason, (t1 - t0) * 1000,
                )
                return

            # Snapshot pre-update state for diffing.
            old_current = self._current_exercise_text
            new_current = update.current_exercise
            old_name = self._extract_exercise_name(old_current) if old_current else None
            new_name = self._extract_exercise_name(new_current) if new_current else None
            old_done_count = self._count_done_sets(old_current) if old_current else 0
            new_done_count = self._count_done_sets(new_current) if new_current else 0
            old_block_index = self._block_index_for(old_name) if old_name else None
            new_block_index = self._block_index_for(new_name) if new_name else None

            # Apply updates — simple string replacement
            if update.current_exercise is not None:
                self._current_exercise_text = update.current_exercise
                logger.info("[STATE-UPDATE] Turn %d | current_exercise → '%s'",
                            current_turn, update.current_exercise[:100])
            if update.finished is not None:
                self._finished_text = update.finished
                logger.info("[STATE-UPDATE] Turn %d | finished → '%s'",
                            current_turn, update.finished[:100])
            if update.pending is not None:
                self._pending_text = update.pending
                logger.info("[STATE-UPDATE] Turn %d | pending → '%s'",
                            current_turn, update.pending[:100])

            # Apply clarification flow updates.
            if update.clear_awaiting_clarification:
                if self._awaiting_clarification is not None:
                    logger.info(
                        "[STATE-UPDATE] Turn %d | clearing awaiting_clarification "
                        "(was: candidate=%s, ask_count=%d)",
                        current_turn,
                        self._awaiting_clarification.candidate_exercise,
                        self._awaiting_clarification.ask_count,
                    )
                self._awaiting_clarification = None
            if update.set_awaiting_clarification is not None:
                self._awaiting_clarification = update.set_awaiting_clarification
                logger.info(
                    "[STATE-UPDATE] Turn %d | set awaiting_clarification "
                    "(candidate=%s, in_progress=%s set %d, ask_count=%d)",
                    current_turn,
                    update.set_awaiting_clarification.candidate_exercise,
                    update.set_awaiting_clarification.in_progress_exercise,
                    update.set_awaiting_clarification.in_progress_set_index,
                    update.set_awaiting_clarification.ask_count,
                )
            if update.mark_set_skipped:
                logger.info(
                    "[STATE-UPDATE] Turn %d | mark_set_skipped=true "
                    "(state_updater handled the skipped marker in finished text)",
                    current_turn,
                )

            # Rebuild workout_state_text for the conversation LLM
            self._workout_state_text = self._render_state_text()

            # Speak any clarification text directly (bypasses responder LLM —
            # the wording is already authored by state_updater).
            if update.clarification_speak:
                logger.info(
                    "[STATE-UPDATE] Turn %d | clarification_speak: '%s'",
                    current_turn, update.clarification_speak[:100],
                )
                try:
                    await self._speak_clarification(update.clarification_speak)
                except Exception as exc:
                    logger.warning(
                        "[STATE-UPDATE] Failed to speak clarification: %s", exc,
                    )

            # Build the WorkoutStateChangedEvent — UI emitter derives
            # exercise.changed / set.logged / block.changed from this.
            mode = self._workout_state.workout_mode
            is_ambient = mode == WorkoutMode.AMBIENT
            mode_str = mode.value
            exercise_changed = (
                old_name is not None
                and new_name is not None
                and old_name != new_name
            )
            set_logged_event_exercise: Optional[str] = None
            set_logged_event_number: Optional[int] = None
            if not exercise_changed and new_done_count > old_done_count and new_name:
                # Same exercise, one or more sets newly marked done. Fire
                # one set.logged for the latest set number.
                set_logged_event_exercise = new_name
                set_logged_event_number = new_done_count

            block_from = None
            block_to = None
            block_index_for_event = None
            if (
                not is_ambient
                and old_block_index is not None
                and new_block_index is not None
                and old_block_index != new_block_index
                and self._routine is not None
            ):
                block_from = self._routine.blocks[old_block_index].name
                block_to = self._routine.blocks[new_block_index].name
                block_index_for_event = new_block_index

            await self._bus.publish(
                WorkoutStateChangedEvent(
                    exercise_from=old_name if exercise_changed else None,
                    exercise_to=new_name if exercise_changed else None,
                    set_logged_exercise=set_logged_event_exercise,
                    set_logged_number=set_logged_event_number,
                    block_from=block_from,
                    block_to=block_to,
                    block_index=block_index_for_event,
                    skipped_exercise=update.skipped_exercise,
                    workout_mode=mode_str,
                )
            )

            # Mirror the assist-mode transition announcement into history
            # so the LLM context stays consistent with what the user heard.
            # Speech itself is delivered by the UI emitter's speech table.
            if exercise_changed and not is_ambient:
                announcement = f"{old_name} done. Next up: {new_name}."
                await self._add_to_history("ai", announcement)

            # ---- Activity timer & auto-rest (PR: timer-system) ----

            # 1. Update auto-rest preference if the LLM set a value.
            if update.auto_rest_seconds is not None:
                if update.auto_rest_seconds > 0:
                    self._workout_state.auto_rest_seconds = update.auto_rest_seconds
                    logger.info(
                        "[ENGINE] auto_rest_seconds set to %d",
                        update.auto_rest_seconds,
                    )
                elif update.auto_rest_seconds == 0:
                    self._workout_state.auto_rest_seconds = None
                    logger.info("[ENGINE] auto_rest_seconds disabled")

            # 2. Activity timer start. If one is already active, auto-stop
            #    it first (belt-and-suspenders if the LLM forgot to set
            #    stop_activity_timer when transitioning).
            if update.start_activity_timer and update.activity_timer_name:
                if self._workout_state.active_activity_timer is not None:
                    await self._stop_activity_timer(reason="superseded")

                activity_id = f"act_{secrets.token_hex(4)}"
                started_at = datetime.now(timezone.utc)
                self._workout_state.active_activity_timer = ActivityTimerState(
                    activity_id=activity_id,
                    activity_name=update.activity_timer_name,
                    started_at=started_at,
                )
                await self._bus.publish(ActivityTimerStartedEvent(
                    activity_id=activity_id,
                    activity_name=update.activity_timer_name,
                    started_at_iso=started_at.isoformat(),
                ))
                logger.info(
                    "[ENGINE] activity timer started: %s (id=%s)",
                    update.activity_timer_name, activity_id,
                )

            # 3. Activity timer stop — explicit (LLM flag) or implicit
            #    (exercise just changed and a timer is still running).
            should_stop_activity = (
                update.stop_activity_timer
                or (
                    exercise_changed
                    and self._workout_state.active_activity_timer is not None
                )
            )
            if should_stop_activity and self._workout_state.active_activity_timer is not None:
                await self._stop_activity_timer(
                    reason="user_done" if update.stop_activity_timer else "transition",
                )

            # 4. Auto-rest fire after a successful set log. The LLM can
            #    veto for a single turn via skip_auto_rest_this_time
            #    (drop sets, supersets, rest-pause).
            if (
                set_logged_event_exercise is not None
                and self._workout_state.auto_rest_seconds
                and not update.skip_auto_rest_this_time
            ):
                await self._bus.publish(ToolResultEvent(
                    tool_name="start_timer",
                    tool_call_id="auto_rest",
                    result={"seconds": self._workout_state.auto_rest_seconds},
                    is_error=False,
                ))
                logger.info(
                    "[ENGINE] auto-rest fired: %ds",
                    self._workout_state.auto_rest_seconds,
                )
            elif (
                set_logged_event_exercise is not None
                and update.skip_auto_rest_this_time
            ):
                logger.info(
                    "[ENGINE] auto-rest skipped this turn (drop set / continuation)",
                )

            logger.info(
                "[TIMING] SILENT_LOG: %.0fms total | turn=%d",
                (t1 - t0) * 1000, current_turn,
            )
            logger.info("[STATE-DUMP]\nCURRENT: %s\nFINISHED: %s\nPENDING: %s",
                        self._current_exercise_text[:100],
                        self._finished_text[:100],
                        self._pending_text[:100])

            # Flush to DB
            asyncio.create_task(self._flush_state())

        except Exception as exc:
            logger.error("[WORKOUT-ENGINE] SILENT_LOG failed: %s", exc, exc_info=True)
            await self._publish_error(
                "state_update_failed",
                "Couldn't update workout state",
            )

    def _build_initial_buffers(self, routine: Routine) -> tuple[str, str]:
        """Build initial current_exercise and pending text from routine.

        current_exercise format: "Name — target: <target> — not started yet"
        so the state updater LLM can compare completed sets to target.
        """
        exercises = []
        for block in routine.blocks:
            for step in block.steps:
                target = self._format_step_target_v3(step)
                exercises.append((step.exercise_name, target))

        if not exercises:
            return ("(no exercise)", "(none)")

        first_name, first_target = exercises[0]
        current = f"{first_name} — target: {first_target} — not started yet"
        pending_lines = [f"{name} — {target}" for name, target in exercises[1:]]
        pending = "\n".join(pending_lines) if pending_lines else "(none)"
        return current, pending

    @staticmethod
    def _format_step_target_v3(step: Any) -> str:
        """Format a routine step's target description."""
        parts = []
        if step.sets:
            parts.append(f"{step.sets} sets")
        if step.reps:
            parts.append(f"of {step.reps}")
        if step.weight:
            parts.append(f"@ {step.weight}")
        if step.rest_between_sets:
            parts.append(f"(rest: {step.rest_between_sets})")
        return " ".join(parts) if parts else "no target"

    def _render_state_text(self) -> str:
        """Combine the three text blocks into workout_state_text for the conversation LLM."""
        parts = ["CURRENT EXERCISE:", self._current_exercise_text or "(none)"]
        parts.append("\nFINISHED EXERCISES:")
        parts.append(self._finished_text or "(none)")
        parts.append("\nPENDING EXERCISES:")
        parts.append(self._pending_text or "(none)")
        return "\n".join(parts)

    @staticmethod
    def _extract_exercise_name(text: str) -> str:
        """Extract the exercise name from the start of a text block."""
        # "Squats — set 1: 10 reps..." → "Squats"
        if " — " in text:
            return text.split(" — ")[0].strip()
        if " - " in text:
            return text.split(" - ")[0].strip()
        return text.split("\n")[0].strip()[:30]

    async def _handle_needs_llm(
        self, utterance: str, *, voice_score: Optional[float] = None,
    ) -> None:
        """NEEDS_LLM: LLM generates response + optional service actions.

        ``voice_score`` is forwarded so the responder can be conservative
        on AMBIGUOUS-band utterances (e.g., ask for confirmation rather
        than acting silently).
        """
        import time as _time

        try:
            t0 = _time.time()

            # Inject timer/stopwatch info into user context
            user_context = self._user_context
            service_info = self._get_service_status_info()
            if service_info:
                user_context = f"{user_context}\n{service_info}" if user_context else service_info

            # Log the full context being sent to the conversation LLM
            recent_turns = self._history[-5:] if self._history else None
            from calorify.voice.models import WORKOUT_RESPONDER
            logger.info(
                "[NEEDS_LLM-CONTEXT] utterance='%s' | model=%s/%s(responder) | "
                "workout_state_lines=%d | summary_len=%d | routine_len=%d | history_turns=%d",
                utterance[:80],
                WORKOUT_RESPONDER.provider,
                WORKOUT_RESPONDER.model,
                len(self._workout_state_text.split("\n")) if self._workout_state_text else 0,
                len(self._conversation_summary) if self._conversation_summary else 0,
                len(self._routine_text) if self._routine_text else 0,
                len(recent_turns) if recent_turns else 0,
            )
            logger.info("[NEEDS_LLM-CONTEXT] workout_state:\n%s", self._workout_state_text)
            if recent_turns:
                for h in recent_turns:
                    logger.info("[NEEDS_LLM-CONTEXT]   history: [%s] %s", h.get("speaker", "?"), h.get("text", "")[:80])
            result = await self._responder.process_conversation(
                utterance=utterance,
                workout_state_text=self._workout_state_text,
                conversation_summary=self._conversation_summary,
                routine_text=self._routine_text,
                user_context=user_context,
                recent_turns=recent_turns,
                speak_fn=self._speak_fn,
                voice_score=voice_score,
                workout_mode=self._workout_state.workout_mode.value,
            )
            t1 = _time.time()

            # Conversation path is READ-ONLY for workout state.
            # The conversation LLM answers questions but should not modify the
            # exercise list — state mutations happen only through silent_log.
            # LLMs can't reliably copy state verbatim (they drop set lines,
            # reset counts) which causes cascading failures on subsequent turns.
            self._conversation_summary = result.conversation_summary

            # Execute service actions (timer, stopwatch)
            if result.actions:
                await self._execute_actions(result)

            logger.info(
                "[TIMING] NEEDS_LLM: %.0fms (response: %d chars, actions: %d)",
                (t1 - t0) * 1000,
                len(result.spoken_response or ""),
                len(result.actions),
            )
            logger.info("[NEEDS_LLM-RESPONSE] response='%s'", result.spoken_response[:120] if result.spoken_response else "none")

            if result.spoken_response:
                await self._add_to_history("ai", result.spoken_response)

            # Clear any outstanding clarification — answering a needs_llm
            # question side-steps the prior yes/no flow. Without this, the
            # next utterance is forced through Step 1b → state_updater and
            # gets mis-handled as a clarification answer (seen in the
            # 2026-05-22 test call: 4-turn detour after target-met).
            if self._awaiting_clarification is not None:
                logger.info(
                    "[STATE-UPDATE] needs_llm response — clearing stale "
                    "awaiting_clarification (candidate=%s, ask_count=%d)",
                    self._awaiting_clarification.candidate_exercise,
                    self._awaiting_clarification.ask_count,
                )
                self._awaiting_clarification = None

            # Flush to DB (background)
            asyncio.create_task(self._flush_state())

        except LLMProviderError as exc:
            logger.error("[WORKOUT-ENGINE] NEEDS_LLM failed: %s", exc)
            await self._publish_error(
                "responder_failed",
                "Couldn't generate a response",
            )

    async def _execute_actions(self, result: TextUpdateResult) -> None:
        """Execute service actions returned by the LLM."""
        for action_req in result.actions:
            if action_req.action == ServiceActionType.START_TIMER:
                seconds = action_req.seconds or 60
                from calorify.app.conversation.schema import TimerState
                self._workout_state.active_timer = TimerState(seconds=seconds)
                await self._bus.publish(ToolResultEvent(
                    tool_name="start_timer",
                    result={"seconds": seconds},
                    is_error=False,
                ))
                logger.info("[WORKOUT-ENGINE] ACTION: start_timer %ds", seconds)

            elif action_req.action == ServiceActionType.CANCEL_TIMER:
                self._workout_state.active_timer = None
                logger.info("[WORKOUT-ENGINE] ACTION: cancel_timer")

            # START_STOPWATCH / STOP_STOPWATCH are no longer routed here.
            # Activity timers are driven by the state updater's
            # start_activity_timer / stop_activity_timer fields, handled
            # in _handle_silent_log_v3.

    # ------------------------------------------------------------------
    # ENDING
    # ------------------------------------------------------------------

    async def _handle_ending(
        self,
        trigger_text: Optional[str] = None,
        end_trigger: WorkoutEndTrigger = WorkoutEndTrigger.VOICE_COMMAND,
    ) -> None:
        if self._is_ending:
            return
        self._is_ending = True
        prev_phase = self._workout_state.phase
        self._workout_state.phase = WorkoutPhase.ENDING
        self._workout_state.end_trigger = end_trigger

        logger.info("[WORKOUT-ENGINE] Ending workout")

        # Fire phase change → UIEventEmitter forwards `workout.ended`.
        # `INACTIVITY` end_trigger maps to reason=auto; everything else is
        # treated as user-initiated for the wire payload.
        end_reason = "auto" if end_trigger == WorkoutEndTrigger.INACTIVITY else "user"
        await self._bus.publish(
            PhaseChangedEvent(
                from_phase=prev_phase.value if prev_phase else "",
                to_phase="ending",
                workout_mode=self._workout_state.workout_mode.value,
                routine_name=self._routine.name if self._routine else None,
                end_reason=end_reason,
            )
        )

        # Generate summary from text state — but only speak it in assist
        # mode. Ambient is a passive logger by definition; the summary
        # would be unsolicited speech that breaks the silent contract.
        is_ambient = self._workout_state.workout_mode == WorkoutMode.AMBIENT
        if not is_ambient:
            summary = await self._generate_summary()
            if summary and self._speak_fn:
                await self._speak_fn(summary)
                await self._add_to_history("ai", summary)

        # Extract structured data and save session metadata
        await self._save_session_end_data()

        await self._flush_state()

        if self._on_session_end:
            await self._on_session_end()

    async def _generate_summary(self) -> str:
        """Generate spoken session summary from the text state.

        Reuses the responder's LLM + model + reasoning_effort so the call
        goes to the same tested configuration (gpt-oss-120b / low).
        """
        try:
            result = await self._responder._llm.complete(
                f"Generate a brief spoken session summary (2-3 sentences max). "
                f"Be concise and encouraging. This will be spoken aloud.\n\n"
                f"Workout state:\n{self._workout_state_text}\n\n"
                f"Summary:\n{self._conversation_summary}",
                model=self._responder._model,
                max_tokens=2048,
                reasoning_effort=self._responder._reasoning_effort,
            )
            return result.strip() if result else "Good session. See you next time."
        except Exception:
            logger.exception("[WORKOUT-ENGINE] Summary generation failed")
            return "Good session. See you next time."

    @staticmethod
    def _is_end_workout(utterance: str) -> bool:
        for pattern in _END_WORKOUT_PATTERNS:
            if pattern.search(utterance):
                return True
        return False

    # ------------------------------------------------------------------
    # State management
    # ------------------------------------------------------------------

    async def _flush_state(self) -> None:
        """Flush text state to MongoDB."""
        if self._db is None or self._conversation_id is None:
            return

        now = datetime.now(timezone.utc)

        def _sync_flush():
            self._db["Conversation"].update_one(
                {"_id": self._conversation_id},
                {"$set": {
                    "workout_state_text": self._workout_state_text,
                    "conversation_summary": self._conversation_summary,
                    "updated_at": now,
                }},
            )

        try:
            await asyncio.to_thread(_sync_flush)
        except Exception:
            logger.exception("[WORKOUT-ENGINE] Failed to flush state")

    async def _save_session_end_data(self) -> None:
        """Extract structured workout data and save session metadata at session end."""
        if self._db is None or self._conversation_id is None:
            return

        # Session metadata
        session_metadata: dict = {
            "workout_mode": self._workout_state.workout_mode.value,
            "routine_name": self._routine.name if self._routine else None,
            "total_turns": len(self._history),
            "end_trigger": (
                self._workout_state.end_trigger.value
                if self._workout_state.end_trigger
                else None
            ),
        }

        # Calculate duration from history timestamps
        if self._history:
            session_metadata["total_user_messages"] = sum(
                1 for h in self._history if h.get("speaker") == "user"
            )
            session_metadata["total_ai_messages"] = sum(
                1 for h in self._history if h.get("speaker") == "ai"
            )

        # Extract structured data via LLM
        structured_data: Optional[dict] = None
        try:
            result = await self._responder.extract_structured_data(
                workout_state_text=self._workout_state_text,
                conversation_summary=self._conversation_summary,
            )
            structured_data = result.model_dump()
            session_metadata["total_sets"] = result.total_sets
            session_metadata["exercises_completed"] = result.total_exercises_completed
            session_metadata["exercises_skipped"] = result.total_exercises_skipped
            logger.info(
                "[WORKOUT-ENGINE] Extracted structured data: %d exercises, %d sets",
                len(result.exercises),
                result.total_sets,
            )
        except Exception:
            logger.exception("[WORKOUT-ENGINE] Structured data extraction failed")

        # Save to DB
        now = datetime.now(timezone.utc)
        update_fields: dict = {
            "workout_session_metadata": session_metadata,
            "ended_at": now,
            "updated_at": now,
        }
        if structured_data:
            update_fields["structured_workout_data"] = structured_data

        def _sync_save():
            self._db["Conversation"].update_one(
                {"_id": self._conversation_id},
                {"$set": update_fields},
            )

        try:
            await asyncio.to_thread(_sync_save)
        except Exception:
            logger.exception("[WORKOUT-ENGINE] Failed to save session end data")

    async def resume_session(
        self,
        conversation_id: str,
    ) -> bool:
        """Resume a workout session from the last saved state in MongoDB.

        Returns True if session was successfully resumed, False otherwise.
        """
        if self._db is None:
            logger.error("[WORKOUT-ENGINE] Cannot resume: no database connection")
            return False

        def _sync_load():
            return self._db["Conversation"].find_one(
                {"_id": conversation_id},
                {
                    "workout_state_text": 1,
                    "conversation_summary": 1,
                    "transcript": 1,
                },
            )

        try:
            doc = await asyncio.to_thread(_sync_load)
        except Exception:
            logger.exception("[WORKOUT-ENGINE] Resume: DB load failed")
            return False

        if not doc:
            logger.warning("[WORKOUT-ENGINE] Resume: no document found for %s", conversation_id)
            return False

        # Restore text state
        self._workout_state_text = doc.get("workout_state_text", "")
        self._conversation_summary = doc.get("conversation_summary", "")
        self._conversation_id = conversation_id

        # Restore history from transcript chunks
        transcript_chunks = doc.get("transcript", [])
        if isinstance(transcript_chunks, dict):
            transcript_chunks = transcript_chunks.get("speech_chunks", [])
        self._history = [
            {"speaker": chunk.get("speaker", "?"), "text": chunk.get("text", "")}
            for chunk in transcript_chunks
            if isinstance(chunk, dict)
        ]

        # If an activity timer was running and the hibernation gap is too
        # long (>30 minutes), auto-stop it rather than report an inflated
        # duration. The user almost certainly wasn't holding a plank for
        # 30+ minutes.
        if self._workout_state.active_activity_timer is not None:
            at = self._workout_state.active_activity_timer
            elapsed_seconds = (
                datetime.now(timezone.utc) - at.started_at
            ).total_seconds()
            if elapsed_seconds > 30 * 60:
                logger.info(
                    "[WORKOUT-ENGINE] Stale activity timer on resume "
                    "(%.0fs elapsed) — auto-stopping",
                    elapsed_seconds,
                )
                await self._stop_activity_timer(reason="resume_stale")

        # Announce reconnection — only in assist mode. Ambient stays silent.
        current_exercise = self._get_current_exercise_from_text()
        if current_exercise:
            reconnect_msg = f"Reconnected. Continuing from {current_exercise}."
        else:
            reconnect_msg = "Reconnected. Continuing your workout."

        is_ambient = self._workout_state.workout_mode == WorkoutMode.AMBIENT
        if self._speak_fn and not is_ambient:
            await self._speak_fn(reconnect_msg)
            await self._add_to_history("ai", reconnect_msg)

        logger.info(
            "[WORKOUT-ENGINE] Resumed session %s (state: %d chars, history: %d turns)",
            conversation_id,
            len(self._workout_state_text),
            len(self._history),
        )
        return True

    # ------------------------------------------------------------------
    # Context builders
    # ------------------------------------------------------------------

    @staticmethod
    def _build_routine_text(routine: Routine) -> str:
        """Convert routine to human-readable text."""
        lines = [f"ROUTINE: {routine.name}"]
        for block in routine.blocks:
            lines.append(f"\n[{block.name}]")
            for step in block.steps:
                parts = [step.exercise_name]
                if step.duration:
                    parts.append(step.duration)
                if step.sets:
                    reps_str = f" of {step.reps}" if step.reps else ""
                    parts.append(f"{step.sets} sets{reps_str}")
                if step.weight:
                    parts.append(f"@ {step.weight}")
                if step.distance:
                    parts.append(step.distance)
                if step.intensity:
                    parts.append(f"{step.intensity} pace")
                if step.rest_between_sets:
                    parts.append(f"(rest: {step.rest_between_sets})")
                lines.append(f"  - {', '.join(parts)}")
        return "\n".join(lines)

    @staticmethod
    def _build_initial_state(routine: Routine) -> str:
        """Seed the initial workout state from the routine.

        Uses flat exercise list format — each exercise with (0/N sets).
        No separate sections for current/in-progress/completed/pending.
        The LLM only appends sets; transitions are derived from counts.
        """
        lines = ["[[ EXERCISES ]]"]
        for block in routine.blocks:
            for step in block.steps:
                target = step.sets or 0
                if target:
                    reps_str = f" of {step.reps}" if step.reps else ""
                    weight_str = f" @ {step.weight}" if step.weight else ""
                    lines.append(
                        f"{step.exercise_name} (0/{target} sets{reps_str}{weight_str})"
                    )
                elif step.duration:
                    lines.append(f"{step.exercise_name} ({step.duration})")
                else:
                    lines.append(f"{step.exercise_name} (0 sets)")
        return "\n".join(lines)

    def _build_greeting(self) -> str:
        """Build the opening greeting."""
        if self._workout_state.workout_mode == WorkoutMode.ASSIST and self._routine:
            blocks = self._routine.blocks
            if blocks and blocks[0].steps:
                step = blocks[0].steps[0]
                target_parts = []
                if step.duration:
                    target_parts.append(step.duration)
                if step.sets:
                    reps_str = f" of {step.reps}" if step.reps else ""
                    target_parts.append(f"{step.sets} sets{reps_str}")
                if step.weight:
                    target_parts.append(f"at {step.weight}")
                target = ", ".join(target_parts)
                target_str = f" — {target}" if target else ""
                return (
                    f"{self._routine.name}. First up: {step.exercise_name}"
                    f"{target_str}. Ready when you are."
                )
            return f"{self._routine.name}. Ready when you are."
        return "Workout started. I'm listening."

    def _build_user_context(self) -> str:
        """Build user context string from handoff data."""
        parts: list[str] = []
        if self._handoff:
            if self._handoff.context_notes:
                parts.append("Notes: " + "; ".join(self._handoff.context_notes))
            if self._handoff.summary:
                parts.append(f"Pre-workout: {self._handoff.summary}")
        if self._routine:
            prs = []
            for block in self._routine.blocks:
                for step in block.steps:
                    if step.pr:
                        pr_parts = []
                        if step.pr.value_weight:
                            pr_parts.append(step.pr.value_weight)
                        if step.pr.value_reps:
                            pr_parts.append(f"{step.pr.value_reps} reps")
                        if pr_parts:
                            prs.append(f"{step.exercise_name}: {', '.join(pr_parts)}")
            if prs:
                parts.append("PRs: " + "; ".join(prs))
        return "\n".join(parts) if parts else ""

    async def _speak_clarification(self, text: str) -> None:
        """Speak a clarification message authored by the state_updater.

        Bypasses the responder LLM since state_updater already wrote the
        wording (asking the question or acknowledging resolution). Uses
        the same outbound TTS hook the greeting uses. Also appends the
        spoken text to history so subsequent turns have full context.
        """
        if not text:
            return
        if self._speak_fn:
            await self._speak_fn(text)
        else:
            logger.warning(
                "[CLARIFICATION] No _speak_fn configured — cannot speak: %s",
                text[:80],
            )
        self._history.append({"speaker": "ai", "text": text})

    def _get_current_exercise_from_text(self) -> Optional[str]:
        """Extract current exercise name from the canonical state buffer.

        Reads `_current_exercise_text` directly (the same field the
        state_updater writes and the STATE-CONTEXT log shows), instead of
        re-parsing the rendered `_workout_state_text` which doesn't always
        carry the `is_current` marker the parser looks for. This was the
        cause of the classifier seeing `current_exercise=none` even when
        an exercise was clearly in progress (see docs/VOICE_ASSIST_FIXES.md
        issue #80).
        """
        if not self._current_exercise_text:
            return None
        text = self._current_exercise_text.strip()
        if not text or text.lower() == "none" or text.lower().startswith("(none"):
            return None
        # Format is e.g. "Bench Press — target: 2 sets of 4 @ 80kg — set 1: in progress"
        # Take everything before the first " — " separator as the name.
        name = text.split(" — ", 1)[0].strip()
        return name or None

    def _is_echo(self, utterance: str) -> bool:
        """Detect if the utterance is an echo of the last AI message.

        Uses normalized word overlap. Returns True if >70% of AI words
        appear in the user utterance. Skips short AI messages (<3 words)
        to avoid false positives on "Got it" etc.
        """
        last_ai = self._get_last_ai_message()
        if not last_ai:
            return False

        def _normalize_words(text: str) -> set[str]:
            return set(re.sub(r"[^\w\s]", "", text.lower()).split())

        ai_words = _normalize_words(last_ai)
        user_words = _normalize_words(utterance)
        if not ai_words or len(ai_words) < 3:
            return False  # Too short to reliably detect echo
        overlap = len(ai_words & user_words) / len(ai_words)
        return overlap > 0.7

    def _get_exercise_progress(self) -> str:
        """Extract condensed exercise progress for the classifier.

        Reads from the canonical `_current_exercise_text` buffer (matches
        what STATE-CONTEXT shows). The state_updater encodes set progress
        as suffixes like "set 1: 7 reps (done), set 2: in progress"; we
        return the full text up to ~80 chars as the progress string. This
        is more useful to the classifier than the previous parsed
        rendition (which was empty whenever the parser couldn't find the
        `is_current` marker).
        """
        text = (self._current_exercise_text or "").strip()
        if not text or text.lower() == "none" or text.lower().startswith("(none"):
            return "(no exercise in progress)"
        return text[:120]

    def _get_service_status_info(self) -> Optional[str]:
        """Build status string for active services (timer, stopwatch)."""
        parts: list[str] = []

        if self._workout_state.active_timer:
            timer = self._workout_state.active_timer
            elapsed = (datetime.now(timezone.utc) - timer.started_at).total_seconds()
            remaining = max(0, timer.seconds - elapsed)
            if remaining <= 0:
                parts.append("Timer: DONE (time's up)")
            else:
                parts.append(f"Timer: {int(remaining)} seconds remaining out of {timer.seconds}s total")
        else:
            parts.append("Timer: no active timer")

        if self._workout_state.active_activity_timer:
            at = self._workout_state.active_activity_timer
            elapsed = (datetime.now(timezone.utc) - at.started_at).total_seconds()
            parts.append(
                f"Activity timer: {at.activity_name} running, "
                f"{int(elapsed)} seconds elapsed"
            )
        else:
            parts.append("Activity timer: not running")

        if self._workout_state.auto_rest_seconds:
            parts.append(
                f"Auto-rest preference: {self._workout_state.auto_rest_seconds}s "
                f"between sets"
            )

        return "\n".join(parts)

    def _get_last_ai_message(self) -> Optional[str]:
        for turn in reversed(self._history):
            if turn.get("speaker") == "ai":
                return turn.get("text")
        return None

    # Window size for the classifier's recent_turns context. Last N seconds
    # OR the last K turns, whichever is smaller. Old utterances add noise
    # without adding signal — per CLASSIFIER_PROMPT_v2.md design decision.
    _CLASSIFIER_RECENT_WINDOW_SECONDS = 60.0
    _CLASSIFIER_RECENT_MAX_TURNS = 7

    def _build_classifier_history(self) -> Optional[list[dict[str, Any]]]:
        """Return recent_turns for the classifier — last 60s, max 7 entries.

        Each entry carries timestamp_offset (seconds before now), speaker,
        text, and (for user turns) voice_band + classification labels.
        Returns None when the history is empty.
        """
        if not self._history:
            return None
        now = datetime.now(timezone.utc)
        cutoff = now.timestamp() - self._CLASSIFIER_RECENT_WINDOW_SECONDS

        recent: list[dict[str, Any]] = []
        for entry in reversed(self._history):
            ts = entry.get("timestamp")
            # Backwards-compat: older entries may lack timestamp; treat
            # them as recent enough to surface (they'll be capped by
            # MAX_TURNS anyway).
            if ts is not None:
                if ts.timestamp() < cutoff:
                    break
                offset_secs = int(now.timestamp() - ts.timestamp())
            else:
                offset_secs = 0
            recent.append({
                "speaker": entry.get("speaker"),
                "text": entry.get("text", ""),
                "timestamp_offset_secs": offset_secs,
                "voice_band": entry.get("voice_band"),
                "classification": entry.get("classification"),
            })
            if len(recent) >= self._CLASSIFIER_RECENT_MAX_TURNS:
                break

        # We iterated newest-first; flip so the prompt reads oldest-first.
        recent.reverse()
        return recent if recent else None

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------

    async def _add_to_history(
        self,
        speaker: str,
        text: str,
        classification: Optional[str] = None,
        voice_score: Optional[float] = None,
    ) -> None:
        # Each entry carries the wall-clock timestamp so the classifier
        # prompt can compute temporal offsets (interaction I1). For user
        # turns, also stash the voice_band derived from voice_score so the
        # classifier can weight temporal patterns by speaker confidence.
        entry: dict[str, Any] = {
            "speaker": speaker,
            "text": text,
            "timestamp": datetime.now(timezone.utc),
        }
        if classification:
            entry["classification"] = classification
        if speaker == "user":
            if voice_score is None:
                entry["voice_band"] = "n/a"
            elif voice_score >= 0.5:
                entry["voice_band"] = "CONFIDENT"
            else:
                entry["voice_band"] = "AMBIGUOUS"
        self._history.append(entry)

        asyncio.create_task(self._record_transcript(speaker, text, classification))

    async def _record_transcript(
        self,
        speaker: str,
        text: str,
        classification: Optional[str] = None,
    ) -> None:
        if self._db is None or self._conversation_id is None:
            return

        chunk = {
            "sequence_number": len(self._history),
            "speaker": speaker,
            "text": text,
            "timestamp": datetime.now(timezone.utc),
        }
        if classification:
            chunk["classification"] = classification

        def _sync_record():
            self._db["Conversation"].update_one(
                {"_id": self._conversation_id},
                {"$push": {"transcript": chunk}},
            )

        try:
            await asyncio.to_thread(_sync_record)
        except Exception:
            logger.debug("[WORKOUT-ENGINE] Transcript record failed", exc_info=True)

    # ------------------------------------------------------------------
    # Audio
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Helpers for state-diff event derivation
    # ------------------------------------------------------------------

    @staticmethod
    def _count_done_sets(current_exercise_text: str) -> int:
        """Count how many sets are marked '(done)' in the current_exercise text.

        State updater format examples:
            "Squats — target: 4 sets of 8 — set 1: 10 reps (done), set 2: in progress"
            "Squats — target: 4 sets of 8 — set 1: 10 reps (done), set 2: 8 (done)"
        """
        if not current_exercise_text:
            return 0
        return current_exercise_text.lower().count("(done)")

    def _block_index_for(self, exercise_name: Optional[str]) -> Optional[int]:
        """Find which routine block (by index) contains the given exercise.

        Returns None if no routine, no exercise, or no match. Case-insensitive
        substring match on exercise name (state updater names may have light
        normalization vs the routine canonical names).
        """
        if not self._routine or not exercise_name:
            return None
        target = exercise_name.strip().lower()
        if not target:
            return None
        for idx, block in enumerate(self._routine.blocks):
            for step in block.steps:
                if step.exercise_name.strip().lower() in target or target in step.exercise_name.strip().lower():
                    return idx
        return None

    async def _publish_error(self, code: str, message: str, recoverable: bool = True) -> None:
        """Publish a WorkoutErrorEvent so the UI emitter can forward
        a typed `ui.error` to Flutter."""
        try:
            from calorify.voice.pipeline.core.events import WorkoutErrorEvent
            await self._bus.publish(
                WorkoutErrorEvent(code=code, message=message, recoverable=recoverable)
            )
        except Exception:
            logger.exception("[WORKOUT-ENGINE] Failed to publish error event")

    async def _stop_activity_timer(self, *, reason: str) -> None:
        """Stop the active activity timer, publish ActivityTimerStoppedEvent,
        clear state. The UIEventEmitter forwards the event as
        ``timer.activity_stopped`` and speaks the duration in both modes."""
        timer = self._workout_state.active_activity_timer
        if timer is None:
            return
        duration_seconds = max(0, int(
            (datetime.now(timezone.utc) - timer.started_at).total_seconds()
        ))
        await self._bus.publish(ActivityTimerStoppedEvent(
            activity_id=timer.activity_id,
            activity_name=timer.activity_name,
            duration_seconds=duration_seconds,
        ))
        self._workout_state.active_activity_timer = None
        logger.info(
            "[ENGINE] activity timer stopped: %s = %ds (reason=%s)",
            timer.activity_name, duration_seconds, reason,
        )
