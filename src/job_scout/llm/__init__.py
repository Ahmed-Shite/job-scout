"""AI provider factory (WP2)."""

from __future__ import annotations

from job_scout.interfaces import LLMProvider, ProviderName, Settings
from job_scout.llm.mock_provider import MockProvider


def get_provider(settings: Settings) -> LLMProvider:
    """Return the provider selected by ``settings`` (mock or LiteLLM-backed)."""
    if settings.provider is ProviderName.MOCK:
        return MockProvider(settings.model)
    from job_scout.llm.litellm_provider import LiteLLMProvider

    return LiteLLMProvider(settings)
