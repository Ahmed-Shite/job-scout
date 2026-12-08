"""Tests for ``ScoreCache``."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from job_scout.interfaces import CacheKey, ScoreResult, StorageError, TokenUsage
from job_scout.llm.cache import ScoreCache


def _key(job: str = "j1", model: str = "m") -> CacheKey:
    return CacheKey(job_hash=job, profile_hash="p1", model=model, prompt_version="v1")


def _result(score: int = 77) -> ScoreResult:
    return ScoreResult(score=score, fit_summary="Good. Fit.", matched_skills=["Python"])


def test_miss_then_hit(tmp_path: Path) -> None:
    with ScoreCache(tmp_path / "sub" / "cache.db") as cache:
        assert cache.get(_key()) is None
        cache.put(_key(), _result(), TokenUsage(prompt_tokens=10, completion_tokens=5))
        hit = cache.get(_key())
    assert hit == _result()


def test_persists_across_connections(tmp_path: Path) -> None:
    db = tmp_path / "cache.db"
    with ScoreCache(db) as cache:
        cache.put(_key(), _result(), TokenUsage())
    with ScoreCache(db) as cache:
        assert cache.get(_key()) is not None


def test_keys_are_separate_and_put_replaces(tmp_path: Path) -> None:
    with ScoreCache(tmp_path / "c.db") as cache:
        cache.put(_key(), _result(10), TokenUsage())
        cache.put(_key(model="other"), _result(20), TokenUsage())
        cache.put(_key(), _result(30), TokenUsage())
        first = cache.get(_key())
        other = cache.get(_key(model="other"))
    assert first is not None
    assert other is not None
    assert first.score == 30
    assert other.score == 20


def test_schema_and_usage_columns(tmp_path: Path) -> None:
    db = tmp_path / "c.db"
    with ScoreCache(db) as cache:
        cache.put(_key(), _result(), TokenUsage(prompt_tokens=7, completion_tokens=3))
    row = (
        sqlite3.connect(db)
        .execute(
            "SELECT job_hash, profile_hash, model, prompt_version, prompt_tokens, "
            "completion_tokens, created_at FROM score_cache"
        )
        .fetchone()
    )
    assert row[:6] == ("j1", "p1", "m", "v1", 7, 3)
    assert row[6]


def test_invalid_stored_row_is_a_miss(tmp_path: Path) -> None:
    db = tmp_path / "c.db"
    with ScoreCache(db) as cache:
        cache.put(_key(), _result(), TokenUsage())
        conn = sqlite3.connect(db)
        conn.execute("UPDATE score_cache SET result_json = '{\"score\": 500}'")
        conn.commit()
        conn.close()
        assert cache.get(_key()) is None


def test_in_memory_database() -> None:
    cache = ScoreCache(":memory:")
    cache.put(_key(), _result(), TokenUsage())
    assert cache.get(_key()) is not None
    cache.close()


def test_unopenable_path_raises_storage_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(StorageError):
        ScoreCache(blocker / "cache.db")


def test_closed_cache_raises_storage_error(tmp_path: Path) -> None:
    cache = ScoreCache(tmp_path / "c.db")
    cache.close()
    with pytest.raises(StorageError):
        cache.get(_key())
    with pytest.raises(StorageError):
        cache.put(_key(), _result(), TokenUsage())
