"""JobSpy source: row mapping on a recorded fixture, per-site isolation, missing extra."""

from __future__ import annotations

import json
import logging
import sys
import types
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Profile,
    RemoteType,
    SalaryPeriod,
    Source,
    SourceConfig,
)
from job_scout.sources.jobspy_source import SOURCE, rows_to_jobs

NAN = float("nan")


@pytest.fixture
def rows(load_fixture: Callable[[str, str], str]) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(load_fixture("jobspy", "rows.json"))
    return data


class FakeFrame:
    """Stands in for a DataFrame: only ``to_dict("records")`` and ``attrs`` are used."""

    def __init__(self, records: list[dict[str, Any]]) -> None:
        self._records = records
        self.attrs: dict[str, Any] = {}

    def to_dict(self, orient: str) -> list[dict[str, Any]]:
        assert orient == "records"
        return self._records


def row(site: str, n: int) -> dict[str, Any]:
    return {
        "id": f"{site}-{n}",
        "site": site,
        "job_url": f"https://{site}.example.com/job/{n}",
        "title": f"Python Developer {n}",
        "company": "Acme",
    }


def install_fake(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[..., FakeFrame]
) -> list[dict[str, Any]]:
    """Inject a fake ``jobspy`` module; returns the list of keyword arguments of each call."""
    calls: list[dict[str, Any]] = []

    def scrape_jobs(**kwargs: Any) -> FakeFrame:
        calls.append(kwargs)
        return handler(**kwargs)

    module = types.ModuleType("jobspy")
    module.scrape_jobs = scrape_jobs  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "jobspy", module)
    return calls


def profile_with(**cfg: Any) -> Profile:
    return Profile(
        name="p",
        target_titles=["Python Developer"],
        countries=["FR"],
        sources={"jobspy": SourceConfig(**cfg)},
    )


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "jobspy"
    assert SOURCE.enabled_by_default is False
    assert SOURCE.disabled_reason and "--extra jobspy" in SOURCE.disabled_reason


def test_fixture_rows_map_to_jobs(rows: list[dict[str, Any]]) -> None:
    jobs = rows_to_jobs(rows)
    assert len(jobs) == len(rows) == 6
    first = jobs[0]
    assert first.title == "Intern - Quant Developer (F/H)"
    assert first.company == "ENGIE"
    assert first.url == "https://fr.indeed.com/viewjob?jk=2adf9ec1045029d1"
    assert first.source == "jobspy"
    assert first.source_job_id == "in-2adf9ec1045029d1"
    assert first.tags == ["indeed"]
    assert first.posted_at == datetime(2026, 12, 2, tzinfo=UTC)
    assert first.salary_min is None and first.salary_currency is None
    assert first.remote_type is RemoteType.UNKNOWN


def test_fixture_salary_remote_and_contract(rows: list[dict[str, Any]]) -> None:
    by_company = {j.company: j for j in rows_to_jobs(rows)}
    anyone = by_company["Anyone AI"]
    assert (anyone.salary_min, anyone.salary_max) == (25.0, 50.0)
    assert anyone.salary_currency == "EUR"
    assert anyone.salary_period is SalaryPeriod.HOUR
    assert anyone.remote_type is RemoteType.REMOTE
    assert anyone.contract_type is ContractType.CONTRACT
    assert by_company["Avnet"].contract_type is ContractType.FULL_TIME
    assert by_company["MaiaSpace"].contract_type is ContractType.PART_TIME


def test_nan_none_and_nat_become_missing() -> None:
    nat = type("NaTLike", (), {"__ne__": lambda self, other: True})()
    jobs = rows_to_jobs(
        [
            {
                "title": "Dev",
                "company": NAN,
                "location": None,
                "job_url": "https://x.example.com/1",
                "description": NAN,
                "date_posted": nat,
                "min_amount": NAN,
                "max_amount": NAN,
                "currency": NAN,
                "interval": NAN,
                "is_remote": NAN,
                "job_type": NAN,
                "id": NAN,
            }
        ]
    )
    job = jobs[0]
    assert job.company == "Unknown company"
    assert job.location == "" and job.description == ""
    assert job.posted_at is None and job.source_job_id is None
    assert job.salary_min is None and job.salary_period is None
    assert job.remote_type is RemoteType.UNKNOWN
    assert job.contract_type is ContractType.UNKNOWN


def test_date_vs_datetime_and_direct_url_fallback() -> None:
    base = {"title": "Dev", "company": "A"}
    jobs = rows_to_jobs(
        [
            {**base, "job_url": "https://a.example.com/1", "date_posted": date(2026, 1, 5)},
            {**base, "job_url": "https://a.example.com/2", "date_posted": datetime(2026, 1, 5, 9)},
            {**base, "job_url": NAN, "job_url_direct": "https://a.example.com/3"},
        ]
    )
    assert jobs[0].posted_at == datetime(2026, 1, 5, tzinfo=UTC)
    assert jobs[1].posted_at == datetime(2026, 1, 5, 9, tzinfo=UTC)
    assert jobs[2].url == "https://a.example.com/3"


