"""Jobicy source: parsing the recorded fixture, fetch via a mock transport, health."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SalaryPeriod,
    Source,
    SourceConfig,
    SourceError,
)
from job_scout.sources._http import HttpClient
from job_scout.sources.jobicy import MAX_SEARCH_TERMS, SOURCE, JobicySource, parse

Loader = Callable[[str, str], str]
Handler = Callable[[httpx.Request], httpx.Response]
TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def _source(handler: Handler) -> JobicySource:
    http = HttpClient(
        "jobicy", transport=httpx.MockTransport(handler), sleep=lambda _: None, min_interval_s=0
    )
    return JobicySource(http)


def _handler(body: str, status: int = 200, requests: list[httpx.Request] | None = None) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if requests is not None:
            requests.append(request)
        return httpx.Response(status, text=body)

    return handle


@pytest.fixture
def payload(load_fixture: Loader) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(load_fixture("jobicy", "jobs.json"))
    return result


@pytest.fixture
def profile(sample_profile: Profile) -> Profile:
    return sample_profile


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "jobicy"
    assert SOURCE.enabled_by_default is True
    assert SOURCE.disabled_reason is None


def test_parse_fixture(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 8
    first = jobs[0]
    assert first.title == "Regional Sales Manager"
    assert first.company == "Numa"
    assert first.url == "https://jobicy.com/jobs/168100-regional-sales-manager-5"
    assert first.source == "jobicy"
    assert first.source_job_id == "168100"
    assert first.posted_at == datetime(2026, 12, 8, 14, 24, 46, tzinfo=UTC)
    assert first.remote_type is RemoteType.REMOTE
    assert first.country == "US"
    assert first.contract_type is ContractType.FULL_TIME


def test_salary_is_mapped_when_stated(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    first = jobs[0]
    assert first.salary_min == 105000
    assert first.salary_max == 105000
    assert first.salary_currency == "USD"
    assert first.salary_period is SalaryPeriod.YEAR
    unpaid = jobs[1]  # ChargePoint, no salary in the feed
    assert unpaid.salary_min is None
    assert unpaid.salary_period is None


def test_hourly_salary_period(payload: dict[str, Any]) -> None:
    hourly = [j for j in parse(payload) if j.salary_period is SalaryPeriod.HOUR]
    assert hourly and hourly[0].salary_min == 37


def test_descriptions_are_plain_text(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert all(j.description for j in jobs)
    assert not any(TAG_RE.search(j.description) for j in jobs)


@pytest.mark.parametrize(
    "payload",
    [{}, {"jobs": []}, {"jobs": "not a list"}, [], None, {"jobs": [None, 5, "x", {"id": 1}]}],
)
def test_parse_empty_or_garbled(payload: Any) -> None:
    assert parse(payload) == []


def test_malformed_items_are_skipped(payload: dict[str, Any]) -> None:
    broken = {
        "jobs": [*payload["jobs"], {"jobTitle": "No URL"}, {"jobTitle": "x", "url": "ftp://"}]
    }
    jobs = parse(broken)
    assert len(jobs) == 8
    assert all(isinstance(j, Job) for j in jobs)


def _calls(requests: list[httpx.Request]) -> list[httpx.Request]:
    return [r for r in requests if r.url.path == "/api/v2/remote-jobs"]


def test_fetch_searches_each_term_and_keeps_only_matches(
    payload: dict[str, Any], profile: Profile
) -> None:
    requests: list[httpx.Request] = []
    wanted = profile.model_copy(update={"target_titles": ["Sales Manager", "Account Executive"]})
    jobs = _source(_handler(json.dumps(payload), requests=requests)).fetch(wanted, 50)
    assert [r.url.params["tag"] for r in _calls(requests)] == ["Sales Manager", "Account Executive"]
    assert all(r.url.params["count"] == "50" for r in _calls(requests))
    titles = [j.title for j in jobs]
    assert "Regional Sales Manager" in titles
    assert 0 < len(jobs) < 8  # unrelated postings in the loose API answer are dropped
    assert len(set(titles)) == len(titles)


def test_fetch_search_terms_are_capped(payload: dict[str, Any], profile: Profile) -> None:
    requests: list[httpx.Request] = []
    many = profile.model_copy(update={"target_titles": [f"Sales {n}" for n in range(9)]})
    _source(_handler(json.dumps(payload), requests=requests)).fetch(many, 50)
    assert len(_calls(requests)) == MAX_SEARCH_TERMS


def test_fetch_falls_back_to_newest_when_nothing_matches(
    payload: dict[str, Any], profile: Profile
) -> None:
    requests: list[httpx.Request] = []
    odd = profile.model_copy(update={"target_titles": ["Zeppelin Pilot"]})
    jobs = _source(_handler(json.dumps(payload), requests=requests)).fetch(odd, 5)
    assert ["tag" in r.url.params for r in _calls(requests)] == [True, False]
    assert _calls(requests)[-1].url.params["count"] == "5"
    assert len(jobs) == 5
    assert jobs[0].title == "Regional Sales Manager"


def test_fetch_tag_option_makes_one_request(payload: dict[str, Any], profile: Profile) -> None:
    cfg = SourceConfig(options={"tag": "designer"})
    configured = profile.model_copy(update={"sources": {"jobicy": cfg}})
    requests: list[httpx.Request] = []
    jobs = _source(_handler(json.dumps(payload), requests=requests)).fetch(configured, 5)
    assert [r.url.params["tag"] for r in _calls(requests)] == ["designer"]
    assert len(jobs) == 5


def test_fetch_passes_geo_option(payload: dict[str, Any], profile: Profile) -> None:
    cfg = SourceConfig(options={"geo": "usa"})
    configured = profile.model_copy(update={"sources": {"jobicy": cfg}})
    requests: list[httpx.Request] = []
    _source(_handler(json.dumps(payload), requests=requests)).fetch(configured, 3)
    api_calls = [r for r in requests if r.url.path == "/api/v2/remote-jobs"]
    assert api_calls[0].url.params["geo"] == "usa"


def test_fetch_empty_feed(profile: Profile) -> None:
    assert _source(_handler(json.dumps({"jobs": []}))).fetch(profile, 10) == []


def test_fetch_invalid_json_is_source_error(profile: Profile) -> None:
    with pytest.raises(SourceError):
        _source(_handler("<html>not json</html>")).fetch(profile, 10)


def test_health_ok(payload: dict[str, Any]) -> None:
    health = _source(_handler(json.dumps(payload))).health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 8


def test_health_degraded_when_empty() -> None:
    health = _source(_handler(json.dumps({"jobs": []}))).health_check()
    assert health.status is HealthStatus.DEGRADED


def test_health_failing_on_server_error() -> None:
    health = _source(_handler("boom", status=500)).health_check()
    assert health.status is HealthStatus.FAILING
    assert health.message
