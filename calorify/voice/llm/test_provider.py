"""Manual test script for the LLM provider.

Run: python -m calorify.voice.llm.test_provider

Tests all three capabilities:
1. complete() — basic text completion
2. structured_output() — Pydantic schema parsing
3. stream_with_tools() — streaming + function calling
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from enum import Enum
from typing import Optional

from pydantic import BaseModel

from calorify.voice.llm import create_llm_provider
from calorify.voice.llm.openai_provider import MODEL_CAPABLE, MODEL_FAST

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Test schemas
# ------------------------------------------------------------------


class ClassificationType(str, Enum):
    SILENT_LOG = "silent_log"
    FIXED_RESPONSE = "fixed_response"
    NEEDS_LLM = "needs_llm"
    IGNORE = "ignore"


class ClassifierResponse(BaseModel):
    """Test schema mimicking the workout classifier output."""
    classes: list[ClassificationType]
    confidence: float
    reasoning: str


class WorkoutEntry(BaseModel):
    detail: Optional[str] = None
    reps: Optional[int] = None
    weight: Optional[str] = None
    duration_seconds: Optional[float] = None
    distance: Optional[str] = None
    rpe: Optional[float] = None


class LoggingLLMResponse(BaseModel):
    """Test schema mimicking the logging LLM output."""
    current_exercise: str
    new_entry: Optional[WorkoutEntry] = None
    response_text: Optional[str] = None


# ------------------------------------------------------------------
# Test tool definitions
# ------------------------------------------------------------------

TEST_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "query_history",
            "description": "Look up past training session data for a given exercise.",
            "parameters": {
                "type": "object",
                "properties": {
                    "exercise_name": {
                        "type": "string",
                        "description": "Name of the exercise to look up.",
                    },
                    "lookback_days": {
                        "type": "integer",
                        "description": "Number of days to look back.",
                    },
                },
                "required": ["exercise_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_pr",
            "description": "Look up personal record for an exercise.",
            "parameters": {
                "type": "object",
                "properties": {
                    "exercise_name": {
                        "type": "string",
                        "description": "Name of the exercise.",
                    },
                },
                "required": ["exercise_name"],
            },
        },
    },
]


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


async def test_complete(provider):
    """Test 1: Basic completion."""
    print("\n" + "=" * 60)
    print("TEST 1: complete() — basic text completion")
    print("=" * 60)

    result = await provider.complete(
        "What is 2 + 2? Reply with just the number.",
        model=MODEL_FAST,
        max_tokens=256,
    )
    print(f"  Result: '{result}'")
    assert len(result) > 0, "Empty response"
    print("  PASSED")


async def test_structured_output_classifier(provider):
    """Test 2a: Structured output — classifier schema."""
    print("\n" + "=" * 60)
    print("TEST 2a: structured_output() — classifier schema")
    print("=" * 60)

    messages = [
        {"role": "system", "content": (
            "You are a workout utterance classifier. Classify the user's utterance "
            "into one or more classes: silent_log, fixed_response, needs_llm, ignore. "
            "Return your classification with confidence (0-1) and brief reasoning."
        )},
        {"role": "user", "content": "10 reps at 80kg"},
    ]

    result = await provider.structured_output(
        messages=messages,
        response_schema=ClassifierResponse,
        model=MODEL_FAST,
        reasoning_effort="minimal",
    )

    print(f"  Type: {type(result).__name__}")
    print(f"  Classes: {result.classes}")
    print(f"  Confidence: {result.confidence}")
    print(f"  Reasoning: {result.reasoning}")

    assert isinstance(result, ClassifierResponse), f"Wrong type: {type(result)}"
    assert len(result.classes) > 0, "No classes returned"
    assert 0 <= result.confidence <= 1, f"Bad confidence: {result.confidence}"
    print("  PASSED")


async def test_structured_output_logging(provider):
    """Test 2b: Structured output — logging LLM schema."""
    print("\n" + "=" * 60)
    print("TEST 2b: structured_output() — logging LLM schema")
    print("=" * 60)

    messages = [
        {"role": "system", "content": (
            "You are a workout logging assistant. The user is currently doing "
            "Bench Press. Parse their utterance and return the updated exercise "
            "state. If this completes the exercise, include a response_text "
            "announcing the next exercise."
        )},
        {"role": "user", "content": "8 reps at 80kg, RPE 7.5"},
    ]

    result = await provider.structured_output(
        messages=messages,
        response_schema=LoggingLLMResponse,
        model=MODEL_CAPABLE,
        reasoning_effort="none",
    )

    print(f"  Type: {type(result).__name__}")
    print(f"  Exercise: {result.current_exercise}")
    if result.new_entry:
        print(f"  Entry: reps={result.new_entry.reps}, weight={result.new_entry.weight}, rpe={result.new_entry.rpe}")
    print(f"  Response text: {result.response_text}")

    assert isinstance(result, LoggingLLMResponse), f"Wrong type: {type(result)}"
    assert result.current_exercise, "No exercise name"
    print("  PASSED")


async def test_stream_no_tools(provider):
    """Test 3a: Streaming without tools."""
    print("\n" + "=" * 60)
    print("TEST 3a: stream_with_tools() — no tools, text only")
    print("=" * 60)

    messages = [
        {"role": "system", "content": "You are a concise workout assistant. Reply in one sentence."},
        {"role": "user", "content": "How many sets have I done if I logged 3 entries?"},
    ]

    tokens = []
    tool_calls = []
    finish_reason = None

    async for chunk in provider.stream_with_tools(
        messages=messages,
        model=MODEL_FAST,
        tools=None,
        max_tokens=2048,
    ):
        if chunk["type"] == "token":
            tokens.append(chunk["content"])
        elif chunk["type"] == "tool_call":
            tool_calls.append(chunk)
        elif chunk["type"] == "done":
            finish_reason = chunk["finish_reason"]

    full_text = "".join(tokens)
    print(f"  Response: '{full_text}'")
    print(f"  Tool calls: {len(tool_calls)}")
    print(f"  Finish reason: {finish_reason}")

    assert len(full_text) > 0, "Empty streaming response"
    assert len(tool_calls) == 0, "Unexpected tool calls"
    assert finish_reason == "stop", f"Unexpected finish: {finish_reason}"
    print("  PASSED")


async def test_stream_with_tools(provider):
    """Test 3b: Streaming with tool calling."""
    print("\n" + "=" * 60)
    print("TEST 3b: stream_with_tools() — with tools, expect tool call")
    print("=" * 60)

    messages = [
        {"role": "system", "content": (
            "You are a workout assistant. When the user asks about past performance, "
            "use the query_history or query_pr tool to look up the data. "
            "Do not make up data — always use the tools."
        )},
        {"role": "user", "content": "What's my PR for bench press?"},
    ]

    tokens = []
    tool_calls = []
    finish_reason = None

    async for chunk in provider.stream_with_tools(
        messages=messages,
        model=MODEL_FAST,
        tools=TEST_TOOLS,
        max_tokens=2048,
    ):
        if chunk["type"] == "token":
            tokens.append(chunk["content"])
        elif chunk["type"] == "tool_call":
            tool_calls.append(chunk)
        elif chunk["type"] == "done":
            finish_reason = chunk["finish_reason"]

    full_text = "".join(tokens)
    print(f"  Text: '{full_text[:100]}'")
    print(f"  Tool calls: {len(tool_calls)}")
    for tc in tool_calls:
        print(f"    → {tc['name']}({tc['arguments']})")
    print(f"  Finish reason: {finish_reason}")

    assert len(tool_calls) > 0, "Expected at least one tool call"
    tc = tool_calls[0]
    assert tc["name"] in ("query_pr", "query_history"), f"Unexpected tool: {tc['name']}"
    args = json.loads(tc["arguments"])
    assert "exercise_name" in args, "Missing exercise_name in tool args"
    print("  PASSED")


async def test_stream_tool_roundtrip(provider):
    """Test 3c: Full tool calling roundtrip — call tool, feed result, get response."""
    print("\n" + "=" * 60)
    print("TEST 3c: stream_with_tools() — full tool roundtrip")
    print("=" * 60)

    messages = [
        {"role": "system", "content": "You are a concise workout assistant. Use tools when needed."},
        {"role": "user", "content": "What's my bench press PR?"},
    ]

    # Step 1: Get tool call
    tool_calls = []
    async for chunk in provider.stream_with_tools(
        messages=messages, model=MODEL_FAST, tools=TEST_TOOLS, max_tokens=2048,
    ):
        if chunk["type"] == "tool_call":
            tool_calls.append(chunk)

    assert len(tool_calls) > 0, "No tool call in step 1"
    tc = tool_calls[0]
    print(f"  Step 1 — Tool call: {tc['name']}({tc['arguments']})")

    # Step 2: Feed tool result back and get final response
    messages.append({
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": tc["id"],
            "type": "function",
            "function": {"name": tc["name"], "arguments": tc["arguments"]},
        }],
    })
    messages.append({
        "role": "tool",
        "tool_call_id": tc["id"],
        "content": json.dumps({"exercise": "Bench Press", "pr_weight": "100kg", "pr_reps": 1, "date": "2026-02-15"}),
    })

    tokens = []
    async for chunk in provider.stream_with_tools(
        messages=messages, model=MODEL_FAST, tools=None, max_tokens=2048,
    ):
        if chunk["type"] == "token":
            tokens.append(chunk["content"])

    response = "".join(tokens)
    print(f"  Step 2 — Response: '{response}'")

    assert len(response) > 0, "Empty response after tool result"
    assert "100" in response or "bench" in response.lower(), "Response doesn't reference the PR data"
    print("  PASSED")


# ------------------------------------------------------------------
# Main
# ------------------------------------------------------------------


async def main():
    print("LLM Provider Test Suite")
    print(f"Fast model:    {MODEL_FAST}")
    print(f"Capable model: {MODEL_CAPABLE}")

    provider = create_llm_provider("openai")
    connected = await provider.connect()
    if not connected:
        print("FAILED: Could not connect to OpenAI")
        sys.exit(1)

    print(f"Connected: {provider.is_connected}")

    passed = 0
    failed = 0
    tests = [
        test_complete,
        test_structured_output_classifier,
        test_structured_output_logging,
        test_stream_no_tools,
        test_stream_with_tools,
        test_stream_tool_roundtrip,
    ]

    for test_fn in tests:
        try:
            await test_fn(provider)
            passed += 1
        except Exception as e:
            print(f"  FAILED: {e}")
            failed += 1

    await provider.disconnect()

    print("\n" + "=" * 60)
    print(f"Results: {passed} passed, {failed} failed out of {len(tests)} tests")
    print("=" * 60)

    sys.exit(1 if failed > 0 else 0)


if __name__ == "__main__":
    asyncio.run(main())
