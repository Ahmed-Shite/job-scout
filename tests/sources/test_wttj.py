"""Welcome to the Jungle source: JobPosting parsing, sitemap-driven fetch, flagged-off health."""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Profile,
    RemoteType,
    SalaryPeriod,
    Source,
    SourceError,
)
from job_scout.sources._http import HttpClient
from job_scout.sources.wttj import SOURCE, WelcomeToTheJungleSource, parse

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "wttj"
BASE = "https://www.welcometothejungle.com"
JOB_URL = f"{BASE}/fr/companies/acme/jobs/ingenieur-backend-python_paris_a1"
OTHER_URL = f"{BASE}/fr/companies/zeta/jobs/chef-de-cuisine_nice_z9"


@pytest.fixture
def payload() -> list[dict[str, object]]:
    data: list[dict[str, object]] = json.loads((FIXTURES / "jobs.json").read_text("utf-8"))
    return data


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "wttj"
    assert SOURCE.enabled_by_default is False
    assert SOURCE.disabled_reason


def test_parse_fixture(payload: list[dict[str, object]]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 3  # the posting without a url is skipped
    first = jobs[0]
    assert (first.title, first.company, first.url) == (
        "Ingenieur Backend Python",
        "Acme",
        JOB_URL,
    )
    assert first.location == "Paris, FR"
    assert first.country == "FR"
    assert first.contract_type is ContractType.FULL_TIME
    assert first.posted_at is not None and first.posted_at.year == 2026
    assert first.language == "fr"
    assert not re.search(r"<[a-z/][^>]*>", first.description)
    assert "Python et PostgreSQL" in first.description


def test_parse_variants(payload: list[dict[str, object]]) -> None:
    _, intern, remote = parse(payload)
    assert intern.contract_type is ContractType.INTERNSHIP
    assert intern.country == "FR"  # from the country name
    assert remote.remote_type is RemoteType.REMOTE
    assert (remote.salary_min, remote.salary_max) == (60000, 75000)
    assert (remote.salary_currency, remote.salary_period) == ("EUR", SalaryPeriod.YEAR)


def test_parse_html_page() -> None:
    jobs = parse((FIXTURES / "job_page.html").read_text("utf-8"))
    assert [j.url for j in jobs] == [JOB_URL]  # broken JSON-LD block ignored


def test_parse_empty_and_garbled() -> None:
    assert parse([]) == []
    assert parse("") == []
    assert parse(None) == []
    assert parse({"@type": "JobPosting", "title": 5, "url": None}) == []
    assert parse("<script type='application/ld+json'>[1, 2]</script>") == []


def _sitemap(urls: list[tuple[str, str]]) -> bytes:
    rows = "".join(f"<url><loc>{u}</loc><lastmod>{m}</lastmod></url>" for u, m in urls)
    return gzip.compress(f"<urlset>{rows}</urlset>".encode())


def _http(handler: Callable[[httpx.Request], httpx.Response]) -> HttpClient:
    return HttpClient(
        "wttj", min_interval_s=0, transport=httpx.MockTransport(handler), sleep=lambda _s: None
    )


def _site(request: httpx.Request, seen: list[str]) -> httpx.Response:
    path = request.url.path
    seen.append(path)
    if path == "/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /me/*\n")
    if path.endswith("index.xml.gz"):
        shard = f"<loc>{BASE}/sitemaps/job-listings.0.xml.gz</loc>"
        shard += f"<loc>{BASE}/sitemaps/main.0.xml.gz</loc>"
        return httpx.Response(
            200, content=gzip.compress(f"<sitemapindex>{shard}</sitemapindex>".encode())
        )
    if path.endswith("job-listings.0.xml.gz"):
        return httpx.Response(
            200, content=_sitemap([(JOB_URL, "2026-12-03"), (OTHER_URL, "2026-12-04")])
        )
    if path.endswith("ingenieur-backend-python_paris_a1"):
        return httpx.Response(200, text=(FIXTURES / "job_page.html").read_text("utf-8"))
    return httpx.Response(404)


def test_fetch_follows_sitemap_and_filters_by_term(sample_profile: Profile) -> None:
    seen: list[str] = []
    source = WelcomeToTheJungleSource(_http(lambda r: _site(r, seen)))
    jobs = source.fetch(sample_profile.model_copy(update={"target_titles": ["backend"]}), 5)
    assert [j.company for j in jobs] == ["Acme"]
    assert not any("chef-de-cuisine" in p for p in seen)  # non-matching slug never requested


def test_fetch_limit_and_failing_page(sample_profile: Profile) -> None:
    profile = sample_profile.model_copy(update={"target_titles": ["backend", "chef"]})
    seen: list[str] = []
    source = WelcomeToTheJungleSource(_http(lambda r: _site(r, seen)))
    assert source.fetch(profile, 1) == []  # limit 1 -> only the newest slug (chef, 404) is tried
    assert len(source.fetch(profile, 5)) == 1  # the 404 page is skipped, not fatal


def test_fetch_blocked_raises(sample_profile: Profile) -> None:
    def blocked(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404 if request.url.path == "/robots.txt" else 403)

    with pytest.raises(SourceError):
        WelcomeToTheJungleSource(_http(blocked)).fetch(sample_profile, 3)


def test_health_check_reports_disabled() -> None:
    health = SOURCE.health_check()
    assert health.status is HealthStatus.DISABLED
    assert health.message == SOURCE.disabled_reason
