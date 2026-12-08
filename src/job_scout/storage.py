"""SQLite implementation of ``interfaces.Storage`` (WP1)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from types import TracebackType
from typing import Self

from job_scout.interfaces import (
    Job,
    JobQuery,
    JobRecord,
    JobStatus,
    RunStats,
    ScoredJob,
    SeenOutcome,
)

SCHEMA_VERSION: int = 1


class SQLiteStorage:
    """Per-profile persistence in a SQLite file (``":memory:"`` allowed)."""

    def __init__(self, db_path: Path | str) -> None:
        """Open (and create, with parent dir and schema) the database."""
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

    def close(self) -> None:
        """Close the connection."""
        raise NotImplementedError

    def upsert_jobs(self, jobs: Sequence[Job]) -> int:
        """Insert new jobs or refresh existing ones; return how many were new."""
        raise NotImplementedError

    def seen_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        """Return the subset of ``job_ids`` already marked seen."""
        raise NotImplementedError

    def seen_fuzzy_keys(self, keys: Iterable[str]) -> set[str]:
        """Return the subset of fuzzy keys belonging to seen jobs."""
        raise NotImplementedError

    def mark_seen(self, job_id: str, outcome: SeenOutcome, reason: str | None = None) -> None:
        """Mark a job as fully processed."""
        raise NotImplementedError

    def save_score(self, scored: ScoredJob, run_id: int | None) -> None:
        """Store (or replace) a score."""
        raise NotImplementedError

    def get_score(self, job_id: str) -> ScoredJob | None:
        """Latest score for a job (any model), or None."""
        raise NotImplementedError

    def get_job(self, job_id: str) -> Job | None:
        """Stored job by full id, or None."""
        raise NotImplementedError

    def resolve_job_id(self, id_or_prefix: str) -> str:
        """Full job id from an id or unique prefix (min 4 chars)."""
        raise NotImplementedError

    def get_status(self, job_id: str) -> JobStatus:
        """Current status; ``NEW`` if never set."""
        raise NotImplementedError

    def set_status(self, job_id: str, status: JobStatus, note: str | None = None) -> None:
        """Set the tracking status of a job."""
        raise NotImplementedError

    def list_jobs(self, query: JobQuery) -> list[JobRecord]:
        """Matching jobs sorted by score desc (unscored last), then first_seen_at desc."""
        raise NotImplementedError

    def start_run(self, stats: RunStats) -> int:
        """Insert a run row and return its id."""
        raise NotImplementedError

    def finish_run(self, stats: RunStats) -> None:
        """Update the run row identified by ``stats.run_id``."""
        raise NotImplementedError

    def latest_run(self) -> RunStats | None:
        """Most recent run, or None."""
        raise NotImplementedError
