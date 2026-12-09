"""We Work Remotely source: RSS fixture, title split, fetch via MockTransport (no network)."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime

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
from job_scout.sources.weworkremotely import (
    SOURCE,
    WeWorkRemotelySource,
    categories_for,
    parse,
)

TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> HttpClient:
    return HttpClient(
        "weworkremotely",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        respect_robots=False,
        min_interval_s=0,
    )


def _profile(terms: list[str], **options: list[str]) -> Profile:
    source = SourceConfig(search_terms=terms, options=dict(options))
    return Profile(name="test", target_titles=["Engineer"], sources={"weworkremotely": source})


@pytest.fixture
def feed(load_fixture: Callable[[str, str], str]) -> str:
    return load_fixture("weworkremotely", "feed.xml")


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "weworkremotely"
    assert SOURCE.enabled_by_default is True


def test_parse_fixture(feed: str) -> None:
    jobs = parse(feed)
    assert len(jobs) == 8
    first = jobs[0]
    assert first.title == "Coordinator - Conversion Rate Optimization"
    assert first.company == "Hard Rock Digital"
    assert first.url.startswith("https://weworkremotely.com/remote-jobs/hard-rock-digital-")
    assert first.posted_at == datetime(2026, 12, 8, 17, 40, 53, tzinfo=UTC)
    assert first.contract_type is ContractType.FULL_TIME
    assert first.location == "USA Only"
    assert first.country == "US"
    assert all(j.remote_type is RemoteType.REMOTE for j in jobs)
    assert all(TAG_RE.search(j.description) is None for j in jobs)
    assert all(j.description for j in jobs)


def test_parse_splits_company_on_first_colon() -> None:
    feed = _feed_with_titles("Acme: Lead: Platform Engineer")
    job = parse(feed)[0]
    assert (job.company, job.title) == ("Acme", "Lead: Platform Engineer")


def test_parse_without_company_prefix_uses_placeholder() -> None:
    job = parse(_feed_with_titles("Platform Engineer"))[0]
    assert (job.company, job.title) == ("Unknown company", "Platform Engineer")


def test_parse_skips_items_without_link() -> None:
    feed = _feed_with_titles("Acme: Dev", link="")
    assert parse(feed) == []


def test_parse_garbled_feed_returns_empty() -> None:
    assert parse("this is not xml <<") == []
    assert parse("") == []


def test_fetch_keeps_matching_titles(feed: str) -> None:
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(200, text=feed)))
    jobs = source.fetch(_profile(["coordinator"]), 50)
    assert [j.title for j in jobs] == ["Coordinator - Conversion Rate Optimization"]


def test_fetch_honours_limit(feed: str) -> None:
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(200, text=feed)))
    assert len(source.fetch(_profile(["specialist"]), 2)) == 2


def test_fetch_uses_category_feeds(feed: str) -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(200, text=feed)

    WeWorkRemotelySource(http=_client(handler)).fetch(
        _profile(["engineer"], categories=["remote-programming-jobs"]), 10
    )
    assert urls == ["https://weworkremotely.com/categories/remote-programming-jobs.rss"]


def test_fetch_adds_category_feeds_that_fit_the_search_terms(feed: str) -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        return httpx.Response(200, text=feed)

    WeWorkRemotelySource(http=_client(handler)).fetch(_profile(["Product Designer"]), 10)
    assert urls == [
        "https://weworkremotely.com/remote-jobs.rss",
        "https://weworkremotely.com/categories/remote-design-jobs.rss",
        "https://weworkremotely.com/categories/remote-product-jobs.rss",
    ]


def test_fetch_survives_a_failing_category_feed_and_stops_asking(feed: str) -> None:
    urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls.append(str(request.url))
        if "/categories/" in str(request.url):
            return httpx.Response(404)
        return httpx.Response(200, text=feed)

    jobs = WeWorkRemotelySource(http=_client(handler)).fetch(_profile(["Product Designer"]), 50)
    assert len(urls) == 2  # main feed, one failed category, no further category requests
    main_only = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(200, text=feed)))
    assert jobs == main_only.fetch(_profile(["Product Designer"]), 50)


def test_categories_for_is_empty_for_unknown_terms() -> None:
    assert categories_for(["Zeppelin Pilot"]) == []


def test_fetch_empty_feed_returns_nothing() -> None:
    empty = '<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(200, text=empty)))
    assert source.fetch(_profile(["engineer"]), 10) == []


def test_fetch_garbled_feed_returns_nothing() -> None:
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(200, text="<rss><")))
    assert source.fetch(_profile(["engineer"]), 10) == []


def test_fetch_server_error_raises_source_error() -> None:
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(404)))
    with pytest.raises(SourceError):
        source.fetch(_profile(["engineer"]), 10)


def test_health_check_ok(feed: str) -> None:
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(200, text=feed)))
    health = source.health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 8


def test_health_check_failing_on_server_error() -> None:
    source = WeWorkRemotelySource(http=_client(lambda _: httpx.Response(500)))
    assert source.health_check().status is HealthStatus.FAILING


def _feed_with_titles(title: str, link: str = "https://weworkremotely.com/remote-jobs/x") -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
        f"<item><title>{title}</title><link>{link}</link>"
        "<description>&lt;p&gt;Hello&lt;/p&gt;</description>"
        "<pubDate>Tue, 08 Dec 2026 17:40:53 +0000</pubDate>"
        "<region>Anywhere in the World</region><type>Full-Time</type></item>"
        "</channel></rss>"
    )
