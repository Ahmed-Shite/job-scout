"""Tests for ``llm.cost``."""

from __future__ import annotations

import pytest

from job_scout.interfaces import LLMResponse, TokenUsage
from job_scout.llm.cost import UsageTracker, estimate_cost_usd


def _resp(prompt: int, completion: int, cost: float | None) -> LLMResponse:
    return LLMResponse(
        text="x",
        model="m",
        usage=TokenUsage(prompt_tokens=prompt, completion_tokens=completion),
        cost_usd=cost,
    )


def test_free_models_cost_zero() -> None:
    usage = TokenUsage(prompt_tokens=1000, completion_tokens=1000)
    assert estimate_cost_usd("mock/deterministic", usage) == 0.0
    assert estimate_cost_usd("ollama/llama3.1", usage) == 0.0


def test_known_model_uses_litellm_pricing() -> None:
    usage = TokenUsage(prompt_tokens=1_000_000, completion_tokens=0)
    cost = estimate_cost_usd("openai/gpt-4o-mini", usage)
    assert cost is not None
    assert 0 < cost < 5


def test_unknown_model_is_none() -> None:
    assert estimate_cost_usd("nobody/not-a-model", TokenUsage(prompt_tokens=1)) is None


def test_tracker_accumulates() -> None:
    tracker = UsageTracker()
    tracker.record(_resp(100, 50, 0.01))
    tracker.record(_resp(10, 5, 0.02))
    tracker.record_cache_hit()
    assert tracker.calls == 2
    assert tracker.cache_hits == 1
    assert tracker.usage.total_tokens == 165
    assert tracker.cost_usd == pytest.approx(0.03)
    line = tracker.summary_line("m")
    assert "2 calls" in line
    assert "1 cache hits" in line
    assert "165 tokens" in line
    assert "$0.0300" in line


def test_unknown_price_makes_total_unknown() -> None:
    tracker = UsageTracker()
    tracker.record(_resp(1, 1, 0.5))
    tracker.record(_resp(1, 1, None))
    assert tracker.cost_usd is None
    assert "cost unknown" in tracker.summary_line("m")


def test_fresh_tracker_is_zero() -> None:
    tracker = UsageTracker()
    assert tracker.cost_usd == 0.0
    assert "0 calls" in tracker.summary_line("m")
