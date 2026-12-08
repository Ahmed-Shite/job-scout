"""SQLite implementation of ``interfaces.Storage`` (WP1)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from job_scout.interfaces import (
    Job,
    JobNotFoundError,
    JobQuery,
    JobRecord,
    JobStatus,
    RunStats,
    ScoredJob,
    ScoreResult,
    SeenOutcome,
    StorageError,
    utcnow,
)

logger = logging.getLogger(__name__)

SCHEMA_VERSION: int = 2

_CHUNK = 500
_MIN_PREFIX_CHARS = 4

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id        TEXT PRIMARY KEY,
    canonical_url TEXT NOT NULL,
    fuzzy_key     TEXT NOT NULL,
    content_hash  TEXT NOT NULL,
    source        TEXT NOT NULL,
    title         TEXT NOT NULL,
    company       TEXT NOT NULL,
    location      TEXT NOT NULL,
    country       TEXT,
    remote_type   TEXT NOT NULL,
    posted_at     TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    data          TEXT NOT NULL,
    apply_url     TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_fuzzy_key  ON jobs(fuzzy_key);
CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen_at);

CREATE TABLE IF NOT EXISTS runs (
    run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    dry_run     INTEGER NOT NULL,
    stats_json  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS seen (
    job_id  TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    outcome TEXT NOT NULL,
    reason  TEXT,
    seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_seen_outcome ON seen(outcome);

CREATE TABLE IF NOT EXISTS scores (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id         TEXT NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    run_id         INTEGER REFERENCES runs(run_id),
    model          TEXT NOT NULL,
    profile_hash   TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    score          INTEGER NOT NULL,
    tier           TEXT NOT NULL,
    prerank_score  REAL NOT NULL,
    result_json    TEXT NOT NULL,
    cached         INTEGER NOT NULL,
    scored_at      TEXT NOT NULL,
    UNIQUE (job_id, model, profile_hash, prompt_version)
);
CREATE INDEX IF NOT EXISTS idx_scores_job   ON scores(job_id, scored_at);
CREATE INDEX IF NOT EXISTS idx_scores_score ON scores(score);
CREATE INDEX IF NOT EXISTS idx_scores_run   ON scores(run_id);

CREATE TABLE IF NOT EXISTS status (
    job_id     TEXT PRIMARY KEY REFERENCES jobs(job_id) ON DELETE CASCADE,
    status     TEXT NOT NULL,
    note       TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_status_status ON status(status);
"""

_UPSERT_JOB = """
INSERT INTO jobs (job_id, canonical_url, fuzzy_key, content_hash, source, title, company,
                  location, country, remote_type, posted_at, first_seen_at, last_seen_at, data,
                  apply_url)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(job_id) DO UPDATE SET
    canonical_url = excluded.canonical_url,
    fuzzy_key     = excluded.fuzzy_key,
    content_hash  = excluded.content_hash,
    source        = excluded.source,
    title         = excluded.title,
    company       = excluded.company,
    location      = excluded.location,
    country       = excluded.country,
    remote_type   = excluded.remote_type,
    posted_at     = excluded.posted_at,
    last_seen_at  = excluded.last_seen_at,
    data          = excluded.data,
    apply_url     = excluded.apply_url
"""

_UPSERT_SCORE = """
INSERT INTO scores (job_id, run_id, model, profile_hash, prompt_version, score, tier,
                    prerank_score, result_json, cached, scored_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(job_id, model, profile_hash, prompt_version) DO UPDATE SET
    run_id        = excluded.run_id,
    score         = excluded.score,
    tier          = excluded.tier,
    prerank_score = excluded.prerank_score,
    result_json   = excluded.result_json,
    cached        = excluded.cached,
    scored_at     = excluded.scored_at
"""

_SCORE_COLUMNS = (
    "s.model AS s_model, s.profile_hash AS s_profile_hash, s.prompt_version AS s_prompt_version, "
    "s.prerank_score AS s_prerank_score, s.result_json AS s_result_json, "
    "s.cached AS s_cached, s.scored_at AS s_scored_at"
)
_LATEST_SCORE_JOIN = (
    "LEFT JOIN scores s ON s.id = (SELECT id FROM scores WHERE job_id = j.job_id "
    "ORDER BY scored_at DESC, id DESC LIMIT 1)"
)


