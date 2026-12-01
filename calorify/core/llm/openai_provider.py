"""
OpenAI LLM provider — wraps the OpenAI Python SDK (>=2.0).

Uses the Responses API (``client.responses``) for GPT-5 models,
matching the approach in ``src/services/openai.py``.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Type

from openai import OpenAI
from pydantic import BaseModel

from calorify.core.config import settings
from calorify.core.exceptions import ExternalServiceError
from calorify.core.llm.base import LLMProvider

logger = logging.getLogger(__name__)

_DEFAULT_MODEL = "gpt-5"


class OpenAIProvider(LLMProvider):
    """Concrete LLM provider backed by the OpenAI Responses API."""

    def __init__(self, api_key: str | None = None, default_model: str | None = None) -> None:
        key = api_key or settings.OPENAI_API_KEY
        if not key:
            raise ExternalServiceError(
                service="OpenAI",
                message="OPENAI_API_KEY is not configured",
            )
        self._client = OpenAI(api_key=key)
        self._default_model = default_model or _DEFAULT_MODEL

    # ------------------------------------------------------------------
    # Plain text completion
    # ------------------------------------------------------------------

    def complete(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0,
        max_tokens: int | None = None,
    ) -> str:
        try:
            kwargs: dict[str, Any] = {
                "model": model or self._default_model,
                "input": messages,
                "reasoning": {"effort": "low"},
            }
            if max_tokens is not None:
                kwargs["max_output_tokens"] = max_tokens

            response = self._client.responses.create(**kwargs)
            return self._extract_text(response)
        except Exception as exc:
            logger.error("OpenAI complete() failed: %s", exc)
            raise ExternalServiceError(
                service="OpenAI",
                message=f"Responses API call failed: {exc}",
            ) from exc

    # ------------------------------------------------------------------
    # Free-form JSON mode (kept for backward compatibility)
    # ------------------------------------------------------------------

    def complete_json(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        try:
            kwargs: dict[str, Any] = {
                "model": model or self._default_model,
                "input": messages,
                "reasoning": {"effort": "low"},
                "text": {"format": {"type": "json_object"}},
            }
            if max_tokens is not None:
                kwargs["max_output_tokens"] = max_tokens

            response = self._client.responses.create(**kwargs)
            content = self._extract_text(response) or "{}"
            return json.loads(content)
        except json.JSONDecodeError as exc:
            logger.error("OpenAI returned invalid JSON: %s", exc)
            raise ExternalServiceError(
                service="OpenAI",
                message=f"LLM returned invalid JSON: {exc}",
            ) from exc
        except Exception as exc:
            logger.error("OpenAI complete_json() failed: %s", exc)
            raise ExternalServiceError(
                service="OpenAI",
                message=f"Responses API call (JSON mode) failed: {exc}",
            ) from exc

    # ------------------------------------------------------------------
    # Structured output — Pydantic model guaranteed
    # ------------------------------------------------------------------

    def complete_structured(
        self,
        messages: list[dict[str, str]],
        response_model: Type[BaseModel],
        model: str | None = None,
        max_tokens: int | None = None,
        images: list[str] | None = None,
    ) -> BaseModel:
        try:
            resolved_model = model or self._default_model
            input_messages = self._attach_images(messages, images)
            kwargs: dict[str, Any] = {
                "model": resolved_model,
                "input": input_messages,
                "text_format": response_model,
            }
            # V1 always passes a reasoning effort for GPT-5 and o-series via
            # call_gpt5_api_chat_history — mirror that here so the Responses
            # API sees the same params as the proven V1 pipeline.
            # gpt-5.4 family rejects "minimal" (supported: none/low/medium/
            # high/xhigh). "low" is the closest TTFT-friendly value that
            # works across both gpt-5 and gpt-5.4.
            if resolved_model and (
                resolved_model.startswith("gpt-5") or resolved_model.startswith("o")
            ):
                kwargs["reasoning"] = {"effort": "low"}
            if max_tokens is not None:
                kwargs["max_output_tokens"] = max_tokens

            response = self._client.responses.parse(**kwargs)
            result = response.output_parsed

            if result is None:
                logger.warning("Structured output returned None — returning empty model instance")
                return response_model()

            # output_parsed may return a dict instead of a Pydantic model
            if isinstance(result, dict):
                return response_model(**result)

            return result
        except Exception as exc:
            logger.error("OpenAI complete_structured() failed: %s", exc)
            raise ExternalServiceError(
                service="OpenAI",
                message=f"Structured output call failed: {exc}",
            ) from exc

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _attach_images(
        messages: list[dict[str, Any]],
        images: list[str] | None,
    ) -> list[dict[str, Any]]:
        """Return a (shallow-copied) messages list with images attached to the last user message.

        When ``images`` is None or empty the original list is returned unchanged,
        preserving identical behaviour for non-vision calls.

        The content blocks use the Responses API format:
          - text  → ``{"type": "input_text", "text": "..."}``
          - image → ``{"type": "input_image", "image_url": "data:image/jpeg;base64,..."}``
        """
        if not images:
            return messages

        # Find the index of the last user message.
        last_user_idx: int | None = None
        for i, msg in enumerate(messages):
            if msg.get("role") == "user":
                last_user_idx = i

        if last_user_idx is None:
            logger.warning("_attach_images: no user message found; images will be ignored")
            return messages

        # Build a shallow copy of the list so we don't mutate the caller's data.
        messages = list(messages)
        original_msg = messages[last_user_idx]
        original_text = original_msg.get("content", "")

        # Build multimodal content block list.
        content: list[dict[str, Any]] = [{"type": "input_text", "text": original_text}]
        for img_b64 in images:
            content.append(
                {
                    "type": "input_image",
                    "image_url": f"data:image/jpeg;base64,{img_b64}",
                }
            )

        # Replace the message with a copy that has the multimodal content.
        messages[last_user_idx] = {**original_msg, "content": content}
        return messages

    @staticmethod
    def _extract_text(response: Any) -> str:
        """Extract text content from a Responses API response object."""
        for item in response.output:
            if item.type == "message":
                for content in item.content:
                    if content.type == "output_text":
                        return content.text
        return ""
