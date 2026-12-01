"""Eval schemas — trace records and teacher judgments.

Three collections back this module:

  ClassifierTrace      — one document per classifier.classify() call.
  StateUpdaterTrace    — one document per state_updater.process_utterance() call.
  TeacherJudgment      — teacher LLM's structured verdict over a trace.

Traces are operational telemetry. They deliberately do NOT inherit BaseEvent
— there's no module / event_date / logged_via concept here. They carry their
own minimal base (TraceBase) with TTL-friendly created_at.

The teacher reads a trace, applies the corresponding TEACHER_SPEC, and writes
a TeacherJudgment whose ``trace_id`` joins back to the source trace. The
review workflow lives entirely on the TeacherJudgment document via the
``review_status`` field — no separate review system needed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ===========================================================================
# Trace records — captured input + output of an LLM stage invocation
# ===========================================================================


class TraceStage(str, Enum):
    """Which pipeline stage produced the trace."""

    CLASSIFIER = "classifier"
    STATE_UPDATER = "state_updater"


class TraceBase(BaseModel):
    """Common shape for ClassifierTrace and StateUpdaterTrace.

    ``input_variables`` carries the structured per-variable inputs (the form
    they had BEFORE being interpolated into the system prompt). This is what
    enables the teacher to do per-element attribution rather than reasoning
    over a flat prompt blob.

    ``system_prompt`` and ``user_message`` carry the actually-sent message
    contents — useful as ground truth when debugging the rendering.
    """

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
        # ``model_id`` / ``model_provider`` collide with pydantic's
        # ``model_*`` protected namespace — silence the warning, we want
        # these names.
        protected_namespaces=(),
    )

    id: Optional[str] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=_utcnow)

    # Join keys
    user_id: str
    conversation_id: str
    turn_index: int  # turn number within the conversation

    # Stage identity + version pairing — TEACHER_SPEC drift detection joins
    # on prompt_sha so judgments produced against a stale spec can be flagged.
    stage: TraceStage
    prompt_sha: str  # short SHA of the prompt source file's content at capture time

    # Model call metadata
    model_id: str
    model_provider: str
    latency_ms: float

    # Structured per-variable input (the dict that was format()'d into the prompt)
    input_variables: Dict[str, Any] = Field(default_factory=dict)

    # Rendered messages actually sent to the model
    system_prompt: str
    user_message: str

    # Raw structured output the model returned (serialized to dict)
    output: Dict[str, Any] = Field(default_factory=dict)

    # Teacher linkage — set when the teacher worker writes a judgment
    teacher_evaluated: bool = False
    teacher_judgment_id: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=False, exclude={"id"})
        if self.id is not None:
            data["_id"] = ObjectId(self.id)
        # Enum to string
        data["stage"] = self.stage.value
        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> "TraceBase":
        if doc is None:
            raise ValueError("Cannot construct trace from None document")
        data = dict(doc)
        if "_id" in data:
            data["_id"] = str(data["_id"])
        return cls.model_validate(data)


class ClassifierTrace(TraceBase):
    """Captured invocation of the workout turn classifier."""

    stage: TraceStage = TraceStage.CLASSIFIER


class StateUpdaterTrace(TraceBase):
    """Captured invocation of the workout state updater."""

    stage: TraceStage = TraceStage.STATE_UPDATER


# ===========================================================================
# Teacher judgment — the eval verdict over a single trace
# ===========================================================================


class Verdict(str, Enum):
    """Teacher's top-line judgment on whether the stage handled the input
    correctly per its spec."""

    CORRECT = "correct"
    INCORRECT = "incorrect"
    UNCERTAIN = "uncertain"


class FailureCategory(str, Enum):
    """When verdict is INCORRECT, this is the root cause bucket.

    The taxonomy is deliberately three-way (not just instruction/context):
    a strong reasoning model used as the live stage can still fail on hard
    cases the prompt and context cover correctly — that's MODEL_CAPABILITY.
    Conflating it with INSTRUCTION leads to over-engineering the prompt
    to paper over a model ceiling.
    """

    NONE = "none"  # used when verdict is CORRECT
    INSTRUCTION = "instruction"  # prompt rule / step / structural issue
    CONTEXT = "context"  # input variable missing, misleading, or weighted wrong
    MODEL_CAPABILITY = "model_capability"  # prompt+context fine, model couldn't reason


class ElementInfluence(str, Enum):
    """How a single input variable contributed to the model's decision."""

    HELPED = "helped"  # pushed the model toward the correct decision
    HURT = "hurt"  # pushed the model toward an incorrect decision
    NEUTRAL = "neutral"  # didn't materially affect this decision