def _iso(value: datetime) -> str:
    return value.isoformat()


def _chunks(items: Sequence[str], size: int = _CHUNK) -> Iterator[Sequence[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _placeholders(count: int) -> str:
    return ",".join("?" * count)


def _scored_from_row(job: Job, row: sqlite3.Row) -> ScoredJob:
    return ScoredJob(
        job=job,
        result=ScoreResult.model_validate_json(row["s_result_json"]),
        model=row["s_model"],
        profile_hash=row["s_profile_hash"],
        prompt_version=row["s_prompt_version"],
        prerank_score=row["s_prerank_score"],
        scored_at=datetime.fromisoformat(row["s_scored_at"]),
        cached=bool(row["s_cached"]),
    )


class SQLiteStorage:
    """Per-profile persistence in a SQLite file (``":memory:"`` allowed)."""

    def __init__(self, db_path: Path | str) -> None:
        """Open (and create, with parent dir and schema) the database."""
        target = str(db_path)
        try:
            if target != ":memory:":
                Path(target).expanduser().parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(target)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._init_schema()
        except (sqlite3.Error, OSError) as exc:
            raise StorageError(
                f"Cannot open database {target}: {exc}",
                hint="check that the path is writable and not locked by another process",
            ) from exc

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

    def close(self) -> None:
        """Close the connection."""
        self._conn.close()

    # ------------------------------------------------------------------ #
    # internals
    # ------------------------------------------------------------------ #

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(_SCHEMA)
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = 'schema_version'"
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
                return
            version = int(row["value"])
            if version > SCHEMA_VERSION:
                raise StorageError(
                    f"Database schema version {version} is newer than this program supports "
                    f"({SCHEMA_VERSION}).",
                    hint="upgrade job-scout",
                )
            self._migrate(version)
            self._conn.execute(
                "UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(SCHEMA_VERSION),)
            )

    def _migrate(self, from_version: int) -> None:
        """Bring an older database up to ``SCHEMA_VERSION`` (run inside the open transaction)."""
        if from_version < 2:  # v2: jobs.apply_url (direct application link)
            columns = {row["name"] for row in self._conn.execute("PRAGMA table_info(jobs)")}
            if "apply_url" not in columns:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN apply_url TEXT")

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Transaction that commits on success and wraps ``sqlite3.Error`` in ``StorageError``."""
        try:
            with self._conn:
                yield self._conn
        except sqlite3.Error as exc:
            raise StorageError(f"Database error: {exc}") from exc

    def _require_job(self, conn: sqlite3.Connection, job_id: str) -> None:
        if conn.execute("SELECT 1 FROM jobs WHERE job_id = ?", (job_id,)).fetchone() is None:
            raise JobNotFoundError(f"No stored job with id {job_id}")

    def _select_in(self, sql: str, values: Iterable[str], extra: tuple[str, ...] = ()) -> set[str]:
        """Run ``sql`` (one ``{marks}`` slot) over ``values`` in chunks; collect column 0.

        ``extra`` parameters follow the chunk's values.
        """
        unique = list(dict.fromkeys(values))
        found: set[str] = set()
        with self._tx() as conn:
            for chunk in _chunks(unique):
                rows = conn.execute(sql.format(marks=_placeholders(len(chunk))), (*chunk, *extra))
                found.update(row[0] for row in rows)
        return found

    @staticmethod
    def _job_params(job: Job, now: str) -> tuple[Any, ...]:
        return (
            job.job_id,
            job.canonical_url,
            job.fuzzy_key(),
            job.content_hash(),
            job.source,
            job.title,
            job.company,
            job.location,
            job.country,
            job.remote_type.value,
            _iso(job.posted_at) if job.posted_at else None,
            now,
            now,
            job.model_dump_json(),
            job.apply_url,
        )

    # ------------------------------------------------------------------ #
    # jobs
    # ------------------------------------------------------------------ #

    def upsert_jobs(self, jobs: Sequence[Job]) -> int:
        """Insert new jobs or refresh existing ones; return how many were new."""
        now = _iso(utcnow())
        new_count = 0
        with self._tx() as conn:
            for job in jobs:
                exists = conn.execute("SELECT 1 FROM jobs WHERE job_id = ?", (job.job_id,))
                if exists.fetchone() is None:
                    new_count += 1
                conn.execute(_UPSERT_JOB, self._job_params(job, now))
        logger.debug("storage upsert_jobs total=%d new=%d", len(jobs), new_count)
        return new_count

    def seen_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        """Return the subset of ``job_ids`` already marked seen."""
        return self._select_in("SELECT job_id FROM seen WHERE job_id IN ({marks})", job_ids)

    def seen_fuzzy_keys(self, keys: Iterable[str], since: datetime | None = None) -> set[str]:
        """Return the subset of fuzzy keys belonging to seen jobs (first seen after ``since``)."""
        sql = (
            "SELECT DISTINCT j.fuzzy_key FROM jobs j JOIN seen s ON s.job_id = j.job_id "
            "WHERE j.fuzzy_key IN ({marks})"
        )
        if since is None:
            return self._select_in(sql, keys)
        return self._select_in(sql + " AND j.first_seen_at >= ?", keys, (_iso(since),))

    def mark_seen(self, job_id: str, outcome: SeenOutcome, reason: str | None = None) -> None:
        """Mark a job as fully processed."""
        with self._tx() as conn:
            self._require_job(conn, job_id)
            conn.execute(
                "INSERT INTO seen (job_id, outcome, reason, seen_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(job_id) DO UPDATE SET outcome = excluded.outcome, "
                "reason = excluded.reason, seen_at = excluded.seen_at",
                (job_id, outcome.value, reason, _iso(utcnow())),
            )

    def get_job(self, job_id: str) -> Job | None:
        """Stored job by full id, or None."""
        with self._tx() as conn:
            row = conn.execute("SELECT data FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return None if row is None else Job.model_validate_json(row["data"])

    def resolve_job_id(self, id_or_prefix: str) -> str:
        """Full job id from an id or unique prefix (min 4 chars)."""
        prefix = id_or_prefix.strip().lower()
        if len(prefix) < _MIN_PREFIX_CHARS:
            raise JobNotFoundError(
                f"Job id {id_or_prefix!r} is too short.",
                hint=f"use at least {_MIN_PREFIX_CHARS} characters of the job id",
            )
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT job_id FROM jobs WHERE substr(job_id, 1, ?) = ? LIMIT 2",
                (len(prefix), prefix),
            ).fetchall()
        if not rows:
            raise JobNotFoundError(f"No job matches {id_or_prefix!r}.")
        if len(rows) > 1:
            raise JobNotFoundError(
                f"Job id prefix {id_or_prefix!r} matches more than one job.",
                hint="use a longer prefix",
            )
        return str(rows[0]["job_id"])

    # ------------------------------------------------------------------ #
    # scores
    # ------------------------------------------------------------------ #

    def save_score(self, scored: ScoredJob, run_id: int | None) -> None:
        """Store (or replace) a score."""
        job = scored.job
        with self._tx() as conn:
            if (
                conn.execute("SELECT 1 FROM jobs WHERE job_id = ?", (job.job_id,)).fetchone()
                is None
            ):
                conn.execute(_UPSERT_JOB, self._job_params(job, _iso(utcnow())))
            conn.execute(
                _UPSERT_SCORE,
                (
                    job.job_id,
                    run_id,
                    scored.model,
                    scored.profile_hash,
                    scored.prompt_version,
                    scored.result.score,
                    scored.tier.value,
                    scored.prerank_score,
                    scored.result.model_dump_json(),
                    int(scored.cached),
                    _iso(scored.scored_at),
                ),
            )

    def get_score(self, job_id: str) -> ScoredJob | None:
        """Latest score for a job (any model), or None."""
        sql = (
            f"SELECT j.data AS data, {_SCORE_COLUMNS} FROM jobs j {_LATEST_SCORE_JOIN} "
            "WHERE j.job_id = ? AND s.id IS NOT NULL"
        )
        with self._tx() as conn:
            row = conn.execute(sql, (job_id,)).fetchone()
        if row is None:
            return None
        return _scored_from_row(Job.model_validate_json(row["data"]), row)

    # ------------------------------------------------------------------ #
    # status
    # ------------------------------------------------------------------ #

    def get_status(self, job_id: str) -> JobStatus:
        """Current status; ``NEW`` if never set."""
        with self._tx() as conn:
            self._require_job(conn, job_id)
            row = conn.execute("SELECT status FROM status WHERE job_id = ?", (job_id,)).fetchone()
        return JobStatus.NEW if row is None else JobStatus(row["status"])

    def set_status(self, job_id: str, status: JobStatus, note: str | None = None) -> None:
        """Set the tracking status of a job."""
        with self._tx() as conn:
            self._require_job(conn, job_id)
            conn.execute(
                "INSERT INTO status (job_id, status, note, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(job_id) DO UPDATE SET status = excluded.status, "
                "note = excluded.note, updated_at = excluded.updated_at",
                (job_id, status.value, note, _iso(utcnow())),
            )

    # ------------------------------------------------------------------ #
    # listing
    # ------------------------------------------------------------------ #

    @staticmethod
    def _list_filters(query: JobQuery) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if query.scored_only or query.min_score is not None or query.run_id is not None:
            clauses.append("s.id IS NOT NULL")
        if query.statuses is not None:
            clauses.append(f"COALESCE(st.status, 'new') IN ({_placeholders(len(query.statuses))})")
            params.extend(status.value for status in query.statuses)
        if query.min_score is not None:
            clauses.append("s.score >= ?")
            params.append(query.min_score)
        if query.run_id is not None:
            clauses.append("s.run_id = ?")
            params.append(query.run_id)
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def list_jobs(self, query: JobQuery) -> list[JobRecord]:
        """Matching jobs sorted by score desc (unscored last), then first_seen_at desc."""
        where, params = self._list_filters(query)
        sql = (
            "SELECT j.data AS data, j.first_seen_at AS first_seen_at, "
            "st.status AS st_status, st.note AS st_note, s.id AS s_id, "
            "s.score AS s_score, "
            + _SCORE_COLUMNS
            + " FROM jobs j "
            + _LATEST_SCORE_JOIN
            + " LEFT JOIN status st ON st.job_id = j.job_id"
            + where
            + " ORDER BY (s.id IS NULL), s.score DESC, j.first_seen_at DESC, j.job_id LIMIT ?"
        )
        with self._tx() as conn:
            rows = conn.execute(sql, (*params, query.limit)).fetchall()
        return [self._record_from_row(row) for row in rows]

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> JobRecord:
        job = Job.model_validate_json(row["data"])
        return JobRecord(
            job=job,
            status=JobStatus(row["st_status"]) if row["st_status"] else JobStatus.NEW,
            status_note=row["st_note"],
            first_seen_at=datetime.fromisoformat(row["first_seen_at"]),
            scored=_scored_from_row(job, row) if row["s_id"] is not None else None,
        )

    # ------------------------------------------------------------------ #
    # runs
    # ------------------------------------------------------------------ #

    def start_run(self, stats: RunStats) -> int:
        """Insert a run row and return its id (also stored on ``stats.run_id``)."""
        with self._tx() as conn:
            cursor = conn.execute(
                "INSERT INTO runs (started_at, finished_at, dry_run, stats_json) "
                "VALUES (?, ?, ?, ?)",
                (
                    _iso(stats.started_at),
                    _iso(stats.finished_at) if stats.finished_at else None,
                    int(stats.dry_run),
                    stats.model_dump_json(),
                ),
            )
            run_id = int(cursor.lastrowid or 0)
            stats.run_id = run_id
            conn.execute(
                "UPDATE runs SET stats_json = ? WHERE run_id = ?",
                (stats.model_dump_json(), run_id),
            )
        return run_id

    def finish_run(self, stats: RunStats) -> None:
        """Update the run row identified by ``stats.run_id``."""
        if stats.run_id is None:
            raise StorageError("Cannot finish a run that was never started (run_id is None).")
        with self._tx() as conn:
            cursor = conn.execute(
                "UPDATE runs SET finished_at = ?, dry_run = ?, stats_json = ? WHERE run_id = ?",
                (
                    _iso(stats.finished_at) if stats.finished_at else None,
                    int(stats.dry_run),
                    stats.model_dump_json(),
                    stats.run_id,
                ),
            )
            if cursor.rowcount == 0:
                raise StorageError(f"No run with id {stats.run_id}.")

    def latest_run(self) -> RunStats | None:
        """Most recent run, or None."""
        with self._tx() as conn:
            row = conn.execute(
                "SELECT run_id, stats_json FROM runs ORDER BY run_id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        stats = RunStats.model_validate_json(row["stats_json"])
        stats.run_id = int(row["run_id"])
        return stats
