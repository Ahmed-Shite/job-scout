"""RemoteOK source: recorded fixture, legal notice skipped, keyword filter (no network)."""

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
    Profile,
    RemoteType,
    SalaryPeriod,
    Source,
    SourceConfig,
    SourceError,
)
from job_scout.sources._http import HttpClient
from job_scout.sources.remoteok import SOURCE, RemoteOKSource, parse

TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> HttpClient:
    return HttpClient(
        "remoteok",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        respect_robots=False,
        min_interval_s=0,
    )


def _profile(terms: list[str], **options: Any) -> Profile:
    source = SourceConfig(search_terms=terms, options=options)
    return Profile(name="test", target_titles=["Engineer"], sources={"remoteok": source})


@pytest.fixture
def payload(load_fixture: Callable[[str, str], str]) -> list[dict[str, Any]]:
    return json.loads(load_fixture("remoteok", "api.json"))


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "remoteok"
    assert SOURCE.enabled_by_default is True


def test_parse_fixture_skips_legal_notice(payload: list[dict[str, Any]]) -> None:
    assert "legal" in payload[0]
    jobs = parse(payload)
    assert len(jobs) == 8
    first = jobs[0]
    assert first.title == "Customer Success Manager, Strategic Accounts"
    assert first.company == "ECP"
    assert first.url == (
        "https://remoteOK.com/remote-jobs/remote-customer-success-manager-"
        "strategic-accounts-ecp-1138724"
    )
    assert first.source_job_id == "1138724"
    assert first.posted_at == datetime(2026, 12, 7, 18, 0, 12, tzinfo=UTC)
    assert first.location == "US Only"
    assert all(j.remote_type is RemoteType.REMOTE for j in jobs)
    assert all(TAG_RE.search(j.description) is None for j in jobs)


def test_parse_salary_only_when_stated(payload: list[dict[str, Any]]) -> None:
    jobs = parse(payload)
    salaried = [j for j in jobs if j.salary_min is not None]
    assert salaried, "fixture should contain at least one job with a salary"
    assert all(j.salary_period is SalaryPeriod.YEAR for j in salaried)
    assert all(j.salary_currency == "USD" for j in salaried)
    assert jobs[0].salary_min is None and jobs[0].salary_currency is None


def test_parse_skips_malformed_items() -> None:
    good = {"id": "9", "position": "Dev", "company": "Acme", "url": "https://r.example/9"}
    payload: list[Any] = [{"legal": "notice"}, good, {"position": "No url"}, "junk", None]
    assert [j.title for j in parse(payload)] == ["Dev"]


def test_parse_empty_and_garbled_payloads() -> None:
    garbled: Any = {"not": "a list"}
    assert parse([]) == []
    assert parse(garbled) == []


def test_fetch_keeps_only_matching_jobs(payload: list[dict[str, Any]]) -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    jobs = source.fetch(_profile(["customer success"]), 50)
    assert jobs
    assert "ECP" in [j.company for j in jobs]
    for job in jobs:  # any significant word of the term, in the title or the tags
        text = f"{job.title} {' '.join(job.tags)}".casefold()
        assert "customer" in text or "success" in text


def test_fetch_whole_word_match_only(payload: list[dict[str, Any]]) -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    assert source.fetch(_profile(["custom"]), 50) == []  # "custom" must not match "Customer"


def test_fetch_honours_limit_and_requests_feed_once(payload: list[dict[str, Any]]) -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=payload)

    source = RemoteOKSource(http=_client(handler))
    jobs = source.fetch(_profile(["engineer", "manager", "specialist"]), 2)
    assert len(jobs) <= 2
    assert [r.url.path for r in requests] == ["/api"]


def test_fetch_empty_payload_returns_nothing() -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(200, json=[])))
    assert source.fetch(_profile(["engineer"]), 10) == []


def test_fetch_garbled_payload_raises_source_error_only() -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(200, text="<<not json")))
    with pytest.raises(SourceError):
        source.fetch(_profile(["engineer"]), 10)


def test_health_check_ok(payload: list[dict[str, Any]]) -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    health = source.health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 8


def test_health_check_degraded_when_feed_empty() -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(200, json=[])))
    assert source.health_check().status is HealthStatus.DEGRADED


def test_health_check_failing_on_server_error() -> None:
    source = RemoteOKSource(http=_client(lambda _: httpx.Response(503)))
    assert source.health_check().status is HealthStatus.FAILING


def test_apply_url_is_kept_when_the_feed_gives_one(payload: list[dict[str, Any]]) -> None:
    jobs = parse(payload)
    assert all(j.apply_url and j.apply_url.lower().startswith("http") for j in jobs)
    assert parse([payload[0], {**payload[1], "apply_url": ""}])[0].apply_url is None
