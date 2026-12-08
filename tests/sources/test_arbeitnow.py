"""Arbeitnow source: recorded fixture, paging, keyword filter, failure modes (no network)."""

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
from job_scout.sources.arbeitnow import SOURCE, ArbeitnowSource, parse

TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> HttpClient:
    return HttpClient(
        "arbeitnow",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        respect_robots=False,
        min_interval_s=0,
    )


def _profile(terms: list[str], **options: Any) -> Profile:
    source = SourceConfig(search_terms=terms, options=options)
    return Profile(name="test", target_titles=["Engineer"], sources={"arbeitnow": source})


@pytest.fixture
def payload(load_fixture: Callable[[str, str], str]) -> dict[str, Any]:
    return json.loads(load_fixture("arbeitnow", "jobs.json"))


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "arbeitnow"
    assert SOURCE.enabled_by_default is True


def test_parse_fixture(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 8
    first = jobs[0]
    assert first.title == "Werkstudent ISMS & Compliance (m/w/d)"
    assert first.company == "Solarize"
    assert first.url == (
        "https://www.arbeitnow.com/jobs/companies/solarize/werkstudent-isms-compliance-berlin-425728"
    )
    assert first.source_job_id == "werkstudent-isms-compliance-berlin-425728"
    assert first.posted_at == datetime(2026, 12, 8, 16, 31, 5, tzinfo=UTC)
    assert first.tags == ["IT Security"]
    assert first.country == "DE"
    assert all(TAG_RE.search(j.description) is None for j in jobs)
    assert all(j.description for j in jobs)


def test_remote_flag_wins() -> None:
    page = {"data": [_item(remote=True, location="Berlin")]}
    assert parse(page)[0].remote_type is RemoteType.REMOTE


def test_contract_inferred_from_job_types() -> None:
    job = parse({"data": [_item(job_types=["part-time"])]})[0]
    assert job.contract_type is ContractType.PART_TIME


def test_parse_skips_malformed_items() -> None:
    page: dict[str, Any] = {
        "data": [_item(), {"title": "No url"}, "junk", None, _item(url="ftp://bad")]
    }
    assert [j.title for j in parse(page)] == ["Dev"]


def test_parse_empty_and_garbled_payloads() -> None:
    assert parse({"data": []}) == []
    assert parse({"links": {}}) == []
    garbled: Any = ["not", "a", "dict"]
    assert parse(garbled) == []


def test_fetch_stops_at_empty_page(payload: dict[str, Any]) -> None:
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = request.url.params["page"]
        pages.append(page)
        return httpx.Response(200, json=payload if page == "1" else {"data": []})

    source = ArbeitnowSource(http=_client(handler))
    jobs = source.fetch(_profile(["it security"], max_pages=5), 50)
    assert pages == ["1", "2"]
    assert jobs and all("security" in (j.title + " ".join(j.tags)).casefold() for j in jobs)


def test_fetch_respects_max_pages(payload: dict[str, Any]) -> None:
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.params["page"])
        return httpx.Response(200, json=payload)

    ArbeitnowSource(http=_client(handler)).fetch(_profile(["engineer"], max_pages=2), 50)
    assert pages == ["1", "2"]


def test_fetch_keyword_filter_drops_unrelated_jobs(payload: dict[str, Any]) -> None:
    source = ArbeitnowSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    assert source.fetch(_profile(["zzz-no-such-term"]), 50) == []


def test_fetch_honours_limit(payload: dict[str, Any]) -> None:
    source = ArbeitnowSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    assert len(source.fetch(_profile(["security"]), 1)) == 1


def test_fetch_garbled_payload_raises_source_error_only() -> None:
    source = ArbeitnowSource(http=_client(lambda _: httpx.Response(200, text="<<not json")))
    with pytest.raises(SourceError):
        source.fetch(_profile(["engineer"]), 10)


def test_health_check_ok(payload: dict[str, Any]) -> None:
    source = ArbeitnowSource(http=_client(lambda _: httpx.Response(200, json=payload)))
    health = source.health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 8


def test_health_check_failing_on_server_error() -> None:
    source = ArbeitnowSource(http=_client(lambda _: httpx.Response(500)))
    assert source.health_check().status is HealthStatus.FAILING


def _item(
    *,
    remote: bool = False,
    location: str = "Berlin",
    job_types: list[str] | None = None,
    url: str = "https://www.arbeitnow.com/jobs/companies/acme/dev-1",
) -> dict[str, Any]:
    return {
        "slug": "dev-1",
        "company_name": "Acme",
        "title": "Dev",
        "description": "<p>Build things</p>",
        "remote": remote,
        "url": url,
        "tags": ["Python"],
        "job_types": job_types or [],
        "location": location,
        "created_at": 1796747465,
    }
