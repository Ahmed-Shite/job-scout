"""The Muse source: parsing the hand-made fixture, fetch via a mock transport, health.

The fixture is hand-made from the public API shape (the live site refused the
recording request), so these tests check the parser against that shape only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from job_scout.interfaces import (
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    Source,
    SourceConfig,
    SourceError,
)
from job_scout.sources._http import HttpClient
from job_scout.sources.themuse import API_URL, SOURCE, TheMuseSource, parse

Loader = Callable[[str, str], str]
Handler = Callable[[httpx.Request], httpx.Response]
TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
API_PATH = "/api/public/jobs"


def _source(handler: Handler) -> TheMuseSource:
    http = HttpClient(
        "themuse", transport=httpx.MockTransport(handler), sleep=lambda _: None, min_interval_s=0
    )
    return TheMuseSource(http)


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
    result: dict[str, Any] = json.loads(load_fixture("themuse", "jobs.json"))
    return result


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "themuse"
    assert SOURCE.enabled_by_default is False
    assert SOURCE.disabled_reason and "403" in SOURCE.disabled_reason


def test_api_url_is_the_public_endpoint() -> None:
    assert API_URL == "https://www.themuse.com/api/public/jobs"


def test_parse_fixture(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 3
    first = jobs[0]
    assert first.title == "Backend Engineer, Payments"
    assert first.company == "ExamplePay"
    assert first.url == "https://www.themuse.com/jobs/examplepay/backend-engineer-payments"
    assert first.source == "themuse"
    assert first.source_job_id == "910001"
    assert first.posted_at == datetime(2026, 12, 6, 10, 15, tzinfo=UTC)
    assert first.location == "Flexible / Remote"
    assert first.remote_type is RemoteType.REMOTE
    assert first.tags == ["Software Engineer", "Data and Analytics"]


def test_country_and_remote_from_locations(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert jobs[0].country is None  # "Flexible / Remote" has no country
    assert jobs[1].country == "FR"
    assert jobs[1].remote_type is RemoteType.UNKNOWN
    assert jobs[2].country == "DE"
    assert jobs[2].remote_type is RemoteType.REMOTE  # "Remote" among its locations


def test_bad_date_keeps_job_without_posted_at(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 3
    assert jobs[2].posted_at is None


def test_descriptions_are_plain_text(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert all(j.description for j in jobs)
    assert not any(TAG_RE.search(j.description) for j in jobs)


@pytest.mark.parametrize(
    "payload",
    [{}, {"items": []}, {"items": "not a list"}, [], None, {"items": [None, 5, {"name": "x"}]}],
)
def test_parse_empty_or_garbled(payload: Any) -> None:
    assert parse(payload) == []


def test_malformed_items_are_skipped(payload: dict[str, Any]) -> None:
    broken = {"items": [*payload["items"], {"name": "No company"}, {"id": 1}]}
    jobs = parse(broken)
    assert len(jobs) == 3
    assert all(isinstance(j, Job) for j in jobs)


def test_fetch_stops_once_limit_is_met(payload: dict[str, Any], sample_profile: Profile) -> None:
    requests: list[httpx.Request] = []
    jobs = _source(_handler(json.dumps(payload), requests=requests)).fetch(sample_profile, 2)
    api_calls = [r for r in requests if r.url.path == API_PATH]
    assert [r.url.params["page"] for r in api_calls] == ["0"]  # first page already enough
    assert len(jobs) == 2


def test_fetch_requests_at_most_two_pages(payload: dict[str, Any], sample_profile: Profile) -> None:
    requests: list[httpx.Request] = []
    _source(_handler(json.dumps(payload), requests=requests)).fetch(sample_profile, 100)
    api_calls = [r for r in requests if r.url.path == API_PATH]
    assert [r.url.params["page"] for r in api_calls] == ["0", "1"]  # MAX_PAGES = 2


def test_fetch_passes_category_and_location(
    payload: dict[str, Any], sample_profile: Profile
) -> None:
    cfg = SourceConfig(location="Paris", options={"category": "Data Science"})
    configured = sample_profile.model_copy(update={"sources": {"themuse": cfg}})
    requests: list[httpx.Request] = []
    _source(_handler(json.dumps(payload), requests=requests)).fetch(configured, 10)
    first_call = next(r for r in requests if r.url.path == API_PATH)
    assert first_call.url.params["category"] == "Data Science"
    assert first_call.url.params["location"] == "Paris"


def test_fetch_empty_feed(sample_profile: Profile) -> None:
    assert _source(_handler(json.dumps({"items": []}))).fetch(sample_profile, 10) == []


def test_fetch_challenge_page_is_source_error(sample_profile: Profile) -> None:
    with pytest.raises(SourceError):
        _source(_handler("<html>Just a moment...</html>", status=403)).fetch(sample_profile, 10)


def test_health_ok(payload: dict[str, Any]) -> None:
    health = _source(_handler(json.dumps(payload))).health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 3


def test_health_degraded_when_empty() -> None:
    health = _source(_handler(json.dumps({"items": []}))).health_check()
    assert health.status is HealthStatus.DEGRADED


def test_health_failing_on_challenge_page() -> None:
    health = _source(_handler("<html>Just a moment...</html>", status=403)).health_check()
    assert health.status is HealthStatus.FAILING
    assert health.message
