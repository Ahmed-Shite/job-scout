"""Persistent AI score cache (WP2)."""

from __future__ import annotations

import logging
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Self

from pydantic import ValidationError

from job_scout.interfaces import CacheKey, ScoreResult, StorageError, TokenUsage

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS score_cache (
    cache_key         TEXT PRIMARY KEY,
    job_hash          TEXT NOT NULL,
    profile_hash      TEXT NOT NULL,
    model             TEXT NOT NULL,
    prompt_version    TEXT NOT NULL,
    result_json       TEXT NOT NULL,
    prompt_tokens     INTEGER NOT NULL,
    completion_tokens INTEGER NOT NULL,
    created_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_profile_model ON score_cache(profile_hash, model);
"""


class ScoreCache:
    """SQLite cache of validated ``ScoreResult`` objects."""

    def __init__(self, db_path: Path | str) -> None:
        """Open (and create) the cache database."""
        try:
            if str(db_path) != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(db_path))
            self._conn.executescript(_SCHEMA)
        except (sqlite3.Error, OSError) as exc:
            raise StorageError(
                f"Cannot open the AI score cache at {db_path}: {exc}",
                hint="Check that the folder is writable, or delete the file to start fresh.",
            ) from exc

    def get(self, key: CacheKey) -> ScoreResult | None:
        """Cached result for ``key``, or None (also when the stored row is invalid)."""
        try:
            row = self._conn.execute(
                "SELECT result_json FROM score_cache WHERE cache_key = ?", (key.digest(),)
            ).fetchone()
        except sqlite3.Error as exc:
            raise StorageError(f"Cannot read the AI score cache: {exc}") from exc
        if row is None:
            return None
        try:
            return ScoreResult.model_validate_json(row[0])
        except ValidationError:
            logger.warning("cache row invalid, treating as miss key=%s", key.digest()[:12])
            return None

    def put(self, key: CacheKey, result: ScoreResult, usage: TokenUsage) -> None:
        """Store a validated result."""
        params = (
            key.digest(),
            key.job_hash,
            key.profile_hash,
            key.model,
            key.prompt_version,
            result.model_dump_json(),
            usage.prompt_tokens,
            usage.completion_tokens,
            datetime.now(UTC).isoformat(),
        )
        try:
            with self._conn:
                self._conn.execute(
                    "INSERT OR REPLACE INTO score_cache VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    params,
                )
        except sqlite3.Error as exc:
            raise StorageError(f"Cannot write to the AI score cache: {exc}") from exc

    def close(self) -> None:
        """Close the database."""
        self._conn.close()

    def __enter__(self) -> Self:
        """Enter the context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the database."""
        self.close()
