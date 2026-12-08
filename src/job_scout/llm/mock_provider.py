"""Deterministic offline provider used for tests and dry runs (WP2)."""

from __future__ import annotations

from job_scout.interfaces import LLMResponse


class MockProvider:
    """``LLMProvider`` that returns deterministic, free, offline answers."""

    calls: int

    def __init__(self, model: str = "mock/deterministic") -> None:
        """Create a mock provider with a call counter of zero."""
        raise NotImplementedError

    @property
    def name(self) -> str:
        """Always ``"mock"``."""
        raise NotImplementedError

    @property
    def model(self) -> str:
        """The mock model string."""
        raise NotImplementedError

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        """Return a deterministic answer and increment ``calls``."""
        raise NotImplementedError
