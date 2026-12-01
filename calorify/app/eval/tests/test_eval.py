"""Unit tests for the eval module — schemas, capture, worker.

Mongo and SQS are mocked. These tests verify the wiring + failure
behavior; integration with real Mongo / SQS / OpenAI is verified via the
end-to-end test call after deploy.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from calorify.app.eval.capture import (
    EvalCaptureService,
    StageCallMeta,
    make_capture_service,
)
from calorify.app.eval.schema import (
    ClassifierTrace,
    ElementAttribution,
    ElementInfluence,
    FailureCategory,
    ReviewStatus,
    StateUpdaterTrace,
    SuggestionTarget,
    TeacherEvalLLMResponse,
    TeacherJudgment,
    TeacherSuggestion,
    TraceStage,
    Verdict,
)


# ===========================================================================
# Schema round-trip tests
# ===========================================================================


class TestSchemaRoundTrip:
    def test_classifier_trace_to_mongo_from_mongo(self):
        trace = ClassifierTrace(
            user_id="u1",
            conversation_id="c1",
            turn_index=3,
            prompt_sha="abc123",
            model_id="gpt-test",
            model_provider="OpenAIProvider",
            latency_ms=123.4,
            input_variables={"utterance": "hi", "voice_band": "CONFIDENT"},
            system_prompt="...prompt...",
            user_message="hi",
            output={"classes": ["ignore"], "confidence": 0.9, "reasoning": "Step 7"},
        )
        doc = trace.to_mongo()
        # stage enum should be serialized to its string value
        assert doc["stage"] == "classifier"
        # _id should be absent when id is None
        assert "_id" not in doc

        # Round-trip with a fake _id
        from bson import ObjectId
        doc["_id"] = ObjectId()
        restored = ClassifierTrace.from_mongo(doc)
        assert restored.user_id == "u1"
        assert restored.turn_index == 3
        assert restored.stage == TraceStage.CLASSIFIER
        assert restored.id is not None

    def test_state_updater_trace_default_stage(self):
        trace = StateUpdaterTrace(
            user_id="u1",
            conversation_id="c1",
            turn_index=1,
            prompt_sha="def456",
            model_id="gpt-test",
            model_provider="OpenAIProvider",
            latency_ms=200.0,
            input_variables={},
            system_prompt="",
            user_message="",
            output={},
        )
        assert trace.stage == TraceStage.STATE_UPDATER

    def test_teacher_judgment_serializes_nested_enums(self):
        judgment = TeacherJudgment(
            trace_id="trace1",
            stage=TraceStage.CLASSIFIER,
            user_id="u1",
            conversation_id="c1",
            teacher_model="gpt-5.5-reasoning",
            teacher_spec_sha="spec123",
            target_prompt_sha="abc123",
            teacher_latency_ms=500.0,
            verdict=Verdict.INCORRECT,
            confidence=0.85,
            failure_category=FailureCategory.INSTRUCTION,
            failure_subcategory="Step 5 vocabulary gate",
            attribution=[
                ElementAttribution(
                    name="utterance", weight=10,
                    influence=ElementInfluence.HELPED,
                    reasoning="utterance contained the question",
                ),
            ],
            reasoning="Long teacher reasoning text...",
            suggestion=TeacherSuggestion(
                target=SuggestionTarget.PROMPT_STEP,
                specific_change="Change Step 5 to ...",
                rationale="because ...",
            ),
        )
        doc = judgment.to_mongo()
        # All nested enums should be string-valued
        assert doc["stage"] == "classifier"
        assert doc["verdict"] == "incorrect"
        assert doc["failure_category"] == "instruction"
        assert doc["review_status"] == "new"
        assert doc["attribution"][0]["influence"] == "helped"
        assert doc["suggestion"]["target"] == "prompt_step"


# ===========================================================================
# Capture service
# ===========================================================================


@pytest.fixture
def mock_db():
    return MagicMock()


class TestMakeCaptureService:
    def test_returns_none_when_disabled(self, mock_db):
        with patch("calorify.app.eval.capture.settings") as s:
            s.VOICE_TEACHER_ENABLED = False
            svc = make_capture_service(
                db=mock_db, user_id="u1", conversation_id="c1"
            )
            assert svc is None

    def test_returns_none_when_missing_prereqs(self):
        with patch("calorify.app.eval.capture.settings") as s:
            s.VOICE_TEACHER_ENABLED = True
            assert make_capture_service(db=None, user_id="u1", conversation_id="c1") is None
            assert make_capture_service(db=MagicMock(), user_id="", conversation_id="c1") is None
            assert make_capture_service(db=MagicMock(), user_id="u1", conversation_id="") is None

    def test_constructs_when_enabled(self, mock_db):
        with patch("calorify.app.eval.capture.settings") as s:
            s.VOICE_TEACHER_ENABLED = True
            svc = make_capture_service(db=mock_db, user_id="u1", conversation_id="c1")
            assert svc is not None
            assert isinstance(svc, EvalCaptureService)


class TestEvalCaptureService:
    @pytest.fixture
    def service(self, mock_db):
        # Patch the prompt SHA helpers to avoid importing the real prompts
        with patch("calorify.app.eval.capture.get_classifier_prompt_sha", return_value="cls123"), \
             patch("calorify.app.eval.capture.get_state_updater_prompt_sha", return_value="su456"):
            yield EvalCaptureService(mock_db, user_id="u1", conversation_id="c1")

    def test_capture_classifier_persists_and_enqueues(self, service, mock_db):
        # Stub the repo's create() to return a synthetic ObjectId string
        mock_repo = MagicMock()
        mock_repo.create.return_value = "fake_trace_id_001"
        service._classifier_repo = mock_repo

        # Stub the SQS client
        mock_sqs = MagicMock()
        service._sqs = mock_sqs

        meta = StageCallMeta(
            input_variables={"utterance": "hi"},
            system_prompt="sysprompt",
            user_message="hi",
            model_id="gpt-test",
            model_provider="OpenAIProvider",
            latency_ms=120.0,
            output={"classes": ["ignore"], "confidence": 0.9, "reasoning": "Step 7"},
        )

        async def run():
            with patch("calorify.app.eval.capture.settings") as s:
                s.TEACHER_EVAL_QUEUE_URL = "https://sqs.example/q.fifo"
                with patch.object(service, "get_classifier_prompt_sha" if False else "_sqs_client", return_value=mock_sqs):
                    # Direct invocation of the async method (skipping the
                    # fire-and-forget wrapper) for deterministic assertions.
                    await service._capture_classifier_async(meta, turn_index=2)

        asyncio.run(run())

        # Trace persisted
        assert mock_repo.create.called
        trace_arg = mock_repo.create.call_args[0][0]
        assert isinstance(trace_arg, ClassifierTrace)
        assert trace_arg.user_id == "u1"
        assert trace_arg.turn_index == 2
        # SQS enqueue happened
        assert mock_sqs.send_message.called
        kwargs = mock_sqs.send_message.call_args.kwargs
        assert kwargs["queue_url"] == "https://sqs.example/q.fifo"
        body = kwargs["message_body"]
        assert body["trace_id"] == "fake_trace_id_001"
        assert body["stage"] == "classifier"

    def test_capture_swallows_repo_errors(self, service):
        """A Mongo write failure must NOT propagate — eval is best-effort."""
        mock_repo = MagicMock()
        mock_repo.create.side_effect = RuntimeError("simulated mongo down")
        service._classifier_repo = mock_repo

        meta = StageCallMeta(model_id="gpt-test", model_provider="prov")

        async def run():
            # Should not raise
            await service._capture_classifier_async(meta, turn_index=1)

        with pytest.raises(RuntimeError):
            # _capture_classifier_async itself does NOT swallow — the
            # fire-and-forget wrapper does. So calling the inner method
            # directly should still raise.
            asyncio.run(run())

    def test_fire_and_forget_swallows_errors(self, service):
        """The public capture_classifier method must never raise."""
        mock_repo = MagicMock()
        mock_repo.create.side_effect = RuntimeError("simulated mongo down")
        service._classifier_repo = mock_repo

        meta = StageCallMeta(model_id="gpt-test", model_provider="prov")

        async def run():
            # Must not raise even though the inner coroutine will fail
            service.capture_classifier(meta, turn_index=1)
            # Yield once so the background task gets to run
            await asyncio.sleep(0.01)

        # No exception escapes
        asyncio.run(run())