class ElementAttribution(BaseModel):
    """Per-variable analysis. Teacher must produce one entry per input
    variable in the trace (no element silently skipped — that's the whole
    point of capturing input_variables structurally)."""

    name: str  # variable name, matches a key in TraceBase.input_variables
    weight: int = Field(
        ge=0,
        le=10,
        description="0 = irrelevant to this decision; 10 = decisive",
    )
    influence: ElementInfluence
    reasoning: str  # 1-2 sentences explaining why this weight + influence


class SuggestionTarget(str, Enum):
    """What kind of change the teacher is suggesting."""

    PROMPT_STEP = "prompt_step"  # specific step/rule in the prompt
    PROMPT_TAXONOMY = "prompt_taxonomy"  # add/remove a category
    CONTEXT = "context"  # add/remove/restructure an input variable
    MODEL = "model"  # change model or reasoning effort
    NONE = "none"  # no suggestion (verdict CORRECT or UNCERTAIN)


class TeacherSuggestion(BaseModel):
    """Structured suggestion. Free-form prose lives in ``specific_change``
    and ``rationale``, but the ``target`` keeps it actionable."""

    target: SuggestionTarget
    specific_change: str
    rationale: str


class ReviewStatus(str, Enum):
    """Lifecycle of a judgment from the human reviewer's perspective."""

    NEW = "new"
    TRIAGED = "triaged"  # reviewer looked at it
    AGREED = "agreed"  # reviewer agreed with the teacher
    DISAGREED = "disagreed"  # reviewer thinks the teacher got it wrong
    FIXED = "fixed"  # a code/prompt change was made in response
    DISMISSED = "dismissed"  # noted but no action


# Structured output schema for the teacher LLM call — subset of TeacherJudgment
# without the worker-managed metadata fields. Keeping it separate so the
# response_schema sent to OpenAI is minimal and stable.
class TeacherEvalLLMResponse(BaseModel):
    """Structured output the teacher LLM produces per trace."""

    verdict: Verdict
    confidence: float = Field(ge=0.0, le=1.0)
    failure_category: FailureCategory
    failure_subcategory: Optional[str] = None
    attribution: List[ElementAttribution] = Field(default_factory=list)
    reasoning: str
    suggestion: Optional[TeacherSuggestion] = None


class TeacherJudgment(BaseModel):
    """Teacher LLM's evaluation of a single trace, persisted to Mongo."""

    model_config = ConfigDict(
        populate_by_name=True,
        use_enum_values=False,
        arbitrary_types_allowed=True,
        # ``model_id`` / ``model_provider`` collide with pydantic's
        # ``model_*`` protected namespace — silence the warning, we want
        # these names.
        protected_namespaces=(),
    )

    id: Optional[str] = Field(default=None, alias="_id")
    created_at: datetime = Field(default_factory=_utcnow)

    # Trace linkage
    trace_id: str
    stage: TraceStage
    user_id: str  # denormalized from the trace for review-queue filtering
    conversation_id: str  # ditto

    # Teacher identity + version pairing
    teacher_model: str
    teacher_spec_sha: str  # SHA of the TEACHER_SPEC at evaluation time
    target_prompt_sha: str  # SHA of the stage's prompt the trace was against
    teacher_latency_ms: float

    # Verdict + diagnostics (mirrors TeacherEvalLLMResponse plus meta)
    verdict: Verdict
    confidence: float = Field(ge=0.0, le=1.0)
    failure_category: FailureCategory
    failure_subcategory: Optional[str] = None
    attribution: List[ElementAttribution] = Field(default_factory=list)
    reasoning: str
    suggestion: Optional[TeacherSuggestion] = None

    # Review workflow
    review_status: ReviewStatus = ReviewStatus.NEW
    reviewer_notes: Optional[str] = None

    def to_mongo(self) -> dict[str, Any]:
        data = self.model_dump(by_alias=False, exclude={"id"})
        if self.id is not None:
            data["_id"] = ObjectId(self.id)
        # Enums -> raw strings
        data["stage"] = self.stage.value
        data["verdict"] = self.verdict.value
        data["failure_category"] = self.failure_category.value
        data["review_status"] = self.review_status.value
        for att in data.get("attribution", []):
            inf = att.get("influence")
            if hasattr(inf, "value"):
                att["influence"] = inf.value
        sug = data.get("suggestion")
        if sug:
            tgt = sug.get("target")
            if hasattr(tgt, "value"):
                sug["target"] = tgt.value
        return data

    @classmethod
    def from_mongo(cls, doc: dict[str, Any]) -> "TeacherJudgment":
        if doc is None:
            raise ValueError("Cannot construct judgment from None document")
        data = dict(doc)
        if "_id" in data:
            data["_id"] = str(data["_id"])
        return cls.model_validate(data)
