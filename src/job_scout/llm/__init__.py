"""AI provider factory (WP2)."""

from __future__ import annotations

from job_scout.interfaces import LLMProvider, Settings


def get_provider(settings: Settings) -> LLMProvider:
    """Return the provider selected by ``settings`` (mock or LiteLLM-backed)."""
    raise NotImplementedError
