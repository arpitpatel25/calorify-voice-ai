"""Capture service — persists traces and enqueues teacher-eval jobs.

This module is the single integration point the voice service (EC2) talks to.
Classifier and state_updater hand it a ``StageCallMeta`` after each LLM call;
the service writes a trace document to Mongo and drops a job on the
``TEACHER_EVAL_QUEUE`` for the worker Lambda to pick up.

All operations are best-effort and **never raise** into the caller. Eval is a
side-channel — it must never disturb the live voice loop. Failures are logged
and dropped.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional

from pymongo.database import Database

from calorify.app.eval.repository import (
    ClassifierTraceRepository,
    StateUpdaterTraceRepository,
)
from calorify.app.eval.schema import (
    ClassifierTrace,
    StateUpdaterTrace,
    TraceStage,
)
from calorify.core.config import settings
from calorify.core.queue import SQSClient

logger = logging.getLogger(__name__)


def _short_sha(text: str) -> str:
    """12-char SHA-256 prefix — enough collision resistance for prompt
    version pairing while staying eyeball-friendly in logs."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# Module-level computed once at import; refreshed on every voice service
# deploy because the imports re-execute. If the prompt strings change, the
# SHA changes — that's what the teacher uses to detect spec drift.
_CLASSIFIER_PROMPT_SHA: Optional[str] = None
_STATE_UPDATER_PROMPT_SHA: Optional[str] = None


def get_classifier_prompt_sha() -> str:
    """Lazy because the classifier module imports the eval module via the
    engine — circular import risk if we compute at module load. Lazy
    compute + cache solves it."""
    global _CLASSIFIER_PROMPT_SHA
    if _CLASSIFIER_PROMPT_SHA is None:
        from calorify.voice.workout.classifier import CLASSIFIER_SYSTEM_PROMPT
        _CLASSIFIER_PROMPT_SHA = _short_sha(CLASSIFIER_SYSTEM_PROMPT)
    return _CLASSIFIER_PROMPT_SHA


def get_state_updater_prompt_sha() -> str:
    global _STATE_UPDATER_PROMPT_SHA
    if _STATE_UPDATER_PROMPT_SHA is None:
        from calorify.voice.workout.state_updater import SYSTEM_PROMPT
        _STATE_UPDATER_PROMPT_SHA = _short_sha(SYSTEM_PROMPT)
    return _STATE_UPDATER_PROMPT_SHA


# ===========================================================================
# Metadata payload — what the stage hands to the capture sink
# ===========================================================================


@dataclass
class StageCallMeta:
    """Everything the capture service needs to record one LLM call.

    The stage (classifier or state_updater) builds this after its LLM call
    returns and hands it to a sink callback set up by the engine. The stage
    itself remains unaware of Mongo, SQS, or the eval module — it just
    populates this dataclass.
    """

    # Structured per-variable inputs (the dict format()'d into the prompt)
    input_variables: Dict[str, Any] = field(default_factory=dict)
    # Rendered messages actually sent to the model
    system_prompt: str = ""
    user_message: str = ""
    # Model call metadata
    model_id: str = ""
    model_provider: str = ""
    latency_ms: float = 0.0
    # Structured output the model returned (serialized to dict)
    output: Dict[str, Any] = field(default_factory=dict)


# Convenience type alias for the engine
CaptureSink = Callable[[StageCallMeta], None]


# ===========================================================================
# Capture service
# ===========================================================================


