"""Rekrute source: parser on a fixture, fetch through a mock transport."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from job_scout.interfaces import ContractType, HealthStatus, Profile, Source, SourceError
from job_scout.sources._http import HttpClient
from job_scout.sources.rekrute import SOURCE, RekruteSource, parse

ROBOTS = "User-agent: *\nAllow: /\n"


@pytest.fixture
def listing(load_fixture: Callable[[str, str], str]) -> str:
    return load_fixture("rekrute", "listing.html")


def make_source(
    handler: Callable[[httpx.Request], httpx.Response] | None = None,
    status: int = 200,
    body: str = "",
) -> RekruteSource:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        return httpx.Response(status, text=body)

    http = HttpClient(
        "rekrute", transport=httpx.MockTransport(handler or respond), sleep=lambda _: None
    )
    return RekruteSource(http)


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "rekrute"
    assert SOURCE.enabled_by_default is False
    assert SOURCE.disabled_reason


def test_parse_fixture(listing: str) -> None:
    jobs = parse(listing)
    assert len(jobs) == 6
    first = jobs[0]
    assert first.title == "Développeur Python Senior"
    assert first.company == "Atlas Digital"
    assert first.location == "Casablanca"
    assert first.country == "MA"
    assert first.url == (
        "https://www.rekrute.com/offre-emploi-developpeur-python-senior-recrutement-"
        "atlas-digital-casablanca-1001.html"
    )
    assert first.source_job_id == "1001"
    assert first.posted_at == datetime(2026, 12, 1, tzinfo=UTC)
    assert first.contract_type is ContractType.FULL_TIME
    assert first.language == "fr"
    assert "FastAPI" in first.description
    assert all("<" not in j.description and "Contrat" not in j.description for j in jobs)
    assert jobs[3].contract_type is ContractType.INTERNSHIP


def test_card_without_link_or_company_is_handled() -> None:
    html = (
        '<li class="post-id"><div class="info">no link</div></li>'
        '<li class="post-id" id="9"><a class="titreJob" href="/o-9.html">Dev</a>'
        '<em class="date">du 31/02/2026</em></li>'
    )
    jobs = parse(html)
    assert [j.title for j in jobs] == ["Dev"]
    assert jobs[0].company == "Unknown company"
    assert jobs[0].location == "" and jobs[0].posted_at is None


def test_bad_card_is_skipped_not_fatal() -> None:
    # An href that makes the Job invalid (not http) must only drop that card.
    html = (
        '<li class="post-id"><a class="titreJob" href="mailto:x@y.z">Bad</a></li>'
        '<li class="post-id"><a class="titreJob" href="/ok.html">Good</a>'
        '<em class="date">sans date</em></li>'
    )
    assert [j.title for j in parse(html)] == ["Good"]


@pytest.mark.parametrize("html", ["", "<html><body>nothing</body></html>", "<<li class=post-id"])
def test_empty_or_garbled_html(html: str) -> None:
    assert parse(html) == []


def test_fetch_paginates_and_respects_limit(listing: str, sample_profile: Profile) -> None:
    pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=ROBOTS)
        pages.append(request.url.params["p"])
        return httpx.Response(200, text=listing if request.url.params["p"] == "1" else "")

    source = make_source(handler)
    assert len(source.fetch(sample_profile, 4)) == 4
    assert pages == ["1"]
    pages.clear()
    assert len(source.fetch(sample_profile, 100)) == 6
    assert pages == ["1", "2"]


def test_fetch_empty_page(sample_profile: Profile) -> None:
    assert make_source(body="<html></html>").fetch(sample_profile, 10) == []


def test_fetch_403_raises(sample_profile: Profile) -> None:
    with pytest.raises(SourceError):
        make_source(status=403, body="Access denied.").fetch(sample_profile, 10)


def test_health_check(listing: str) -> None:
    assert make_source(body=listing).health_check().status is HealthStatus.OK
    assert make_source(body="<html></html>").health_check().status is HealthStatus.DEGRADED
    assert make_source(status=403).health_check().status is HealthStatus.FAILING
