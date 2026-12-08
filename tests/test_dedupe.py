"""Tests for ``job_scout.dedupe``."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta

from job_scout.dedupe import (
    FUZZY_LOOKBACK_DAYS,
    FUZZY_TITLE_THRESHOLD,
    dedupe,
    dedupe_batch,
    drop_seen,
)
from job_scout.interfaces import Job, SeenOutcome, utcnow
from job_scout.storage import SQLiteStorage

MakeJob = Callable[..., Job]


class TestDedupeBatch:
    def test_empty(self) -> None:
        assert dedupe_batch([]) == []

    def test_same_url_keeps_longest_description_in_first_position(self, make_job: MakeJob) -> None:
        short = make_job(url="https://example.com/a", description="short")
        other = make_job(title="Other role", url="https://example.com/b")
        long = make_job(url="https://example.com/a?utm_source=x", description="a much longer text")
        result = dedupe_batch([short, other, long])
        assert result == [long, other]

    def test_same_fuzzy_key_across_sources(self, make_job: MakeJob) -> None:
        a = make_job(source="a", url="https://a.example/1", description="x")
        b = make_job(source="b", url="https://b.example/2", description="xxxx")
        assert dedupe_batch([a, b]) == [b]

    def test_equal_length_keeps_first(self, make_job: MakeJob) -> None:
        a = make_job(source="a", url="https://a.example/1", description="same")
        b = make_job(source="b", url="https://b.example/2", description="same")
        assert dedupe_batch([a, b]) == [a]

    def test_similar_titles_same_company_and_city_are_dropped(self, make_job: MakeJob) -> None:
        a = make_job(title="Senior Data Engineer", url="https://example.com/1")
        b = make_job(title="Senior Data Engineers", url="https://example.com/2")
        assert dedupe_batch([a, b]) == [a]

    def test_dissimilar_titles_are_kept(self, make_job: MakeJob) -> None:
        a = make_job(title="Data Engineer", url="https://example.com/1")
        b = make_job(title="Marketing Manager", url="https://example.com/2")
        assert dedupe_batch([a, b]) == [a, b]

    def test_similar_titles_different_company_are_kept(self, make_job: MakeJob) -> None:
        a = make_job(title="Senior Data Engineer", company="Acme", url="https://example.com/1")
        b = make_job(title="Senior Data Engineers", company="Globex", url="https://example.com/2")
        assert dedupe_batch([a, b]) == [a, b]

    def test_similar_titles_different_city_are_kept(self, make_job: MakeJob) -> None:
        a = make_job(title="Senior Data Engineer", location="Paris", url="https://example.com/1")
        b = make_job(title="Senior Data Engineers", location="Lyon", url="https://example.com/2")
        assert dedupe_batch([a, b]) == [a, b]

    def test_order_of_first_appearance_preserved(self, make_job: MakeJob) -> None:
        jobs = [
            make_job(title=t, url=f"https://example.com/{i}")
            for i, t in enumerate(["Zed Role", "Alpha Role", "Mid Role"])
        ]
        assert dedupe_batch(jobs) == jobs

    def test_threshold_constant(self) -> None:
        assert FUZZY_TITLE_THRESHOLD == 0.92


class _FakeStorage:
    """Just enough of ``Storage`` for ``drop_seen``."""

    def __init__(self, ids: set[str], keys: set[str]) -> None:
        self.ids = ids
        self.keys = keys

    def seen_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        return self.ids & set(job_ids)

    def seen_fuzzy_keys(self, keys: Iterable[str], since: datetime | None = None) -> set[str]:
        return self.keys & set(keys)


class TestDropSeen:
    def test_drops_by_id_and_by_fuzzy_key(self, make_job: MakeJob) -> None:
        by_id = make_job(title="One", url="https://example.com/1")
        by_key = make_job(title="Two", url="https://example.com/2")
        fresh = make_job(title="Three", url="https://example.com/3")
        storage = _FakeStorage({by_id.job_id}, {by_key.fuzzy_key()})
        assert drop_seen([by_id, by_key, fresh], storage) == [fresh]  # type: ignore[arg-type]

    def test_empty_input_does_not_touch_storage(self) -> None:
        assert drop_seen([], None) == []  # type: ignore[arg-type]

    def test_with_real_storage(self, make_job: MakeJob) -> None:
        seen = make_job(title="Seen", url="https://example.com/seen")
        unseen = make_job(title="Unseen", url="https://example.com/unseen")
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([seen, unseen])
            storage.mark_seen(seen.job_id, SeenOutcome.SCORED)
            assert drop_seen([seen, unseen], storage) == [unseen]

    def test_unseen_job_with_same_key_as_seen_is_dropped(self, make_job: MakeJob) -> None:
        seen = make_job(source="a", url="https://a.example/1")
        twin = make_job(source="b", url="https://b.example/2")
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([seen])
            storage.mark_seen(seen.job_id, SeenOutcome.FILTERED, "reason")
            assert drop_seen([twin], storage) == []

    def test_known_but_unseen_job_is_kept(self, make_job: MakeJob) -> None:
        job = make_job()
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([job])
            assert drop_seen([job], storage) == [job]


class TestDedupe:
    def test_without_storage_only_batch_dedupe(self, make_job: MakeJob) -> None:
        a = make_job(url="https://example.com/a")
        assert dedupe([a, a], None) == [a]

    def test_with_storage_batch_then_drop_seen(self, make_job: MakeJob) -> None:
        seen = make_job(title="Seen role", url="https://example.com/seen")
        fresh = make_job(title="Fresh role", url="https://example.com/fresh")
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([seen])
            storage.mark_seen(seen.job_id, SeenOutcome.PRERANK_CUT)
            assert dedupe([seen, fresh, fresh], storage) == [fresh]


class TestPlaceholderCompanies:
    def test_unknown_company_jobs_are_not_merged_in_batch(self, make_job: MakeJob) -> None:
        a = make_job(company="Unknown company", url="https://a.example/1", description="aa")
        b = make_job(company="Unknown company", url="https://b.example/2", description="bbbb")
        assert dedupe_batch([a, b]) == [a, b]

    def test_similar_titles_with_unknown_company_are_kept(self, make_job: MakeJob) -> None:
        first = make_job(company="Unknown company", title="Backend Engineer", url="https://x/1")
        second = make_job(company="Unknown company", title="Backend Engineers", url="https://x/2")
        assert len(dedupe_batch([first, second])) == 2

    def test_unknown_company_is_not_dropped_by_a_seen_twin(self, make_job: MakeJob) -> None:
        seen = make_job(company="Unknown company", url="https://a.example/1")
        other = make_job(company="Unknown company", url="https://b.example/2")
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([seen])
            storage.mark_seen(seen.job_id, SeenOutcome.SCORED)
            assert drop_seen([other], storage) == [other]

    def test_real_company_twin_is_still_dropped(self, make_job: MakeJob) -> None:
        seen = make_job(source="a", url="https://a.example/1")
        twin = make_job(source="b", url="https://b.example/2")
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([seen])
            storage.mark_seen(seen.job_id, SeenOutcome.SCORED)
            assert drop_seen([twin], storage) == []


class TestFuzzyLookback:
    def test_old_twin_is_not_matched_but_same_url_still_is(self, make_job: MakeJob) -> None:
        old = make_job(source="a", url="https://a.example/1")
        twin = make_job(source="b", url="https://b.example/2")
        later = utcnow() + timedelta(days=FUZZY_LOOKBACK_DAYS + 1)
        with SQLiteStorage(":memory:") as storage:
            storage.upsert_jobs([old])
            storage.mark_seen(old.job_id, SeenOutcome.SCORED)
            assert drop_seen([twin], storage, now=later) == [twin]
            assert drop_seen([old], storage, now=later) == []  # URL id: no time limit
            soon = utcnow() + timedelta(days=FUZZY_LOOKBACK_DAYS - 1)
            assert drop_seen([twin], storage, now=soon) == []
