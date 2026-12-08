"""Token and cost accounting (WP2)."""

from __future__ import annotations

from job_scout.interfaces import LLMResponse, TokenUsage


def estimate_cost_usd(model: str, usage: TokenUsage) -> float | None:
    """Estimated cost in USD, or None when the model price is unknown."""
    raise NotImplementedError


class UsageTracker:
    """Accumulates LLM calls, cache hits, tokens and cost for one run."""

    calls: int
    cache_hits: int
    usage: TokenUsage

    def __init__(self) -> None:
        """Start with zero counters."""
        raise NotImplementedError

    def record(self, response: LLMResponse) -> None:
        """Add one LLM response to the totals."""
        raise NotImplementedError

    def record_cache_hit(self) -> None:
        """Count one score served from the cache."""
        raise NotImplementedError

    @property
    def cost_usd(self) -> float | None:
        """Total cost so far, or None when any price was unknown."""
        raise NotImplementedError

    def summary_line(self, model: str) -> str:
        """One-line human summary: calls, cache hits, tokens, cost."""
        raise NotImplementedError