def test_rows_without_title_or_url_are_skipped() -> None:
    jobs = rows_to_jobs(
        [
            {"title": NAN, "job_url": "https://a.example.com/1"},
            {"title": "Dev", "job_url": None, "job_url_direct": NAN},
            {"title": "Dev", "job_url": "not-a-url"},
            {"title": "Dev", "job_url": "https://a.example.com/ok"},
        ]
    )
    assert [j.url for j in jobs] == ["https://a.example.com/ok"]


def test_weekly_interval_has_no_period_and_negative_salary_dropped() -> None:
    base = {"title": "Dev", "job_url": "https://a.example.com/1", "currency": "EUR"}
    job = rows_to_jobs([{**base, "min_amount": 900.0, "max_amount": -1, "interval": "weekly"}])[0]
    assert job.salary_min == 900.0 and job.salary_max is None
    assert job.salary_period is None


def test_fetch_passes_profile_options_to_scrape_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_fake(monkeypatch, lambda **kw: FakeFrame([row(kw["site_name"][0], 1)]))
    profile = profile_with(location="Paris", options={"sites": ["Indeed", "glassdoor"]})
    jobs = SOURCE.fetch(profile, 20)
    assert [c["site_name"] for c in calls] == [["indeed"], ["glassdoor"]]
    first = calls[0]
    assert first["search_term"] == "Python Developer"
    assert first["location"] == "Paris"
    assert first["country_indeed"] == "france"
    assert first["hours_old"] == 30 * 24
    assert first["results_wanted"] == 10
    assert "Paris" in first["google_search_term"]
    assert {j.tags[0] for j in jobs} == {"indeed", "glassdoor"}


def test_fetch_honours_option_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = install_fake(monkeypatch, lambda **kw: FakeFrame([]))
    options: dict[str, Any] = {"sites": ["linkedin"], "hours_old": 48, "country_indeed": "morocco"}
    SOURCE.fetch(profile_with(options=options), 5)
    assert len(calls) == 1
    assert calls[0]["hours_old"] == 48 and calls[0]["country_indeed"] == "morocco"


def test_one_site_failing_keeps_the_others(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(**kw: Any) -> FakeFrame:
        site = kw["site_name"][0]
        if site == "glassdoor":
            raise RuntimeError("blocked (403)")
        return FakeFrame([row(site, 1), row(site, 2)])

    install_fake(monkeypatch, handler)
    profile = profile_with(options={"sites": ["indeed", "glassdoor", "linkedin"]})
    with caplog.at_level(logging.WARNING, logger="job_scout.sources.jobspy_source"):
        jobs = SOURCE.fetch(profile, 50)
    assert sorted({j.tags[0] for j in jobs}) == ["indeed", "linkedin"]
    assert len(jobs) == 4
    assert any("site=glassdoor" in r.getMessage() for r in caplog.records)


def test_site_errors_reported_by_jobspy_are_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(**kw: Any) -> FakeFrame:
        frame = FakeFrame([])
        frame.attrs = {"errors": {"indeed": "HTTP 403"}}
        return frame

    install_fake(monkeypatch, handler)
    with caplog.at_level(logging.WARNING, logger="job_scout.sources.jobspy_source"):
        assert SOURCE.fetch(profile_with(options={"sites": ["indeed"]}), 5) == []
    assert any("HTTP 403" in r.getMessage() for r in caplog.records)


def test_fetch_honours_limit_and_dedupes(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake(monkeypatch, lambda **kw: FakeFrame([row("indeed", n) for n in range(10)]))
    profile = profile_with(options={"sites": ["indeed", "linkedin"]})
    jobs = SOURCE.fetch(profile, 3)
    assert len(jobs) == 3
    assert len({j.url for j in jobs}) == 3


def test_package_missing_returns_empty_and_disabled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(sys.modules, "jobspy", None)  # makes ``import jobspy`` raise ImportError
    with caplog.at_level(logging.WARNING, logger="job_scout.sources.jobspy_source"):
        assert SOURCE.fetch(profile_with(), 10) == []
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "uv sync --extra jobspy" in warnings[0].getMessage()
    health = SOURCE.health_check()
    assert health.status is HealthStatus.DISABLED
    assert health.message.startswith("needs extra:")
    assert "uv sync --extra jobspy" in health.message


def test_health_check_ok_degraded_and_failing(monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake(monkeypatch, lambda **kw: FakeFrame([row("indeed", 1)]))
    ok = SOURCE.health_check()
    assert ok.status is HealthStatus.OK and ok.sample_count == 1
    install_fake(monkeypatch, lambda **kw: FakeFrame([]))
    assert SOURCE.health_check().status is HealthStatus.DEGRADED

    def boom(**kw: Any) -> FakeFrame:
        raise RuntimeError("blocked")

    install_fake(monkeypatch, boom)
    assert SOURCE.health_check().status is HealthStatus.FAILING


def test_direct_job_url_becomes_apply_url(rows: list[dict[str, Any]]) -> None:
    jobs = rows_to_jobs(rows)
    direct = {str(r["job_url_direct"]) for r in rows if isinstance(r.get("job_url_direct"), str)}
    assert direct
    assert {j.apply_url for j in jobs if j.apply_url} == direct
