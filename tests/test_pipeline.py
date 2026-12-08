"""End-to-end tests of the pipeline with the demo source and the mock provider."""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from job_scout import pipeline
from job_scout.interfaces import (
    ConfigError,
    HealthStatus,
    Job,
    JobQuery,
    JobScoutError,
    LLMResponse,
    LoadedProfile,
    Profile,
    ProviderName,
    Settings,
    Source,
    SourceHealth,
    Tier,
    utcnow,
)
from job_scout.llm.cache import ScoreCache
from job_scout.llm.mock_provider import MockProvider
from job_scout.pipeline import run_pipeline, run_pipeline_detailed
from job_scout.report import needs_relocation
from job_scout.sources.registry import discover_sources
from job_scout.storage import SQLiteStorage


@pytest.fixture
def loaded(example_loaded_profile: LoadedProfile) -> LoadedProfile:
    """The example profile in a temp folder, without data left over from manual runs."""
    for name in ("data", "reports"):
        shutil.rmtree(example_loaded_profile.paths.root / name, ignore_errors=True)
    return example_loaded_profile


@pytest.fixture
def demo() -> list[Source]:
    discover_sources.cache_clear()
    return [discover_sources()["demo"]]


class ExplodingSource:
    """A source that always fails."""

    name = "exploding"
    description = "always fails"
    enabled_by_default = True
    disabled_reason: str | None = None

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        raise RuntimeError("site is down")

    def health_check(self) -> SourceHealth:
        return SourceHealth(name=self.name, status=HealthStatus.FAILING)


class GarbageProvider:
    """A provider whose answers are never valid JSON."""

    name = "garbage"
    model = "garbage/model"
    calls = 0

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        self.calls += 1
        return LLMResponse(text="not json at all", model=self.model)


def _stored(loaded: LoadedProfile) -> int:
    with SQLiteStorage(loaded.paths.db) as storage:
        return len(storage.list_jobs(JobQuery(limit=1000)))


