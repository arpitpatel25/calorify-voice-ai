"""Abstract base class for LLM providers.

Every LLM provider (OpenAI, Groq, Anthropic, etc.) must implement this
interface.  The voice pipeline and workout engine depend only on this
contract — never on provider-specific details.

Three capabilities:
- complete()           — basic non-streaming text completion
- structured_output()  — returns a validated Pydantic model
- stream_with_tools()  — streaming response with optional function calling
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, Optional, Type

from pydantic import BaseModel


class BaseLLMProvider(ABC):
    """Abstract LLM provider interface."""

    @abstractmethod
    async def connect(self) -> bool:
        """Initialize the provider client. Returns True on success."""
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Clean up the provider client."""
        ...

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Whether the provider is ready to accept requests."""
        ...

    # ------------------------------------------------------------------
    # 1. Basic completion (non-streaming)
    # ------------------------------------------------------------------

    @abstractmethod
    async def complete(
        self,
        prompt: str,
        *,
        model: Optional[str] = None,
        max_tokens: int = 10,
        temperature: float = 0.0,
    ) -> str:
        """Non-streaming text completion.

        Used for turn detection and simple classifications.
        Returns plain text.
        """
        ...

    # ------------------------------------------------------------------
    # 2. Structured output (returns validated Pydantic model)
    # ------------------------------------------------------------------

    @abstractmethod
    async def structured_output(
        self,
        messages: list[dict[str, Any]],
        response_schema: Type[BaseModel],
        *,
        model: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 4096,
        reasoning_effort: Optional[str] = None,
    ) -> BaseModel:
        """Generate a structured response conforming to a Pydantic schema.

        The provider must guarantee the response validates against
        ``response_schema``.  If the provider supports native structured
        output (e.g. OpenAI's ``response_format``), use it.  Otherwise
        parse and validate the JSON response manually.

        Args:
            messages: Chat messages (system + user + assistant history).
            response_schema: Pydantic model class defining the output shape.
            model: Model override (uses provider default if None).
            temperature: Sampling temperature.
            max_tokens: Maximum output tokens.
            reasoning_effort: Reasoning effort level (provider-specific,
                e.g. "minimal", "low", "medium", "high" for OpenAI GPT-5).

        Returns:
            An instance of ``response_schema`` with validated fields.

        Raises:
            LLMValidationError: If the response cannot be parsed/validated.
            LLMProviderError: If the API call fails.
        """
        ...

    # ------------------------------------------------------------------
    # 3. Streaming with tool calling
    # ------------------------------------------------------------------

    @abstractmethod
    async def stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        *,
        model: Optional[str] = None,
        tools: Optional[list[dict[str, Any]]] = None,
        tool_choice: Optional[str] = None,
        max_tokens: int = 300,
        temperature: float = 0.8,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Streaming completion with optional function/tool calling.

        Yields dicts with one of these shapes:
        - ``{"type": "token", "content": "..."}``
        - ``{"type": "tool_call", "id": "...", "name": "...", "arguments": "..."}``
        - ``{"type": "done", "finish_reason": "..."}``

        Args:
            messages: Chat messages.
            model: Model override.
            tools: OpenAI-compatible tool/function definitions.
            max_tokens: Maximum output tokens.
            temperature: Sampling temperature.
        """
        ...  # pragma: no cover
        # yield is needed to make this a generator in the abstract def
        if False:
            yield {}

    # ------------------------------------------------------------------
    # 4. Cancel
    # ------------------------------------------------------------------

    @abstractmethod
    async def cancel(self) -> None:
        """Cancel any in-flight request (best-effort)."""
        ...


# ------------------------------------------------------------------
# Custom exceptions
# ------------------------------------------------------------------


class LLMProviderError(Exception):
    """Raised when an LLM API call fails."""

    pass


class LLMValidationError(Exception):
    """Raised when structured output fails to parse/validate."""

    pass