class EvalCaptureService:
    """Builds trace documents and enqueues teacher jobs.

    One instance per WorkoutEngine (per session). Holds the db handle,
    the user/conversation join keys, and a lazily-initialised SQS client.
    """

    def __init__(
        self,
        db: Database,
        *,
        user_id: str,
        conversation_id: str,
    ) -> None:
        self._db = db
        self._user_id = user_id
        self._conversation_id = conversation_id
        self._sqs: Optional[SQSClient] = None
        self._classifier_repo: Optional[ClassifierTraceRepository] = None
        self._state_repo: Optional[StateUpdaterTraceRepository] = None

    # -- public capture API -------------------------------------------------

    def capture_classifier(self, meta: StageCallMeta, turn_index: int) -> None:
        """Schedule a fire-and-forget capture of a classifier call.

        Safe to call from any async context. The actual work runs as a
        background task and any failure is swallowed (logged, not raised).
        """
        self._fire_and_forget(
            self._capture_classifier_async(meta, turn_index),
            label="classifier",
        )

    def capture_state_updater(self, meta: StageCallMeta, turn_index: int) -> None:
        """Schedule a fire-and-forget capture of a state_updater call."""
        self._fire_and_forget(
            self._capture_state_updater_async(meta, turn_index),
            label="state_updater",
        )

    # -- internals ----------------------------------------------------------

    def _fire_and_forget(self, coro: Awaitable[None], *, label: str) -> None:
        """Spawn coroutine on the current loop with error suppression."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No running loop — caller isn't in an async context. Shouldn't
            # happen since we're called from the engine's async path, but
            # be defensive: just drop the capture.
            logger.warning("[EVAL] No running loop for %s capture — skipped", label)
            return

        task = loop.create_task(coro)

        def _done(t: asyncio.Task) -> None:
            # Retrieve the exception so asyncio doesn't print
            # "Task exception was never retrieved" warnings.
            exc = t.exception()
            if exc is not None:
                logger.warning("[EVAL] %s capture failed: %s", label, exc)

        task.add_done_callback(_done)

    async def _capture_classifier_async(
        self, meta: StageCallMeta, turn_index: int
    ) -> None:
        trace = ClassifierTrace(
            user_id=self._user_id,
            conversation_id=self._conversation_id,
            turn_index=turn_index,
            prompt_sha=get_classifier_prompt_sha(),
            model_id=meta.model_id,
            model_provider=meta.model_provider,
            latency_ms=meta.latency_ms,
            input_variables=meta.input_variables,
            system_prompt=meta.system_prompt,
            user_message=meta.user_message,
            output=meta.output,
        )
        trace_id = self._classifier_repository().create(trace)
        self._enqueue_teacher_job(trace_id, TraceStage.CLASSIFIER)
        logger.info(
            "[EVAL] Persisted classifier trace %s (turn=%d, conv=%s)",
            trace_id,
            turn_index,
            self._conversation_id,
        )

    async def _capture_state_updater_async(
        self, meta: StageCallMeta, turn_index: int
    ) -> None:
        trace = StateUpdaterTrace(
            user_id=self._user_id,
            conversation_id=self._conversation_id,
            turn_index=turn_index,
            prompt_sha=get_state_updater_prompt_sha(),
            model_id=meta.model_id,
            model_provider=meta.model_provider,
            latency_ms=meta.latency_ms,
            input_variables=meta.input_variables,
            system_prompt=meta.system_prompt,
            user_message=meta.user_message,
            output=meta.output,
        )
        trace_id = self._state_repository().create(trace)
        self._enqueue_teacher_job(trace_id, TraceStage.STATE_UPDATER)
        logger.info(
            "[EVAL] Persisted state_updater trace %s (turn=%d, conv=%s)",
            trace_id,
            turn_index,
            self._conversation_id,
        )

    def _enqueue_teacher_job(self, trace_id: str, stage: TraceStage) -> None:
        if not settings.TEACHER_EVAL_QUEUE_URL:
            logger.warning(
                "[EVAL] TEACHER_EVAL_QUEUE_URL unset — trace %s persisted "
                "but no eval job enqueued",
                trace_id,
            )
            return
        try:
            self._sqs_client().send_message(
                queue_url=settings.TEACHER_EVAL_QUEUE_URL,
                message_body={
                    "trace_id": trace_id,
                    "stage": stage.value,
                    "user_id": self._user_id,
                    "conversation_id": self._conversation_id,
                },
                # Per-user serialisation — matches the existing FIFO pattern
                # in core/queue.py. Per-trace dedup so retries don't double-
                # enqueue.
                message_group_id=self._user_id,
                message_deduplication_id=f"trace:{trace_id}",
            )
        except Exception as exc:
            # The trace is still persisted in Mongo; the worker can also
            # sweep by teacher_evaluated=False as a safety net. So losing
            # an SQS message isn't catastrophic.
            logger.warning(
                "[EVAL] Failed to enqueue teacher job for trace %s: %s",
                trace_id,
                exc,
            )

    def _sqs_client(self) -> SQSClient:
        if self._sqs is None:
            self._sqs = SQSClient()
        return self._sqs

    def _classifier_repository(self) -> ClassifierTraceRepository:
        if self._classifier_repo is None:
            self._classifier_repo = ClassifierTraceRepository(self._db)
        return self._classifier_repo

    def _state_repository(self) -> StateUpdaterTraceRepository:
        if self._state_repo is None:
            self._state_repo = StateUpdaterTraceRepository(self._db)
        return self._state_repo


# ===========================================================================
# Engine-facing factory
# ===========================================================================


def make_capture_service(
    *,
    db: Optional[Database],
    user_id: Optional[str],
    conversation_id: Optional[str],
) -> Optional[EvalCaptureService]:
    """Construct an EvalCaptureService when all prerequisites are present
    AND the master switch is on. Returns ``None`` otherwise — callers can
    treat ``None`` as "capture disabled, skip" without conditional logic
    sprinkled through the engine.
    """
    if not settings.VOICE_TEACHER_ENABLED:
        return None
    if db is None or not user_id or not conversation_id:
        logger.info(
            "[EVAL] Capture not initialised — missing prerequisites "
            "(db=%s, user_id=%s, conversation_id=%s)",
            "set" if db is not None else "unset",
            "set" if user_id else "unset",
            "set" if conversation_id else "unset",
        )
        return None
    return EvalCaptureService(db, user_id=user_id, conversation_id=conversation_id)
