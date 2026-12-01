"""
LLMProvider — abstract base class for all LLM integrations.

Concrete providers (OpenAI, Groq, Gemini) implement these methods.
Application code uses ``get_llm_provider()`` from the factory module
and never imports a concrete provider directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Type

from pydantic import BaseModel


class LLMProvider(ABC):
    """Abstract interface for LLM completions."""

    @abstractmethod
    def complete(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0,
        max_tokens: int | None = None,
    ) -> str:
        """Return a plain-text completion for the given messages."""
        ...

    @abstractmethod
    def complete_json(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Return a parsed JSON dict from a free-form JSON mode completion."""
        ...

    @abstractmethod
    def complete_structured(
        self,
        messages: list[dict[str, str]],
        response_model: Type[BaseModel],
        model: str | None = None,
        max_tokens: int | None = None,
        images: list[str] | None = None,
    ) -> BaseModel:
        """Return a Pydantic model instance using structured output.

        The LLM is guaranteed to return data conforming to ``response_model``.
        The result is returned as a Pydantic model instance.

        Args:
            messages: Conversation messages in role/content format.
            response_model: Pydantic model defining the expected response shape.
            model: Override the default model.
            max_tokens: Optional max output token limit.
            images: Optional list of base64-encoded JPEG images to attach to
                the last user message for vision analysis.
        """
        ...
