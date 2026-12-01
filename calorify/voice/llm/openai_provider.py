"""OpenAI LLM provider — GPT-5 family.

Supports three capabilities:
- complete()           — Chat Completions API (non-streaming)
- structured_output()  — Responses API with Pydantic schema parsing
- stream_with_tools()  — Chat Completions API (streaming + tool calling)

Models:
- gpt-5-mini-2025-08-07   — fast/cheap, used for classifier, question tracker
- gpt-5.4-2026-03-05      — capable, used for logging LLM, conversation LLM

The Responses API (client.responses.parse) is used for structured output
because it returns validated Pydantic models directly via ``output_parsed``.

The Chat Completions API (client.chat.completions.create) is used for
streaming because the Responses API does not support streaming tool calls
in the same way.
"""

from __future__ import annotations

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

# Default models
MODEL_FAST = "gpt-5-mini-2025-08-07"
MODEL_CAPABLE = "gpt-5.4-2026-03-05"


class OpenAIProvider(BaseLLMProvider):
    """OpenAI LLM provider using GPT-5 family models.

    Uses AsyncOpenAI for all calls to support the async voice pipeline.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        default_model: str = MODEL_CAPABLE,
    ) -> None:
        self._api_key = api_key or os.getenv("OPENAI_API_KEY")
        if not self._api_key:
            raise ValueError("OPENAI_API_KEY not set")
        self._default_model = default_model
        self._client = None
        self._sync_client = None
        self._is_connected = False
        self._cancel_requested = False

    async def connect(self) -> bool:
        try:
            from openai import AsyncOpenAI, OpenAI

            self._client = AsyncOpenAI(api_key=self._api_key)
            # Sync client needed for Responses API (responses.parse is sync)
            self._sync_client = OpenAI(api_key=self._api_key)
            self._is_connected = True
            logger.info("[OpenAI] Connected (default_model=%s)", self._default_model)
            return True
        except ImportError:
            logger.error("[OpenAI] openai package not installed")
            return False
        except Exception:
            logger.exception("[OpenAI] Connection failed")
            return False

    async def disconnect(self) -> None:
        self._client = None
        self._sync_client = None
        self._is_connected = False
        logger.info("[OpenAI] Disconnected")

    @property
    def is_connected(self) -> bool:
        return self._is_connected and self._client is not None

    # ------------------------------------------------------------------
    # 1. Basic completion (non-streaming)
    # ------------------------------------------------------------------

    async def complete(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> str:
        """Non-streaming text completion via Chat Completions API.

        Note: GPT-5 models only support temperature=1 (default).
        The temperature parameter is ignored for these models.
        """
        if not self._client:
            raise LLMProviderError("Not connected")

        model = model or self._default_model
        start_time = time.time()

        try:
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_completion_tokens": max_tokens,
                "stream": False,
            }
            # GPT-5 models only support temperature=1, skip for those
            if not self._is_gpt5_model(model):
                kwargs["temperature"] = temperature

            response = await self._client.chat.completions.create(**kwargs)
            text = response.choices[0].message.content or ""
            latency_ms = (time.time() - start_time) * 1000
            logger.debug("[OpenAI] complete in %.0fms: '%s'", latency_ms, text[:50])
            return text.strip()

        except Exception as exc:
            logger.exception("[OpenAI] complete error")
            raise LLMProviderError(f"Complete failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 2. Structured output (Responses API)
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
        """Structured output via OpenAI Responses API.

        Uses ``client.responses.parse()`` which returns a validated
        Pydantic model directly via ``output_parsed``.

        For GPT-5 models, the Responses API uses ``input`` instead of
        ``messages`` and ``text_format`` for the schema.

        ``strict`` is accepted for cross-provider call-site compatibility
        but is a no-op here — Responses API with ``text_format=<Pydantic>``
        is inherently strict (schema-validated by the SDK).
        """
        _ = strict  # accepted for interface parity with Cerebras/Groq
        if not self._sync_client:
            raise LLMProviderError("Not connected")

        model = model or self._default_model
        start_time = time.time()

        try:
            # Build API params for Responses API
            api_params: dict[str, Any] = {
                "model": model,
                "input": messages,
                "text_format": response_schema,
            }

            # GPT-5 models support reasoning effort
            if reasoning_effort is not None:
                api_params["reasoning"] = {"effort": reasoning_effort}

            # responses.parse is synchronous — run in thread to not block event loop
            import asyncio

            response = await asyncio.to_thread(
                self._sync_client.responses.parse,
                **api_params,
            )

            result = response.output_parsed
            latency_ms = (time.time() - start_time) * 1000
            logger.debug(
                "[OpenAI] structured_output in %.0fms (model=%s, schema=%s)",
                latency_ms,
                model,
                response_schema.__name__,
            )

            if result is None:
                raise LLMValidationError(
                    f"Responses API returned None for schema {response_schema.__name__}"
                )

            return result

        except LLMValidationError:
            raise
        except Exception as exc:
            logger.exception("[OpenAI] structured_output error")
            raise LLMProviderError(f"Structured output failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 3. Streaming with tool calling (Chat Completions API)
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
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Streaming completion with optional tool calling.

        Uses Chat Completions API for streaming support.

        Args:
            tool_choice: "auto" (default when tools present), "required"
                (must call a tool), or "none".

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
                "max_completion_tokens": max_tokens,
                "stream": True,
            }
            # GPT-5 models only support temperature=1, skip for those
            if not self._is_gpt5_model(model):
                kwargs["temperature"] = temperature
            # GPT-5 reasoning control — default is "medium" which burns tokens
            # and delays TTFT. NOTE: /v1/chat/completions rejects reasoning_effort
            # when tools are present (gpt-5.4+). Skip it in that case; /v1/responses
            # would be required to get both. Voice turns without tools still get
            # the latency benefit.
            if (
                reasoning_effort is not None
                and self._is_gpt5_model(model)
                and not tools
            ):
                kwargs["reasoning_effort"] = reasoning_effort
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = tool_choice or "auto"

            stream = await self._client.chat.completions.create(**kwargs)

            # Accumulate tool calls across chunks
            tool_calls_acc: dict[int, dict[str, str]] = {}

            async for chunk in stream:
                if self._cancel_requested:
                    logger.info("[OpenAI] Stream cancelled")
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
                        logger.debug("[OpenAI] First token in %.0fms", latency_ms)
                    yield {"type": "token", "content": delta.content}

                # Tool call chunks — streamed in pieces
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
            logger.exception("[OpenAI] stream_with_tools error")
            raise LLMProviderError(f"Stream failed: {exc}") from exc

    # ------------------------------------------------------------------
    # 4. Cancel
    # ------------------------------------------------------------------

    async def cancel(self) -> None:
        self._cancel_requested = True

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _is_gpt5_model(model: str) -> bool:
        """Check if a model is a GPT-5 family model.

        GPT-5 models have different API constraints:
        - Only temperature=1 supported (cannot set custom values)
        - Use max_completion_tokens instead of max_tokens
        - Responses API uses 'input' instead of 'messages'
        """
        return model.startswith("gpt-5")
