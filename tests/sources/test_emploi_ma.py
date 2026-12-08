"""Emploi.ma source: parsing the fixture, fetch via a mock transport, health."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import httpx
import pytest

from job_scout.interfaces import ContractType, HealthStatus, Job, Profile, Source
from job_scout.sources._http import HttpClient
from job_scout.sources.emploi_ma import SOURCE, EmploiMaSource, parse

Loader = Callable[[str, str], str]
Handler = Callable[[httpx.Request], httpx.Response]


def _source(handler: Handler) -> EmploiMaSource:
    http = HttpClient(
        "emploi_ma", transport=httpx.MockTransport(handler), sleep=lambda _: None, min_interval_s=0
    )
    return EmploiMaSource(http)


def _handler(page_html: str, requests: list[httpx.Request] | None = None) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if requests is not None:
            requests.append(request)
        return httpx.Response(200, text=page_html)

    return handle


@pytest.fixture
def listing(load_fixture: Loader) -> str:
    return load_fixture("emploi_ma", "listing.html")


@pytest.fixture
def profile(sample_profile: Profile) -> Profile:
    return sample_profile.model_copy(update={"target_titles": ["python"]})


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "emploi_ma"
    assert SOURCE.enabled_by_default is False
    assert SOURCE.disabled_reason


def test_parse_fixture(listing: str) -> None:
    jobs = parse(listing)
    assert len(jobs) == 5  # the card without a title link is skipped
    first = jobs[0]
    assert first.title == "Développeur Python Senior"
    assert first.company == "Capgemini Maroc"
    assert first.url == (
        "https://www.emploi.ma/offre-emploi-maroc/developpeur-python-senior-casablanca-1234567"
    )
    assert first.source_job_id == "1234567"
    assert first.location == "Casablanca"
    assert first.country == "MA"
    assert first.contract_type is ContractType.FULL_TIME
    assert first.language == "fr"
    assert first.posted_at == datetime(2026, 12, 3, tzinfo=UTC)
    assert jobs[1].posted_at == datetime(2026, 12, 2, tzinfo=UTC)  # dd/mm/yyyy


def test_descriptions_are_plain_text(listing: str) -> None:
    jobs = parse(listing)
    assert all(j.description and "<" not in j.description for j in jobs)


@pytest.mark.parametrize("html", ["", "<html><body><p>nothing</p></body></html>", "<div><<<>>"])
def test_parse_empty_or_garbled(html: str) -> None:
    assert parse(html) == []


def test_card_without_company_or_date_is_kept() -> None:
    html = '<div class="card-job"><h3><a href="/offre/x-9">Poste</a></h3></div>'
    (job,) = parse(html)
    assert job.company == "Unknown company"
    assert job.posted_at is None


def test_invalid_date_falls_back_to_none() -> None:
    html = '<div class="card-job"><h3><a href="/o/x-9">T</a></h3><time>31.02.2026</time></div>'
    assert parse(html)[0].posted_at is None


def test_datetime_attribute_is_used_without_text_date() -> None:
    html = (
        '<div class="card-job"><h3><a href="/o/x-9">T</a></h3>'
        '<time datetime="2026-11-20T08:00:00Z">hier</time></div>'
    )
    assert parse(html)[0].posted_at == datetime(2026, 11, 20, 8, tzinfo=UTC)


def test_fetch_uses_search_url_and_stops_on_repeat(listing: str, profile: Profile) -> None:
    requests: list[httpx.Request] = []
    jobs = _source(_handler(listing, requests)).fetch(profile, 50)
    assert requests[0].url.path == "/recherche-jobs-maroc/python"
    assert requests[1].url.params["page"] == "1"  # page 2 repeats page 1 -> stop
    assert len(requests) == 2
    assert len(jobs) == 5
    assert all(isinstance(j, Job) for j in jobs)


def test_fetch_respects_limit(listing: str, profile: Profile) -> None:
    assert len(_source(_handler(listing)).fetch(profile, 2)) == 2


def test_fetch_empty_page(profile: Profile) -> None:
    assert _source(_handler("<html></html>")).fetch(profile, 10) == []


def test_health_ok(listing: str) -> None:
    health = _source(_handler(listing)).health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 5


def test_health_degraded_when_empty() -> None:
    assert _source(_handler("<html></html>")).health_check().status is HealthStatus.DEGRADED


def test_health_failing_on_403() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(403, text="Just a moment...")

    assert _source(handle).health_check().status is HealthStatus.FAILING


def test_malformed_card_is_skipped() -> None:
    html = '<div class="card-job"><h3><a href="">  </a></h3></div>'
    assert parse(html) == []
