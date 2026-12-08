"""Real AI providers through LiteLLM (WP2)."""

from __future__ import annotations

from job_scout.interfaces import LLMResponse, Settings


class LiteLLMProvider:
    """``LLMProvider`` backed by ``litellm.completion``."""

    def __init__(
        self, settings: Settings, *, timeout_s: float = 60.0, num_retries: int = 2
    ) -> None:
        """Remember settings; no network access."""
        raise NotImplementedError

    @property
    def name(self) -> str:
        """Provider name, e.g. ``"openai"``."""
        raise NotImplementedError

    @property
    def model(self) -> str:
        """LiteLLM model string."""
        raise NotImplementedError

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        """Complete a prompt; raises ``LLMError`` on failure."""
        raise NotImplementedError
