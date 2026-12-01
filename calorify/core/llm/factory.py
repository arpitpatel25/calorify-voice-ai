"""
LLM provider factory — returns a concrete ``LLMProvider`` by name.

Usage::

    from calorify.core.llm import get_llm_provider

    llm = get_llm_provider("openai")
    result = llm.complete_json(messages=[...])
"""

from __future__ import annotations

from calorify.core.llm.base import LLMProvider


def get_llm_provider(name: str = "openai") -> LLMProvider:
    """Instantiate and return the requested LLM provider."""
    if name == "openai":
        from calorify.core.llm.openai_provider import OpenAIProvider

        return OpenAIProvider()
    raise ValueError(f"Unknown LLM provider: '{name}'. Available: openai")
