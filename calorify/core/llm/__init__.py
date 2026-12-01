"""LLM provider abstraction layer (Phase 2 — IMPLEMENTATION_PLAN.md)."""

from calorify.core.llm.base import LLMProvider
from calorify.core.llm.factory import get_llm_provider

__all__ = ["LLMProvider", "get_llm_provider"]
