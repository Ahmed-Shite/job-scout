"""Demo source: bundled data parses and covers a useful spread."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from job_scout.interfaces import (
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    Source,
    utcnow,
)
from job_scout.sources import demo
from job_scout.sources.demo import SOURCE, DemoSource, parse


@pytest.fixture
def jobs(sample_profile: Profile) -> list[Job]:
    return SOURCE.fetch(sample_profile, 100)


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "demo"
    assert SOURCE.enabled_by_default is False
    assert SOURCE.disabled_reason


def test_bundled_data_is_complete_and_unique(jobs: list[Job]) -> None:
    raw = demo._load_payload()
    assert 20 <= len(raw) <= 35
    assert len(jobs) == len(raw)  # nothing skipped as malformed
    assert len({j.job_id for j in jobs}) == len(jobs)
    assert all(j.url.startswith("https://jobs.example.com/") for j in jobs)
    assert all(j.source == "demo" and j.company and len(j.description) > 400 for j in jobs)


def test_data_covers_a_spread(jobs: list[Job]) -> None:
    assert {j.remote_type for j in jobs} >= {
        RemoteType.REMOTE,
        RemoteType.HYBRID,
        RemoteType.ONSITE,
    }
    assert {"FR", "MA", "DE", "GB", "US"} <= {j.country for j in jobs}
    assert any(j.country is None and j.remote_type is RemoteType.REMOTE for j in jobs)
    assert {"en", "fr"} <= {j.language for j in jobs}
    assert len({j.seniority for j in jobs}) >= 5
    assert any(j.salary_min is not None for j in jobs)
    assert sum(j.language == "fr" for j in jobs) >= 2


def test_posted_at_is_relative_to_now(jobs: list[Job]) -> None:
    now = utcnow()
    assert all(j.posted_at is not None for j in jobs)
    ages = [now - j.posted_at for j in jobs if j.posted_at]
    assert all(timedelta(0) <= age <= timedelta(days=30) for age in ages)


def test_fetch_respects_limit_and_orders_newest_first(sample_profile: Profile) -> None:
    few = DemoSource().fetch(sample_profile, 3)
    assert len(few) == 3
    dates = [j.posted_at for j in few if j.posted_at]
    assert dates == sorted(dates, reverse=True)


def test_parse_skips_malformed_items() -> None:
    good: dict[str, Any] = {
        "title": "Dev",
        "company": "Acme",
        "url": "https://jobs.example.com/acme/1",
        "days_ago": 2,
        "remote_type": "remote",
    }
    payload = [good, {"title": "No URL"}, {**good, "url": "ftp://bad"}, {**good, "days_ago": "x"}]
    result = parse(payload)
    assert [j.title for j in result] == ["Dev"]
    assert result[0].remote_type is RemoteType.REMOTE


def test_health_check_ok_offline() -> None:
    health = SOURCE.health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count and health.sample_count >= 20


def test_health_check_failing_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> list[dict[str, Any]]:
        raise json.JSONDecodeError("bad", "", 0)

    monkeypatch.setattr(demo, "_load_payload", broken)
    assert DemoSource().health_check().status is HealthStatus.FAILING


def test_health_check_degraded_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(demo, "_load_payload", lambda: [])
    assert DemoSource().health_check().status is HealthStatus.DEGRADED


def test_data_has_region_limited_remote_jobs(jobs: list[Job]) -> None:
    from job_scout.normalize import remote_regions

    seen = {
        j.source_job_id: remote_regions(j.location, j.description)
        for j in jobs
        if j.remote_type is RemoteType.REMOTE
    }
    assert seen["demo-027"].countries == {"US"}
    assert seen["demo-028"].regions == {"Americas"}
    assert seen["demo-029"].regions == {"EMEA"} and seen["demo-029"].allows("MA") is True
    assert seen["demo-030"].countries == {"US"}  # only the description says so
    assert seen["demo-026"].worldwide
