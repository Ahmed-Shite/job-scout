"""Tests for ``job_scout.storage.SQLiteStorage``."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from job_scout.interfaces import (
    Job,
    JobNotFoundError,
    JobQuery,
    JobStatus,
    RunStats,
    ScoredJob,
    ScoreResult,
    SeenOutcome,
    SourceRunResult,
    Storage,
    StorageError,
    Tier,
)
from job_scout.storage import SCHEMA_VERSION, SQLiteStorage

MakeJob = Callable[..., Job]


@pytest.fixture
def storage() -> Iterator[SQLiteStorage]:
    with SQLiteStorage(":memory:") as db:
        yield db


def scored(
    job: Job,
    score: int = 70,
    *,
    model: str = "m1",
    profile_hash: str = "p1",
    prompt_version: str = "v1",
    when: datetime | None = None,
    cached: bool = False,
) -> ScoredJob:
    return ScoredJob(
        job=job,
        result=ScoreResult(score=score, fit_summary="Fits. Well.", matched_skills=["Python"]),
        model=model,
        profile_hash=profile_hash,
        prompt_version=prompt_version,
        prerank_score=0.5,
        scored_at=when or datetime.now(UTC),
        cached=cached,
    )


class TestOpening:
    def test_satisfies_storage_protocol(self, storage: SQLiteStorage) -> None:
        impl: Storage = storage
        assert impl is storage

    def test_creates_parent_dirs_and_persists(self, tmp_path: Path, make_job: MakeJob) -> None:
        path = tmp_path / "a" / "b" / "jobs.db"
        job = make_job()
        with SQLiteStorage(path) as db:
            db.upsert_jobs([job])
        assert path.exists()
        with SQLiteStorage(str(path)) as db:
            assert db.get_job(job.job_id) == job

    def test_schema_version_stored(self, storage: SQLiteStorage) -> None:
        row = storage._conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        assert row["value"] == str(SCHEMA_VERSION)

    def test_apply_url_is_stored_in_its_own_column(self, make_job: MakeJob) -> None:
        job = make_job(apply_url="https://boards.greenhouse.io/acme/jobs/1")
        with SQLiteStorage(":memory:") as db:
            db.upsert_jobs([job])
            row = db._conn.execute("SELECT apply_url FROM jobs").fetchone()
            assert row["apply_url"] == "https://boards.greenhouse.io/acme/jobs/1"
            assert db.get_job(job.job_id) == job

    def test_version_1_database_is_migrated(self, tmp_path: Path, make_job: MakeJob) -> None:
        path = tmp_path / "old.db"
        job = make_job()
        with SQLiteStorage(path) as db:
            db.upsert_jobs([job])
            db._conn.execute("ALTER TABLE jobs DROP COLUMN apply_url")
            db._conn.execute("UPDATE meta SET value='1' WHERE key='schema_version'")
            db._conn.commit()
        with SQLiteStorage(path) as db:
            columns = {r["name"] for r in db._conn.execute("PRAGMA table_info(jobs)")}
            assert "apply_url" in columns
            version = db._conn.execute("SELECT value FROM meta WHERE key='schema_version'")
            assert version.fetchone()["value"] == str(SCHEMA_VERSION)
            assert db.get_job(job.job_id) == job  # existing rows survive

    def test_reopening_is_idempotent(self, tmp_path: Path) -> None:
        path = tmp_path / "jobs.db"
        SQLiteStorage(path).close()
        SQLiteStorage(path).close()

    def test_newer_schema_is_refused(self, tmp_path: Path) -> None:
        path = tmp_path / "jobs.db"
        with SQLiteStorage(path) as db:
            db._conn.execute("UPDATE meta SET value='99' WHERE key='schema_version'")
            db._conn.commit()
        with pytest.raises(StorageError, match="newer"):
            SQLiteStorage(path)

    def test_unopenable_path_raises_storage_error(self, tmp_path: Path) -> None:
        blocker = tmp_path / "file"
        blocker.write_text("x")
        with pytest.raises(StorageError):
            SQLiteStorage(blocker / "jobs.db")

    def test_use_after_close_raises_storage_error(self, make_job: MakeJob) -> None:
        db = SQLiteStorage(":memory:")
        db.close()
        with pytest.raises(StorageError):
            db.get_job("abc")

    def test_foreign_keys_on(self, storage: SQLiteStorage) -> None:
        assert storage._conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    def test_corrupt_file_raises_storage_error(self, tmp_path: Path) -> None:
        path = tmp_path / "jobs.db"
        path.write_bytes(b"this is not a sqlite database at all" * 100)
        with pytest.raises(StorageError):
            SQLiteStorage(path)


class TestJobs:
    def test_upsert_counts_new_only(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        a, b = make_job(), make_job()
        assert storage.upsert_jobs([a, b]) == 2
        assert storage.upsert_jobs([a, b]) == 0
        assert storage.upsert_jobs([a, make_job()]) == 1

    def test_upsert_duplicates_in_one_call_count_once(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        a = make_job()
        assert storage.upsert_jobs([a, a]) == 1

    def test_get_job_roundtrip(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job(country="FR", posted_at=datetime(2025, 1, 1, tzinfo=UTC), tags=["x"])
        storage.upsert_jobs([job])
        assert storage.get_job(job.job_id) == job
        assert storage.get_job("0000000000000000") is None

    def test_upsert_refreshes_but_keeps_first_seen(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        job = make_job(description="old")
        storage.upsert_jobs([job])
        first = storage._conn.execute("SELECT first_seen_at FROM jobs").fetchone()[0]
        updated = job.model_copy(update={"description": "new text"})
        storage.upsert_jobs([updated])
        row = storage._conn.execute("SELECT first_seen_at, data FROM jobs").fetchone()
        assert row["first_seen_at"] == first
        stored = storage.get_job(job.job_id)
        assert stored is not None
        assert stored.description == "new text"

    def test_upsert_empty(self, storage: SQLiteStorage) -> None:
        assert storage.upsert_jobs([]) == 0


class TestResolveJobId:
    def test_full_id_and_prefix(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        assert storage.resolve_job_id(job.job_id) == job.job_id
        assert storage.resolve_job_id(job.job_id[:8]) == job.job_id
        assert storage.resolve_job_id(job.job_id[:4].upper()) == job.job_id
        assert storage.resolve_job_id(f"  {job.job_id[:6]} ") == job.job_id

    def test_too_short(self, storage: SQLiteStorage) -> None:
        with pytest.raises(JobNotFoundError, match="too short"):
            storage.resolve_job_id("abc")

    def test_not_found(self, storage: SQLiteStorage) -> None:
        with pytest.raises(JobNotFoundError, match="No job matches"):
            storage.resolve_job_id("abcdef")

    def test_ambiguous(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        jobs = [make_job() for _ in range(3)]
        storage.upsert_jobs(jobs)
        # Force an ambiguity by inserting a second id sharing a 4-char prefix.
        first = jobs[0].job_id
        storage._conn.execute(
            "INSERT INTO jobs SELECT ?, canonical_url, fuzzy_key, content_hash, source, title, "
            "company, location, country, remote_type, posted_at, first_seen_at, last_seen_at, "
            "data, apply_url FROM jobs WHERE job_id = ?",
            (first[:4] + "ffffffffffff", first),
        )
        with pytest.raises(JobNotFoundError, match="more than one"):
            storage.resolve_job_id(first[:4])

    def test_like_wildcards_are_not_special(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        storage.upsert_jobs([make_job()])
        with pytest.raises(JobNotFoundError):
            storage.resolve_job_id("%%%%")


class TestSeen:
    def test_mark_and_query(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        a, b = make_job(), make_job()
        storage.upsert_jobs([a, b])
        storage.mark_seen(a.job_id, SeenOutcome.FILTERED, "too old")
        assert storage.seen_job_ids([a.job_id, b.job_id, "nope"]) == {a.job_id}
        assert storage.seen_fuzzy_keys([a.fuzzy_key(), "x|y|z"]) == {a.fuzzy_key()}

    def test_mark_seen_twice_updates(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        storage.mark_seen(job.job_id, SeenOutcome.PRERANK_CUT)
        storage.mark_seen(job.job_id, SeenOutcome.SCORED, "later")
        row = storage._conn.execute("SELECT outcome, reason FROM seen").fetchone()
        assert (row["outcome"], row["reason"]) == ("scored", "later")

    def test_mark_seen_unknown_job(self, storage: SQLiteStorage) -> None:
        with pytest.raises(JobNotFoundError):
            storage.mark_seen("0000000000000000", SeenOutcome.SCORED)

    def test_unseen_job_not_reported(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        assert storage.seen_job_ids([job.job_id]) == set()
        assert storage.seen_fuzzy_keys([job.fuzzy_key()]) == set()

    def test_empty_and_generator_inputs(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        storage.mark_seen(job.job_id, SeenOutcome.SCORED)
        assert storage.seen_job_ids([]) == set()
        assert storage.seen_job_ids(i for i in [job.job_id]) == {job.job_id}

    def test_more_ids_than_one_chunk(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        storage.mark_seen(job.job_id, SeenOutcome.SCORED)
        ids = [f"{i:016x}" for i in range(1200)] + [job.job_id]
        assert storage.seen_job_ids(ids) == {job.job_id}


class TestScores:
    def test_save_and_get_score(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        item = scored(job, 83, cached=True)
        storage.save_score(item, None)
        got = storage.get_score(job.job_id)
        assert got is not None
        assert got.result == item.result
        assert got.job == job
        assert (got.model, got.profile_hash, got.prompt_version) == ("m1", "p1", "v1")
        assert got.cached is True
        assert got.prerank_score == 0.5
        assert got.scored_at == item.scored_at
        assert got.tier is Tier.STRONG

    def test_get_score_missing(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        assert storage.get_score(job.job_id) is None
        assert storage.get_score("0000000000000000") is None

    def test_same_key_replaces(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        storage.save_score(scored(job, 40), None)
        storage.save_score(scored(job, 90), None)
        assert storage._conn.execute("SELECT COUNT(*) FROM scores").fetchone()[0] == 1
        got = storage.get_score(job.job_id)
        assert got is not None
        assert got.result.score == 90

    def test_latest_score_wins_across_models(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        t0 = datetime(2025, 1, 1, tzinfo=UTC)
        storage.save_score(scored(job, 30, model="old", when=t0), None)
        storage.save_score(scored(job, 75, model="new", when=t0 + timedelta(days=1)), None)
        storage.save_score(scored(job, 10, model="older", when=t0 - timedelta(days=1)), None)
        got = storage.get_score(job.job_id)
        assert got is not None
        assert got.model == "new"

    def test_save_score_inserts_missing_job(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        job = make_job()
        storage.save_score(scored(job), None)
        assert storage.get_job(job.job_id) == job

    def test_save_score_with_run(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        run_id = storage.start_run(RunStats(profile="p"))
        storage.save_score(scored(job), run_id)
        assert storage._conn.execute("SELECT run_id FROM scores").fetchone()[0] == run_id

    def test_save_score_unknown_run_is_storage_error(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        with pytest.raises(StorageError):
            storage.save_score(scored(make_job()), 999)


class TestStatus:
    def test_default_is_new(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        assert storage.get_status(job.job_id) is JobStatus.NEW

    def test_set_and_update(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        storage.set_status(job.job_id, JobStatus.APPLIED, "sent CV")
        assert storage.get_status(job.job_id) is JobStatus.APPLIED
        storage.set_status(job.job_id, JobStatus.INTERVIEWING)
        assert storage.get_status(job.job_id) is JobStatus.INTERVIEWING
        note = storage._conn.execute("SELECT note FROM status").fetchone()[0]
        assert note is None

    def test_unknown_job(self, storage: SQLiteStorage) -> None:
        with pytest.raises(JobNotFoundError):
            storage.get_status("0000000000000000")
        with pytest.raises(JobNotFoundError):
            storage.set_status("0000000000000000", JobStatus.IGNORED)


class TestListJobs:
    def _populate(self, storage: SQLiteStorage, make_job: MakeJob) -> dict[str, Job]:
        jobs = {name: make_job(title=name) for name in ("hi", "mid", "lo", "none", "mid2")}
        storage.upsert_jobs(list(jobs.values()))
        storage.save_score(scored(jobs["hi"], 90), None)
        storage.save_score(scored(jobs["mid"], 60), None)
        storage.save_score(scored(jobs["mid2"], 60), None)
        storage.save_score(scored(jobs["lo"], 20), None)
        return jobs

    def test_sorted_by_score_desc_unscored_excluded_by_default(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        jobs = self._populate(storage, make_job)
        records = storage.list_jobs(JobQuery())
        scores = [r.scored.result.score for r in records if r.scored]
        assert scores == [90, 60, 60, 20]
        assert jobs["none"] not in [r.job for r in records]

    def test_unscored_last_when_included(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        jobs = self._populate(storage, make_job)
        records = storage.list_jobs(JobQuery(scored_only=False))
        assert len(records) == 5
        assert records[-1].job == jobs["none"]
        assert records[-1].scored is None
        assert records[-1].status is JobStatus.NEW

    def test_ties_broken_by_first_seen_desc(
        self, storage: SQLiteStorage, make_job: MakeJob
    ) -> None:
        jobs = self._populate(storage, make_job)
        storage._conn.execute(
            "UPDATE jobs SET first_seen_at = '2025-01-01T00:00:00+00:00' WHERE job_id = ?",
            (jobs["mid"].job_id,),
        )
        storage._conn.execute(
            "UPDATE jobs SET first_seen_at = '2025-02-01T00:00:00+00:00' WHERE job_id = ?",
            (jobs["mid2"].job_id,),
        )
        mids = [r.job for r in storage.list_jobs(JobQuery(min_score=60)) if r.job.title != "hi"]
        assert mids == [jobs["mid2"], jobs["mid"]]

    def test_min_score_and_limit(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        self._populate(storage, make_job)
        assert len(storage.list_jobs(JobQuery(min_score=60))) == 3
        assert len(storage.list_jobs(JobQuery(limit=2))) == 2

    def test_status_filter(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        jobs = self._populate(storage, make_job)
        storage.set_status(jobs["hi"].job_id, JobStatus.SHORTLISTED, "nice")
        shortlisted = storage.list_jobs(JobQuery(statuses=[JobStatus.SHORTLISTED]))
        assert [r.job for r in shortlisted] == [jobs["hi"]]
        assert shortlisted[0].status_note == "nice"
        new_only = storage.list_jobs(JobQuery(statuses=[JobStatus.NEW]))
        assert jobs["hi"] not in [r.job for r in new_only]
        assert len(new_only) == 3

    def test_run_filter(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        a, b = make_job(), make_job()
        run1 = storage.start_run(RunStats(profile="p"))
        run2 = storage.start_run(RunStats(profile="p"))
        storage.save_score(scored(a, 70), run1)
        storage.save_score(scored(b, 80), run2)
        assert [r.job for r in storage.list_jobs(JobQuery(run_id=run1))] == [a]
        assert [r.job for r in storage.list_jobs(JobQuery(run_id=run2))] == [b]

    def test_record_contents(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        storage.save_score(scored(job, 66), None)
        (record,) = storage.list_jobs(JobQuery())
        assert record.job == job
        assert record.first_seen_at.tzinfo is not None
        assert record.scored is not None
        assert record.scored.result.score == 66

    def test_uses_latest_score_only(self, storage: SQLiteStorage, make_job: MakeJob) -> None:
        job = make_job()
        storage.upsert_jobs([job])
        t0 = datetime(2025, 1, 1, tzinfo=UTC)
        storage.save_score(scored(job, 20, model="a", when=t0), None)
        storage.save_score(scored(job, 85, model="b", when=t0 + timedelta(hours=1)), None)
        records = storage.list_jobs(JobQuery())
        assert len(records) == 1
        assert records[0].scored is not None
        assert records[0].scored.result.score == 85


class TestRuns:
    def test_start_finish_latest(self, storage: SQLiteStorage) -> None:
        assert storage.latest_run() is None
        stats = RunStats(profile="p", dry_run=True, provider="mock")
        run_id = storage.start_run(stats)
        assert run_id == stats.run_id
        started = storage.latest_run()
        assert started is not None
        assert started.run_id == run_id
        assert started.finished_at is None
        stats.finished_at = datetime.now(UTC)
        stats.fetched = 12
        stats.sources = [SourceRunResult(name="demo", ok=True, job_count=12)]
        storage.finish_run(stats)
        done = storage.latest_run()
        assert done is not None
        assert done.finished_at == stats.finished_at
        assert done.fetched == 12
        assert done.sources[0].name == "demo"
        assert done.dry_run is True

    def test_latest_is_most_recent(self, storage: SQLiteStorage) -> None:
        first = storage.start_run(RunStats(profile="p"))
        second = storage.start_run(RunStats(profile="p"))
        assert second > first
        latest = storage.latest_run()
        assert latest is not None
        assert latest.run_id == second

    def test_finish_without_start(self, storage: SQLiteStorage) -> None:
        with pytest.raises(StorageError, match="never started"):
            storage.finish_run(RunStats(profile="p"))

    def test_finish_unknown_run(self, storage: SQLiteStorage) -> None:
        with pytest.raises(StorageError, match="No run"):
            storage.finish_run(RunStats(profile="p", run_id=42))


class TestErrorWrapping:
    def test_sqlite_errors_become_storage_errors(self, storage: SQLiteStorage) -> None:
        storage._conn.execute("DROP TABLE seen")
        with pytest.raises(StorageError) as excinfo:
            storage.seen_job_ids(["x"])
        assert isinstance(excinfo.value.__cause__, sqlite3.Error)