def test_first_run_scores_stores_and_writes_a_ranked_digest(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    provider = MockProvider()
    result = run_pipeline_detailed(loaded, Settings(), sources=demo, provider=provider)
    stats = result.stats
    assert stats.fetched > 0
    assert stats.new_jobs == stats.fetched
    assert stats.filtered_out > 0
    assert stats.preranked + stats.filtered_out <= stats.new_jobs
    assert stats.scored == stats.preranked > 0
    assert stats.llm_calls == provider.calls == stats.scored
    assert stats.cache_hits == 0
    assert stats.provider == "mock"
    assert stats.run_id is not None
    assert stats.finished_at is not None
    assert stats.sources[0].name == "demo"
    assert "AI usage" in result.usage_line

    # Highest score first; jobs that need relocation or local work rights come after the rest.
    remote_from = loaded.profile.remote_from
    relocation = [needs_relocation(e.job, remote_from) for e in result.entries]
    assert relocation == sorted(relocation)
    for group in (False, True):
        scores = [
            e.result.score for e, r in zip(result.entries, relocation, strict=True) if r is group
        ]
        assert scores == sorted(scores, reverse=True)
    assert all(e.tier is not Tier.LOW for e in result.entries)
    assert len(result.entries) <= loaded.profile.results_per_digest

    assert stats.digest_html is not None
    assert stats.digest_md is not None
    html_path, md_path = Path(stats.digest_html), Path(stats.digest_md)
    assert html_path.is_file()
    assert md_path.is_file()
    reports = loaded.paths.reports_dir
    assert (reports / "latest.html").is_file()
    assert (reports / "latest.md").is_file()
    markdown = md_path.read_text(encoding="utf-8")
    first, last = result.entries[0], result.entries[-1]
    assert markdown.index(first.job.title) <= markdown.index(last.job.title)
    assert loaded.cv_text.strip().splitlines()[0] not in html_path.read_text(encoding="utf-8")

    with SQLiteStorage(loaded.paths.db) as storage:
        run = storage.latest_run()
        assert run is not None
        assert run.scored == stats.scored
        assert run.dry_run is False
        assert len(storage.list_jobs(JobQuery(limit=1000))) == stats.scored


def test_run_pipeline_returns_stats(loaded: LoadedProfile, demo: list[Source]) -> None:
    stats = run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    assert stats.scored > 0


def test_rerun_processes_only_new_jobs_and_makes_no_llm_calls(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    provider = MockProvider()
    first = run_pipeline(loaded, Settings(), sources=demo, provider=provider)
    calls_after_first = provider.calls
    assert calls_after_first == first.scored > 0
    second = run_pipeline(loaded, Settings(), sources=demo, provider=provider)
    assert second.fetched == first.fetched
    assert second.new_jobs == 0
    assert second.scored == 0
    assert second.llm_calls == 0
    assert provider.calls == calls_after_first
    assert second.digest_html is not None
    assert Path(second.digest_html).is_file()


def test_deleting_the_database_keeps_the_cache_so_no_llm_calls(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    provider = MockProvider()
    first = run_pipeline(loaded, Settings(), sources=demo, provider=provider)
    calls = provider.calls
    for leftover in loaded.paths.data_dir.glob("jobs.db*"):
        leftover.unlink()
    again = run_pipeline(loaded, Settings(), sources=demo, provider=provider)
    assert again.new_jobs == first.new_jobs
    assert again.scored == first.scored
    assert again.cache_hits == first.scored
    assert again.llm_calls == 0
    assert provider.calls == calls


def test_a_failing_source_does_not_crash_the_run(loaded: LoadedProfile, demo: list[Source]) -> None:
    stats = run_pipeline(
        loaded, Settings(), sources=[*demo, ExplodingSource()], provider=MockProvider()
    )
    by_name = {s.name: s for s in stats.sources}
    assert by_name["exploding"].ok is False
    assert "site is down" in (by_name["exploding"].error or "")
    assert by_name["demo"].ok is True
    assert stats.scored > 0


def test_all_sources_failing_still_writes_an_empty_digest(loaded: LoadedProfile) -> None:
    stats = run_pipeline(loaded, Settings(), sources=[ExplodingSource()], provider=MockProvider())
    assert stats.fetched == 0
    assert stats.scored == 0
    assert stats.digest_html is not None
    assert "No new matching jobs" in Path(stats.digest_html).read_text(encoding="utf-8")


def test_rerun_with_no_new_jobs_keeps_the_latest_digest(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    first = run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    reports = loaded.paths.reports_dir
    latest = (reports / "latest.html").read_text(encoding="utf-8")
    files = sorted(p.name for p in reports.iterdir())
    assert first.digest_unchanged is False
    second = run_pipeline(
        loaded, Settings(), sources=demo, provider=MockProvider(), now=utcnow() + timedelta(hours=1)
    )
    assert second.new_jobs == 0
    assert second.llm_calls == 0
    assert second.digest_unchanged is True
    assert second.digest_html == str(reports / "latest.html")
    assert (reports / "latest.html").read_text(encoding="utf-8") == latest
    assert sorted(p.name for p in reports.iterdir()) == files  # no empty timestamped digest


def test_first_run_with_nothing_found_still_writes_the_empty_digest(
    loaded: LoadedProfile,
) -> None:
    stats = run_pipeline(loaded, Settings(), sources=[ExplodingSource()], provider=MockProvider())
    assert stats.digest_unchanged is False
    assert (loaded.paths.reports_dir / "latest.html").is_file()


def test_dry_run_writes_no_database_cache_or_real_digest(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    provider = MockProvider()
    stats = run_pipeline(loaded, Settings(), dry_run=True, sources=demo, provider=provider)
    assert stats.dry_run is True
    assert stats.scored > 0
    assert stats.run_id is None
    assert not loaded.paths.db.exists()
    assert not loaded.paths.llm_cache_db.exists()
    assert stats.digest_html is not None
    assert Path(stats.digest_html).parent == loaded.paths.reports_dir / "dry-run"
    assert not (loaded.paths.reports_dir / "latest.html").exists()


def test_dry_run_uses_the_mock_provider_even_for_a_real_provider_setting(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    settings = Settings(provider=ProviderName.ANTHROPIC, model="anthropic/x")
    stats = run_pipeline(loaded, settings, dry_run=True, sources=demo)
    assert stats.provider == "mock"
    assert stats.scored > 0


def test_dry_run_leaves_an_existing_database_untouched(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    before = _stored(loaded)
    with SQLiteStorage(loaded.paths.db) as storage:
        run_before = storage.latest_run()
    stats = run_pipeline(loaded, Settings(), dry_run=True, sources=demo)
    assert stats.new_jobs == 0
    assert _stored(loaded) == before
    with SQLiteStorage(loaded.paths.db) as storage:
        assert storage.latest_run() == run_before


def test_dry_run_does_not_mark_jobs_seen(loaded: LoadedProfile, demo: list[Source]) -> None:
    run_pipeline(loaded, Settings(), dry_run=True, sources=demo)
    real = run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    assert real.new_jobs == real.fetched


def test_dry_run_sends_no_notifications(
    loaded: LoadedProfile, demo: list[Source], monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[int] = []
    monkeypatch.setattr(pipeline, "send_notifications", lambda *a, **k: sent.append(1) or [])
    run_pipeline(loaded, Settings(), dry_run=True, sources=demo)
    run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider(), send=False)
    assert sent == []
    loaded.paths.db.unlink()  # forget the seen jobs so the next run has something to send
    run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider(), now=None)
    assert sent == [1]
    run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    assert sent == [1]  # nothing new: no second notification


def test_notifications_get_the_digest_entries(
    loaded: LoadedProfile, demo: list[Source], monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    def fake(
        profile: Profile,
        settings: Settings,
        entries: Sequence[Any],
        html: str,
        md: str,
        email_html: str | None = None,
    ) -> list[str]:
        captured.update(entries=list(entries), html=html, md=md, email_html=email_html)
        return ["email"]

    monkeypatch.setattr(pipeline, "send_notifications", fake)
    result = run_pipeline_detailed(loaded, Settings(), sources=demo, provider=MockProvider())
    assert captured["entries"] == result.entries
    assert "<html" in captured["html"].lower()
    assert captured["email_html"] is None  # email is off in this profile: no variant rendered


def test_scoring_failures_are_not_marked_seen_and_are_retried(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    bad = GarbageProvider()
    first = run_pipeline(loaded, Settings(), sources=demo, provider=bad)
    assert first.scored == 0
    assert first.scoring_failures == first.preranked > 0  # failed ones plus those left for later
    assert bad.calls == 6  # three jobs, one retry each, then scoring stops
    second = run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    assert second.scored == first.preranked
    assert second.new_jobs == first.preranked


def test_budget_stops_scoring(loaded: LoadedProfile, demo: list[Source]) -> None:
    class Pricey(MockProvider):
        def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
            response = super().complete(system, user, json_mode=json_mode)
            return response.model_copy(update={"cost_usd": 1.0})

    stats = run_pipeline(
        loaded,
        Settings(max_cost_usd_per_run=2.5),
        sources=demo,
        provider=Pricey(),
    )
    assert stats.scored == 3
    assert stats.cost_usd == pytest.approx(3.0)


def test_source_limit_is_honoured(loaded: LoadedProfile, demo: list[Source]) -> None:
    stats = run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider(), limit=4)
    assert stats.fetched == 4


def test_source_names_select_registered_sources(loaded: LoadedProfile) -> None:
    discover_sources.cache_clear()
    stats = run_pipeline(
        loaded, Settings(), source_names=["demo"], provider=MockProvider(), dry_run=True
    )
    assert [s.name for s in stats.sources] == ["demo"]


def test_unknown_source_name_stops_before_the_run_starts(loaded: LoadedProfile) -> None:
    discover_sources.cache_clear()
    with pytest.raises(ConfigError, match="Unknown source"):
        run_pipeline(loaded, Settings(), source_names=["nope"], provider=MockProvider())
    assert not loaded.paths.db.exists()


def test_no_enabled_source_is_a_config_error(loaded: LoadedProfile) -> None:
    discover_sources.cache_clear()
    disabled = loaded.model_copy(deep=True)
    disabled.profile.sources["demo"].enabled = False
    with pytest.raises(ConfigError, match="No job sources"):
        run_pipeline(disabled, Settings(), provider=MockProvider())


def test_injected_storage_and_cache_stay_open(loaded: LoadedProfile, demo: list[Source]) -> None:
    storage = SQLiteStorage(":memory:")
    cache = ScoreCache(":memory:")
    provider = MockProvider()
    run_pipeline(loaded, Settings(), sources=demo, provider=provider, storage=storage, cache=cache)
    assert len(storage.list_jobs(JobQuery(limit=1000))) > 0
    calls = provider.calls
    second = run_pipeline(
        loaded, Settings(), sources=demo, provider=provider, storage=storage, cache=cache
    )
    assert second.new_jobs == 0
    assert provider.calls == calls
    assert not loaded.paths.db.exists()
    storage.close()
    cache.close()


def test_digest_write_failure_becomes_a_user_error(
    loaded: LoadedProfile, demo: list[Source], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(pipeline, "write_digest", boom)
    with pytest.raises(JobScoutError, match="Could not write digest") as info:
        run_pipeline(loaded, Settings(), sources=demo, provider=MockProvider())
    assert info.value.hint is not None


def test_secrets_are_registered_for_log_redaction(
    loaded: LoadedProfile, demo: list[Source]
) -> None:
    from pydantic import SecretStr

    from job_scout.logging_setup import redact

    settings = Settings(api_key=SecretStr("pipeline-secret-key"))
    run_pipeline(loaded, settings, sources=demo, provider=MockProvider(), dry_run=True)
    assert redact("x pipeline-secret-key y") == "x *** y"
