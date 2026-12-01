"""LLM provider abstraction for the voice pipeline.

Usage:
    from calorify.voice.llm import create_llm_provider

    provider = create_llm_provider("openai")
    await provider.connect()

    # Structured output
    result = await provider.structured_output(
        messages=[...],
        response_schema=MyPydanticModel,
    )

    # Streaming with tool calling
    async for chunk in provider.stream_with_tools(messages=[...], tools=[...]):
        ...
"""

from calorify.voice.llm.base import BaseLLMProvider
from calorify.voice.llm.openai_provider import OpenAIProvider


def create_llm_provider(provider: str = "openai", **kwargs) -> BaseLLMProvider:
    """Factory to create an LLM provider by name."""
    if provider == "groq":
        from calorify.voice.llm.groq_provider import GroqProvider
        return GroqProvider(**kwargs)

    if provider == "cerebras":
        from calorify.voice.llm.cerebras_provider import CerebrasProvider
        return CerebrasProvider(**kwargs)

    providers = {
        "openai": OpenAIProvider,
    }
    cls = providers.get(provider)
    if cls is None:
        raise ValueError(
            f"Unknown LLM provider: {provider}. "
            f"Available: {list(providers)} + groq + cerebras"
        )
    return cls(**kwargs)


__all__ = ["BaseLLMProvider", "OpenAIProvider", "create_llm_provider"]
