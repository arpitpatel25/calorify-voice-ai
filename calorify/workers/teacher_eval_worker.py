"""
Teacher Eval Worker — SQS-triggered Lambda that runs the teacher LLM over
captured classifier / state_updater traces.

Message format (from EvalCaptureService on EC2):
    {
      "trace_id": "<mongo _id>",
      "stage": "classifier" | "state_updater",
      "user_id": "...",
      "conversation_id": "..."
    }

For each message:
  1. Fetch the trace from Mongo.
  2. Load the stage-specific TEACHER_SPEC.md from the package.
  3. Render the teacher prompt with spec + trace payload.
  4. Call the configured teacher LLM with structured output.
  5. Persist a TeacherJudgment, mark the trace teacher_evaluated.

Idempotency: if the trace already has teacher_evaluated=True or a
TeacherJudgment with this trace_id already exists, skip — SQS may
redeliver. The TeacherJudgment.trace_id index is unique so a duplicate
insert would surface as a DatabaseError; we catch and treat as already-
processed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

from calorify.app.eval.repository import (
    TeacherJudgmentRepository,
    repository_for_stage,
)
from calorify.app.eval.schema import (
    FailureCategory,
    TeacherEvalLLMResponse,
    TeacherJudgment,
    TraceStage,
    Verdict,
)
from calorify.core.config import settings
from calorify.core.database import get_db
from calorify.core.exceptions import DatabaseError
from calorify.core.llm import get_llm_provider

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    force=True,
)
logger = logging.getLogger(__name__)


# Specs live in the package so they get bundled into the Lambda image.
_SPECS_DIR = Path(__file__).parent.parent / "app" / "eval" / "specs"


def _load_spec(stage: TraceStage) -> tuple[str, str]:
    """Read the spec markdown for the stage and return (text, short_sha)."""
    if stage == TraceStage.CLASSIFIER:
        path = _SPECS_DIR / "classifier.md"
    elif stage == TraceStage.STATE_UPDATER:
        path = _SPECS_DIR / "state_updater.md"
    else:
        raise ValueError(f"No spec for stage {stage}")
    text = path.read_text(encoding="utf-8")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return text, sha


def _build_messages(spec_text: str, trace_payload: dict[str, Any]) -> list[dict[str, str]]:
    """Render the teacher messages: spec as system, trace JSON as user.

    The spec defines the task; the trace is the case under review. Putting
    the trace in the user role keeps the (cacheable) spec stable across
    every teacher call.
    """
    user_msg = (
        "Here is the captured trace to evaluate. Apply the spec rigorously.\n\n"
        "```json\n"
        + json.dumps(trace_payload, indent=2, default=str)
        + "\n```"
    )
    return [
        {"role": "system", "content": spec_text},
        {"role": "user", "content": user_msg},
    ]


def _evaluate_trace(trace_id: str, stage: TraceStage) -> dict[str, Any]:
    """Run the teacher pipeline for one trace. Returns a small result dict
    for the SQS batch response."""
    db = get_db()
    trace_repo = repository_for_stage(stage, db)
    judgment_repo = TeacherJudgmentRepository(db)

    # Idempotency: if a judgment already exists for this trace, skip.
    existing = judgment_repo.get_by_trace_id(trace_id)
    if existing is not None:
        logger.info("[TEACHER-EVAL] Trace %s already judged (%s) — skipping",
                    trace_id, existing.id)
        return {"success": True, "skipped": True, "trace_id": trace_id}

    trace = trace_repo.get_by_id(trace_id)
    if trace is None:
        logger.warning("[TEACHER-EVAL] Trace %s not found (TTL'd or deleted?) — dropping",
                       trace_id)
        return {"success": False, "trace_id": trace_id, "error": "trace_not_found"}

    spec_text, spec_sha = _load_spec(stage)

    # Compose the payload the teacher sees. We do NOT include teacher-
    # managed fields — the teacher should only see what the stage saw,
    # plus the stage's output, plus join keys for context.
    trace_payload = {
        "stage": stage.value,
        "prompt_sha": trace.prompt_sha,
        "model_id": trace.model_id,
        "model_provider": trace.model_provider,
        "latency_ms": trace.latency_ms,
        "input_variables": trace.input_variables,
        "system_prompt": trace.system_prompt,
        "user_message": trace.user_message,
        "output": trace.output,
    }

    messages = _build_messages(spec_text, trace_payload)

    provider = get_llm_provider(settings.VOICE_TEACHER_PROVIDER)
    t0 = time.monotonic()
    try:
        teacher_resp = provider.complete_structured(
            messages=messages,
            response_model=TeacherEvalLLMResponse,
            model=settings.VOICE_TEACHER_MODEL,
        )
    except Exception as exc:
        logger.exception("[TEACHER-EVAL] LLM call failed for trace %s", trace_id)
        return {"success": False, "trace_id": trace_id, "error": str(exc)}

    elapsed_ms = (time.monotonic() - t0) * 1000.0

    # Coerce — the LLM provider should already return TeacherEvalLLMResponse,
    # but be defensive in case a future provider returns a raw dict.
    if isinstance(teacher_resp, dict):
        teacher_resp = TeacherEvalLLMResponse.model_validate(teacher_resp)

    judgment = TeacherJudgment(
        trace_id=trace_id,
        stage=stage,
        user_id=trace.user_id,
        conversation_id=trace.conversation_id,
        teacher_model=settings.VOICE_TEACHER_MODEL,
        teacher_spec_sha=spec_sha,
        target_prompt_sha=trace.prompt_sha,
        teacher_latency_ms=elapsed_ms,
        verdict=teacher_resp.verdict,
        confidence=teacher_resp.confidence,
        failure_category=teacher_resp.failure_category,
        failure_subcategory=teacher_resp.failure_subcategory,
        attribution=teacher_resp.attribution,
        reasoning=teacher_resp.reasoning,
        suggestion=teacher_resp.suggestion,
    )

    try:
        judgment_id = judgment_repo.create(judgment)
    except DatabaseError as exc:
        # Likely a duplicate key on the unique trace_id index — concurrent
        # processing or a redeliver after the prior run got past evaluate
        # but before mark_teacher_evaluated. Treat as already-handled.
        logger.info("[TEACHER-EVAL] Judgment for trace %s already exists (race): %s",
                    trace_id, exc)
        return {"success": True, "skipped": True, "trace_id": trace_id}

    trace_repo.mark_teacher_evaluated(trace_id, judgment_id)

    logger.info(
        "[TEACHER-EVAL] trace=%s stage=%s verdict=%s failure=%s teacher_latency_ms=%.0f judgment_id=%s",
        trace_id,
        stage.value,
        judgment.verdict.value,
        judgment.failure_category.value,
        elapsed_ms,
        judgment_id,
    )
    return {
        "success": True,
        "trace_id": trace_id,
        "judgment_id": judgment_id,
        "verdict": judgment.verdict.value,
        "failure_category": judgment.failure_category.value,
    }


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """SQS-triggered Lambda entry point.

    Processes one trace per SQS record. We rely on SQS batchSize=1 in the
    serverless config so a single failure doesn't poison a batch — each
    message stands alone.
    """
    if not settings.VOICE_TEACHER_ENABLED:
        logger.info("[TEACHER-EVAL] Disabled (VOICE_TEACHER_ENABLED=false) — dropping batch")
        return {"results": []}

    results: list[dict[str, Any]] = []

    for record in event.get("Records", []):
        try:
            body = json.loads(record["body"])
        except Exception:
            logger.exception("[TEACHER-EVAL] Malformed SQS body — dropping record")
            results.append({"success": False, "error": "malformed_body"})
            continue

        trace_id = body.get("trace_id")
        stage_str = body.get("stage")
        if not trace_id or not stage_str:
            logger.warning("[TEACHER-EVAL] Missing trace_id or stage in body: %s", body)
            results.append({"success": False, "error": "missing_fields"})
            continue

        try:
            stage = TraceStage(stage_str)
        except ValueError:
            logger.warning("[TEACHER-EVAL] Unknown stage %r — dropping", stage_str)
            results.append({"success": False, "error": "unknown_stage", "stage": stage_str})
            continue

        try:
            result = _evaluate_trace(trace_id, stage)
            results.append(result)
        except Exception:
            # Catch-all so one bad trace doesn't take down the worker.
            # SQS will redeliver per its visibility timeout; idempotency
            # logic above will skip on the second try if a judgment landed.
            logger.exception("[TEACHER-EVAL] Unhandled exception for trace %s", trace_id)
            results.append({"success": False, "trace_id": trace_id, "error": "unhandled_exception"})

    return {"results": results}
