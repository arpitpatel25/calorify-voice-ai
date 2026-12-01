"""Cerebras LLM provider — uses the native Cerebras Cloud SDK.

Cerebras is used for workout classifier and responder:
- llama-3.3-70b with strict JSON schema for the classifier
- gpt-oss-120b with reasoning_effort=low for the responder

Unlike Groq's gpt-oss hosting, Cerebras honors response_format json_schema
reliably, so no output-recovery hacks are needed.

Supports three capabilities:
- complete()           — non-streaming text completion
- structured_output()  — JSON schema mode with Pydantic parsing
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


class CerebrasProvider(BaseLLMProvider):
    """Cerebras LLM provider using the native Cerebras Cloud SDK.

    No default model — every call must pass ``model=`` explicitly. Model
    IDs are the caller's responsibility (sourced from calorify.voice.models);
    a silent fallback here would just hide bugs.
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        api_key_env: str = "CEREBRAS_API_KEY",
        **_kwargs,
    ) -> None:
        self._api_key = api_key or os.getenv(api_key_env)
        if not self._api_key:
            raise ValueError(f"{api_key_env} not set")
        self._client = None
        self._is_connected = False
        self._cancel_requested = False

    async def connect(self) -> bool:
        try:
            from cerebras.cloud.sdk import AsyncCerebras

            self._client = AsyncCerebras(api_key=self._api_key)
            self._is_connected = True
            logger.info("[Cerebras] Connected")
            return True
        except ImportError:
            logger.error("[Cerebras] cerebras-cloud-sdk package not installed")
            return False
        except Exception:
            logger.exception("[Cerebras] Connection failed")
            return False

    async def disconnect(self) -> None:
        self._client = None
        self._is_connected = False
        logger.info("[Cerebras] Disconnected")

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
        reasoning_effort: Optional[str] = None,
    ) -> str:
        if not self._client:
            raise LLMProviderError("Not connected")
        if not model:
            raise LLMProviderError("CerebrasProvider.complete requires model=")

        start_time = time.time()

        try:
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": temperature,
                "stream": False,
            }
            if reasoning_effort is not None:
                kwargs["reasoning_effort"] = reasoning_effort
            response = await self._client.chat.completions.create(**kwargs)
            text = response.choices[0].message.content or ""
            latency_ms = (time.time() - start_time) * 1000
            logger.debug("[Cerebras] complete in %.0fms: '%s'", latency_ms, text[:50])
            return text.strip()

        except Exception as exc:
            logger.exception("[Cerebras] complete error")
            raise LLMProviderError(f"Complete failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 2. Structured output (JSON schema mode, strict by default)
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
        strict: bool = True,
    ) -> BaseModel:
        """Structured output with JSON schema.

        Cerebras honors json_schema natively. Strict mode guarantees
        every emitted token conforms to the schema via constrained decoding.
        """
        if not self._client:
            raise LLMProviderError("Not connected")
        if not model:
            raise LLMProviderError("CerebrasProvider.structured_output requires model=")

        start_time = time.time()

        try:
            schema = response_schema.model_json_schema()
            schema = self._resolve_schema_refs(schema)
            if strict:
                schema = self._make_strict_schema(schema)

            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": response_schema.__name__,
                        "strict": strict,
                        "schema": schema,
                    },
                },
                "stream": False,
            }
            if reasoning_effort is not None:
                kwargs["reasoning_effort"] = reasoning_effort

            response = await self._client.chat.completions.create(**kwargs)
            text = response.choices[0].message.content or ""

            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                raise LLMValidationError(
                    f"Invalid JSON from Cerebras: {text[:300]}"
                )

            result = response_schema.model_validate(data)
            latency_ms = (time.time() - start_time) * 1000
            logger.debug(
                "[Cerebras] structured_output in %.0fms (schema=%s, strict=%s)",
                latency_ms, response_schema.__name__, strict,
            )
            return result

        except LLMValidationError:
            raise
        except Exception as exc:
            logger.exception("[Cerebras] structured_output error")
            raise LLMProviderError(f"Structured output failed: {exc}") from exc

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
        reasoning_effort: Optional[str] = None,
        response_format: Optional[dict[str, Any]] = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Streaming completion with optional tool calling."""
        if not self._client:
            raise LLMProviderError("Not connected")
        if not model:
            raise LLMProviderError("CerebrasProvider.stream_with_tools requires model=")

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
            if response_format:
                kwargs["response_format"] = response_format
            if reasoning_effort is not None:
                kwargs["reasoning_effort"] = reasoning_effort

            stream = await self._client.chat.completions.create(**kwargs)
            tool_calls_acc: dict[int, dict[str, str]] = {}

            async for chunk in stream:
                if self._cancel_requested:
                    logger.info("[Cerebras] Stream cancelled")
                    break

                choice = chunk.choices[0] if chunk.choices else None
                if not choice:
                    continue
                delta = choice.delta

                if delta.content:
                    if first_token:
                        first_token = False
                        latency_ms = (time.time() - start_time) * 1000
                        logger.debug("[Cerebras] First token in %.0fms", latency_ms)
                    yield {"type": "token", "content": delta.content}

                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_acc:
                            tool_calls_acc[idx] = {"id": "", "name": "", "arguments": ""}
                        if tc.id:
                            tool_calls_acc[idx]["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                tool_calls_acc[idx]["name"] = tc.function.name
                            if tc.function.arguments:
                                tool_calls_acc[idx]["arguments"] += tc.function.arguments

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
            logger.exception("[Cerebras] stream_with_tools error")
            raise LLMProviderError(f"Stream failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 4. Cancel
    # ------------------------------------------------------------------

    async def cancel(self) -> None:
        self._cancel_requested = True

    # ------------------------------------------------------------------
    # Schema helpers (reused pattern from GroqProvider)
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_schema_refs(schema: dict[str, Any]) -> dict[str, Any]:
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
        """Transform schema to strict-mode: all fields required, no additional props."""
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
