"""Persistent AI score cache (WP2)."""

from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import Self

from job_scout.interfaces import CacheKey, ScoreResult, TokenUsage


class ScoreCache:
    """SQLite cache of validated ``ScoreResult`` objects."""

    def __init__(self, db_path: Path | str) -> None:
        """Open (and create) the cache database."""
        raise NotImplementedError

    def get(self, key: CacheKey) -> ScoreResult | None:
        """Cached result for ``key``, or None (also when the stored row is invalid)."""
        raise NotImplementedError

    def put(self, key: CacheKey, result: ScoreResult, usage: TokenUsage) -> None:
        """Store a validated result."""
        raise NotImplementedError

    def close(self) -> None:
        """Close the database."""
        raise NotImplementedError

    def __enter__(self) -> Self:
        """Enter the context manager."""
        raise NotImplementedError

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the database."""
        raise NotImplementedError
