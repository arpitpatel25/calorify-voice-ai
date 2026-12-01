"""Groq LLM provider — uses the native Groq Python SDK.

Unlike the OpenAI-compatible provider, this uses `groq.AsyncGroq`
directly. This avoids the OpenAI SDK's client-side tool call
argument validation which rejects Llama's habit of sending integers
as strings (e.g. reps="8" instead of reps=8).

Supports three capabilities:
- complete()           — non-streaming text completion
- structured_output()  — JSON mode with Pydantic parsing
- stream_with_tools()  — streaming with tool calling
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, AsyncGenerator, Optional, Type

from pydantic import BaseModel

from calorify.voice.llm.base import (
    BaseLLMProvider,
    LLMProviderError,
    LLMValidationError,
)

logger = logging.getLogger(__name__)

MODEL_DEFAULT = "meta-llama/llama-4-scout-17b-16e-instruct"


class GroqProvider(BaseLLMProvider):
    """Groq LLM provider using the native Groq SDK.

    Key difference from OpenAICompatibleProvider: the Groq SDK does
    NOT validate tool call argument types client-side, so Llama's
    string-encoded integers pass through to our _coerce_arg_types().
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        api_key_env: str = "GROQ_API_KEY",
        default_model: str = MODEL_DEFAULT,
        **_kwargs,  # absorb extra kwargs from factory
    ) -> None:
        self._api_key = api_key or os.getenv(api_key_env)
        if not self._api_key:
            raise ValueError(f"{api_key_env} not set")
        self._default_model = default_model
        self._client = None
        self._is_connected = False
        self._cancel_requested = False

    async def connect(self) -> bool:
        try:
            from groq import AsyncGroq

            self._client = AsyncGroq(api_key=self._api_key)
            self._is_connected = True
            logger.info("[Groq] Connected (model=%s)", self._default_model)
            return True
        except ImportError:
            logger.error("[Groq] groq package not installed")
            return False
        except Exception:
            logger.exception("[Groq] Connection failed")
            return False

    async def disconnect(self) -> None:
        self._client = None
        self._is_connected = False
        logger.info("[Groq] Disconnected")

    @property
    def is_connected(self) -> bool:
        return self._is_connected and self._client is not None

    # ------------------------------------------------------------------
    # 1. Basic completion
    # ------------------------------------------------------------------

    async def complete(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> str:
        if not self._client:
            raise LLMProviderError("Not connected")

        model = model or self._default_model
        start_time = time.time()

        try:
            response = await self._client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=max_tokens,
                temperature=temperature,
                stream=False,
            )
            text = response.choices[0].message.content or ""
            latency_ms = (time.time() - start_time) * 1000
            logger.debug("[Groq] complete in %.0fms: '%s'", latency_ms, text[:50])
            return text.strip()

        except Exception as exc:
            logger.exception("[Groq] complete error")
            raise LLMProviderError(f"Complete failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 2. Structured output (JSON mode)
    # ------------------------------------------------------------------

    async def structured_output(
        self,
        messages: list[dict[str, Any]],
        response_schema: Type[BaseModel],
        *,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        reasoning_effort: Optional[str] = None,
        strict: bool = False,
    ) -> BaseModel:
        """Structured output via json_schema mode + Pydantic parsing.

        Supports strict=True (constrained decoding, GPT-OSS only) and
        strict=False (best-effort, Scout/GPT-OSS/Kimi K2).
        """
        if not self._client:
            raise LLMProviderError("Not connected")

        model = model or self._default_model
        start_time = time.time()

        try:
            schema = response_schema.model_json_schema()

            # Always resolve $refs — Groq/Llama doesn't handle them
            schema = self._resolve_schema_refs(schema)

            if strict:
                schema = self._make_strict_schema(schema)

            response = await self._client.chat.completions.create(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": response_schema.__name__,
                        "strict": strict,
                        "schema": schema,
                    },
                },
                stream=False,
            )
            text = response.choices[0].message.content or ""

            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                # Attempt recovery — Llama sometimes breaks JSON with raw
                # newlines or unescaped content inside string values
                data = self._attempt_json_recovery(text)
                if data is None:
                    raise LLMValidationError(
                        f"Invalid JSON from Groq (recovery failed): {text[:300]}"
                    )
                logger.info("[Groq] JSON recovery succeeded for %s", response_schema.__name__)

            result = response_schema.model_validate(data)

            latency_ms = (time.time() - start_time) * 1000
            logger.debug(
                "[Groq] structured_output in %.0fms (schema=%s, strict=%s)",
                latency_ms, response_schema.__name__, strict,
            )
            return result

        except LLMValidationError:
            raise
        except Exception as exc:
            logger.exception("[Groq] structured_output error")
            raise LLMProviderError(f"Structured output failed: {exc}") from exc

    @staticmethod
    def _attempt_json_recovery(raw: str) -> Optional[dict[str, Any]]:
        """Try to recover valid JSON from malformed Groq output.

        Common failure patterns from Llama 4 Scout:
        - P1: Unquoted string values with raw newlines (state text dumped outside quotes)
        - P2: Missing closing braces
        - P3: Trailing content after the JSON object

        Strategy: find the outermost { }, extract each string field by matching
        the key and re-escaping the value content.
        """
        import re as _re

        # Strategy 1: Extract just the JSON object (strip trailing garbage)
        brace_start = raw.find("{")
        if brace_start == -1:
            return None

        # Find matching closing brace by counting
        depth = 0
        brace_end = -1
        in_string = False
        escape_next = False
        for i in range(brace_start, len(raw)):
            ch = raw[i]
            if escape_next:
                escape_next = False
                continue
            if ch == "\\":
                escape_next = True
                continue
            if ch == '"' and not escape_next:
                in_string = not in_string
                continue
            if not in_string:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        brace_end = i
                        break

        if brace_end > brace_start:
            candidate = raw[brace_start : brace_end + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass

        # Strategy 2: Regex-based field extraction for known TextUpdateResult fields
        fields = {}
        for field_name in ["workout_state_text", "conversation_summary", "spoken_response"]:
            # Match "field_name": followed by either a quoted string or unquoted content
            pattern = _re.compile(
                rf'"{field_name}"\s*:\s*("(?:[^"\\]|\\.)*"|\bnull\b)',
                _re.DOTALL,
            )
            match = pattern.search(raw)
            if match:
                val = match.group(1)
                if val == "null":
                    fields[field_name] = None
                else:
                    try:
                        fields[field_name] = json.loads(val)
                    except json.JSONDecodeError:
                        fields[field_name] = val.strip('"')

        # Extract actions (usually empty array)
        actions_match = _re.search(r'"actions"\s*:\s*(\[[^\]]*\])', raw)
        if actions_match:
            try:
                fields["actions"] = json.loads(actions_match.group(1))
            except json.JSONDecodeError:
                fields["actions"] = []
        else:
            fields["actions"] = []

        if "workout_state_text" in fields and "conversation_summary" in fields:
            return fields

        return None

    @staticmethod
    def _resolve_schema_refs(schema: dict[str, Any]) -> dict[str, Any]:
        """Resolve all $ref pointers in a JSON schema.

        Groq/Llama models can't handle $ref in json_schema response_format.
        This inlines all referenced definitions.
        """
        import copy
        schema = copy.deepcopy(schema)
        defs = schema.pop("$defs", {})
        if not defs:
            return schema

        def _resolve(obj: Any) -> Any:
            if isinstance(obj, dict):
                if "$ref" in obj:
                    ref_name = obj["$ref"].split("/")[-1]
                    if ref_name in defs:
                        resolved = copy.deepcopy(defs[ref_name])
                        resolved.pop("title", None)
                        return _resolve(resolved)
                    return obj
                return {k: _resolve(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_resolve(item) for item in obj]
            return obj

        return _resolve(schema)

    @staticmethod
    def _make_strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
        """Transform a JSON schema to be strict-mode compliant.

        Resolves $ref, sets all fields required, adds additionalProperties: false.
        """
        import copy
        schema = copy.deepcopy(schema)

        defs = schema.pop("$defs", {})

        def _resolve_refs(obj: Any) -> Any:
            if isinstance(obj, dict):
                if "$ref" in obj:
                    ref_name = obj["$ref"].split("/")[-1]
                    if ref_name in defs:
                        resolved = copy.deepcopy(defs[ref_name])
                        resolved.pop("title", None)
                        resolved.pop("description", None)
                        return resolved
                    return obj
                return {k: _resolve_refs(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_resolve_refs(item) for item in obj]
            return obj

        schema = _resolve_refs(schema)

        def _fix_object(obj: dict) -> None:
            if obj.get("type") == "object" and "properties" in obj:
                obj["required"] = list(obj["properties"].keys())
                obj["additionalProperties"] = False
                for prop in obj["properties"].values():
                    if isinstance(prop, dict):
                        _fix_object(prop)
            if obj.get("type") == "array" and isinstance(obj.get("items"), dict):
                _fix_object(obj["items"])

        _fix_object(schema)

        schema.pop("title", None)
        schema.pop("description", None)
        for prop in schema.get("properties", {}).values():
            if isinstance(prop, dict):
                prop.pop("title", None)

        return schema

    # ------------------------------------------------------------------
    # 3. Streaming with tool calling
    # ------------------------------------------------------------------

    async def stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
        max_tokens: int = 2048,
        temperature: float = 0.8,
        response_format: Optional[dict[str, str]] = None,
        reasoning_effort: Optional[str] = None,  # accepted for interface parity; Groq's Llama ignores
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Streaming completion with optional tool calling.

        Uses the Groq SDK directly — no OpenAI SDK validation on tool
        call arguments. This allows Llama's string-encoded integers
        to pass through to our coercion layer.

        Yields dicts:
        - {"type": "token", "content": "..."}
        - {"type": "tool_call", "id": "...", "name": "...", "arguments": "..."}
        - {"type": "done", "finish_reason": "..."}
        """
        if not self._client:
            raise LLMProviderError("Not connected")

        model = model or self._default_model
        self._cancel_requested = False
        start_time = time.time()
        first_token = True

        try:
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "stream": True,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = tool_choice or "auto"
                kwargs["parallel_tool_calls"] = True
            if response_format:
                kwargs["response_format"] = response_format

            stream = await self._client.chat.completions.create(**kwargs)

            # Accumulate tool calls across chunks
            tool_calls_acc: dict[int, dict[str, str]] = {}

            async for chunk in stream:
                if self._cancel_requested:
                    logger.info("[Groq] Stream cancelled")
                    break

                choice = chunk.choices[0] if chunk.choices else None
                if not choice:
                    continue

                delta = choice.delta

                # Text token
                if delta.content:
                    if first_token:
                        first_token = False
                        latency_ms = (time.time() - start_time) * 1000
                        logger.debug("[Groq] First token in %.0fms", latency_ms)
                    yield {"type": "token", "content": delta.content}

                # Tool call chunks
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_acc:
                            tool_calls_acc[idx] = {
                                "id": "",
                                "name": "",
                                "arguments": "",
                            }
                        if tc.id:
                            tool_calls_acc[idx]["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                tool_calls_acc[idx]["name"] = tc.function.name
                            if tc.function.arguments:
                                tool_calls_acc[idx]["arguments"] += tc.function.arguments

                # Stream finished
                if choice.finish_reason:
                    for idx in sorted(tool_calls_acc):
                        tc_data = tool_calls_acc[idx]
                        yield {
                            "type": "tool_call",
                            "id": tc_data["id"],
                            "name": tc_data["name"],
                            "arguments": tc_data["arguments"],
                        }
                    yield {"type": "done", "finish_reason": choice.finish_reason}

        except Exception as exc:
            logger.exception("[Groq] stream_with_tools error")
            raise LLMProviderError(f"Stream failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 4. Cancel
    # ------------------------------------------------------------------

    async def cancel(self) -> None:
        self._cancel_requested = True
