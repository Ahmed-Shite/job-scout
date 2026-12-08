"""Token and cost accounting (WP2)."""

from __future__ import annotations

import logging

from job_scout.interfaces import LLMResponse, TokenUsage

logger = logging.getLogger(__name__)

_FREE_PREFIXES = ("mock/", "ollama/", "ollama_chat/")


def estimate_cost_usd(model: str, usage: TokenUsage) -> float | None:
    """Estimated cost in USD, or None when the model price is unknown."""
    if model.startswith(_FREE_PREFIXES):
        return 0.0
    import litellm

    try:
        prompt_cost, completion_cost = litellm.cost_per_token(
            model=model,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
        )
    except Exception as exc:  # LiteLLM raises several types for unmapped models
        logger.debug("cost unknown model=%s error=%s", model, type(exc).__name__)
        return None
    return float(prompt_cost) + float(completion_cost)


class UsageTracker:
    """Accumulates LLM calls, cache hits, tokens and cost for one run."""

    calls: int
    cache_hits: int
    usage: TokenUsage

    def __init__(self) -> None:
        """Start with zero counters."""
        self.calls = 0
        self.cache_hits = 0
        self.usage = TokenUsage()
        self._cost = 0.0
        self._cost_unknown = False

    def record(self, response: LLMResponse) -> None:
        """Add one LLM response to the totals."""
        self.calls += 1
        self.usage = self.usage + response.usage
        if response.cost_usd is None:
            self._cost_unknown = True
        else:
            self._cost += response.cost_usd

    def record_cache_hit(self) -> None:
        """Count one score served from the cache."""
        self.cache_hits += 1

    @property
    def cost_usd(self) -> float | None:
        """Total cost so far, or None when any price was unknown."""
        return None if self._cost_unknown else self._cost

    def summary_line(self, model: str) -> str:
        """One-line human summary: calls, cache hits, tokens, cost."""
        cost = self.cost_usd
        cost_text = "cost unknown" if cost is None else f"cost ${cost:.4f}"
        return (
            f"AI usage ({model}): {self.calls} calls, {self.cache_hits} cache hits, "
            f"{self.usage.total_tokens} tokens "
            f"({self.usage.prompt_tokens} in / {self.usage.completion_tokens} out), {cost_text}"
        )
