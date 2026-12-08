"""Remotive source: recorded fixture, fetch via MockTransport, failure modes (no network)."""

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
    Profile,
    RemoteType,
    Source,
    SourceConfig,
    SourceError,
)
from job_scout.sources._http import HttpClient
from job_scout.sources.remotive import SOURCE, RemotiveSource, parse

Handler = Callable[[httpx.Request], httpx.Response]
TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def _client(handler: Handler) -> HttpClient:
    return HttpClient(
        "remotive",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        respect_robots=False,
        min_interval_s=0,
    )


def _profile(terms: list[str], **options: Any) -> Profile:
    source = SourceConfig(search_terms=terms, options=options)
    return Profile(name="test", target_titles=["Engineer"], sources={"remotive": source})


@pytest.fixture
def payload(load_fixture: Callable[[str, str], str]) -> dict[str, Any]:
    return json.loads(load_fixture("remotive", "search.json"))


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "remotive"
    assert SOURCE.enabled_by_default is True


def test_parse_fixture(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 8
    first = jobs[0]
    assert first.title == "Tier III Service Desk Engineer"
    assert first.company == "Unio Digital"
    assert first.url == (
        "https://remotive.com/remote-jobs/information-technology/"
        "tier-iii-service-desk-engineer-2091045"
    )
    assert first.source == "remotive"
    assert first.source_job_id == "2091045"
    assert first.posted_at == datetime(2026, 12, 7, 1, 10, 52, tzinfo=UTC)
    assert first.contract_type is ContractType.FULL_TIME
    assert all(j.remote_type is RemoteType.REMOTE for j in jobs)
    assert all(TAG_RE.search(j.description) is None for j in jobs)
    assert all(j.description for j in jobs)


def test_parse_reads_salary(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    salaried = next(j for j in jobs if j.salary_min is not None)
    assert (salaried.salary_min, salaried.salary_max) == (25000.0, 35000.0)
    assert salaried.salary_currency == "USD"


def test_parse_skips_malformed_items() -> None:
    good = {"id": 1, "title": "Dev", "company_name": "Acme", "url": "https://r.example/1"}
    payload = {"jobs": [good, {"title": "No url"}, 5, None, {**good, "url": "ftp://bad"}]}
    jobs = parse(payload)
    assert [j.title for j in jobs] == ["Dev"]


def test_parse_empty_and_garbled_payloads() -> None:
    assert parse({"jobs": []}) == []
    assert parse({}) == []
    assert parse({"jobs": "not a list"}) == []


def test_fetch_makes_one_request_and_filters_locally(payload: dict[str, Any]) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    terms = ["Backend Engineer", "Frontend Developer", "Copywriter"]
    jobs = RemotiveSource(http=_client(handler)).fetch(_profile(terms), 50)
    assert len(requests) == 1  # Remotive allows about four requests a day
    assert requests[0].url.path == "/api/remote-jobs"
    assert "search" not in requests[0].url.params
    assert "category" not in requests[0].url.params
    titles = {j.title for j in jobs}
    assert titles == {"Full-Stack Developer", "Freelance Copywriter"}


def test_fetch_one_request_even_with_many_terms(payload: dict[str, Any]) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    RemotiveSource(http=_client(handler)).fetch(_profile(["python", "go", "rust", "java"]), 50)
    assert len(requests) == 1


def test_fetch_no_matching_term_returns_nothing(payload: dict[str, Any]) -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    assert source.fetch(_profile(["Quantum Physicist"]), 50) == []


def test_fetch_passes_category_option(payload: dict[str, Any]) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    RemotiveSource(http=_client(handler)).fetch(_profile(["wordpress"], category="software-dev"), 5)
    assert requests[0].url.params["category"] == "software-dev"


def test_fetch_honours_limit(payload: dict[str, Any]) -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    assert len(source.fetch(_profile(["developer", "copywriter", "writer"]), 2)) == 2


def test_fetch_empty_payload_returns_nothing() -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(200, json={"jobs": []})))
    assert source.fetch(_profile(["python"]), 10) == []


def test_fetch_garbled_payload_raises_source_error_only() -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(200, text="<html>oops")))
    with pytest.raises(SourceError):
        source.fetch(_profile(["python"]), 10)


def test_health_check_ok(payload: dict[str, Any]) -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    health = source.health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count and health.sample_count > 0


def test_health_check_failing_on_server_error() -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(500)))
    health = source.health_check()
    assert health.status is HealthStatus.FAILING
    assert health.message


def test_health_check_failing_on_forbidden() -> None:
    source = RemotiveSource(http=_client(lambda _: httpx.Response(403)))
    assert source.health_check().status is HealthStatus.FAILING
