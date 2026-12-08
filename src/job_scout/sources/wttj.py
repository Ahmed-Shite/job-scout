"""Welcome to the Jungle (https://www.welcometothejungle.com): schema.org JobPosting pages.

Uses only robots.txt-allowed pages: sitemaps and each job page's JSON-LD. As of
2026-12 the CDN answers HTTP 403 to non-browser clients, so the source is flagged off.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
from typing import Any

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SalaryPeriod,
    SourceError,
    SourceHealth,
)
from job_scout.normalize import detect_language, html_to_text, infer_country, parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

SOURCE_NAME = "wttj"
UNKNOWN = ContractType.UNKNOWN
SITEMAP_INDEX = "https://www.welcometothejungle.com/sitemaps/index.xml.gz"
MAX_PAGES = 25
_JSONLD_RE = re.compile(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", re.S | re.I)
_LOC_RE = re.compile(r"<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]+)</lastmod>)?")
_CONTRACTS = {c.name: c for c in ContractType}
_CONTRACTS |= {"CONTRACTOR": ContractType.CONTRACT, "INTERN": ContractType.INTERNSHIP}
_PERIODS = {p.name: p for p in SalaryPeriod}


def _postings(payload: Any) -> list[dict[str, Any]]:
    """Collect every ``JobPosting`` object from HTML pages, JSON-LD dicts or lists of both."""
    if isinstance(payload, str):
        blocks: list[Any] = []
        for raw in _JSONLD_RE.findall(payload):
            try:
                blocks.append(json.loads(raw))
            except ValueError:
                logger.debug("skipping unparsable JSON-LD block")
        return _postings(blocks)
    if isinstance(payload, list):
        return [p for item in payload for p in _postings(item)]
    if isinstance(payload, dict):
        if "@graph" in payload:
            return _postings(payload["@graph"])
        kind = payload.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            return [payload]
    return []


def _text(value: Any) -> str:
    """A string from a schema.org value that may be a string or a ``{"name": ...}`` object."""
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip() if isinstance(value, str) else ""


def _obj(value: Any) -> dict[str, Any]:
    """The value if it is a JSON object, else an empty dict."""
    return value if isinstance(value, dict) else {}


def _first(value: Any) -> Any:
    """First element of a list, else the value itself."""
    return value[0] if isinstance(value, list) and value else value


def _job(item: dict[str, Any]) -> Job:
    """Build one ``Job`` from a ``JobPosting``; raises on missing title or url."""
    address = _obj(_obj(_first(item.get("jobLocation"))).get("address"))
    city = _text(address.get("addressLocality"))
    country_name = _text(address.get("addressCountry"))
    location = ", ".join(p for p in (city, country_name) if p)
    country = country_name.upper() if len(country_name) == 2 else infer_country(location)
    pay = _obj(item.get("baseSalary"))
    amount = _obj(pay.get("value"))
    description = html_to_text(str(item.get("description") or ""))
    remote = item.get("jobLocationType") == "TELECOMMUTE"
    return Job(
        title=_text(item["title"]),
        company=_text(item.get("hiringOrganization")) or "Unknown company",
        location=location,
        country=country,
        remote_type=RemoteType.REMOTE if remote else RemoteType.UNKNOWN,
        contract_type=_CONTRACTS.get(str(_first(item.get("employmentType"))).upper(), UNKNOWN),
        description=description,
        url=str(item["url"]),
        source=SOURCE_NAME,
        source_job_id=_text(item.get("identifier")) or None,
        posted_at=parse_datetime(item.get("datePosted")),
        salary_min=amount.get("minValue"),
        salary_max=amount.get("maxValue"),
        salary_currency=pay.get("currency"),
        salary_period=_PERIODS.get(str(amount.get("unitText")).upper()),
        language=detect_language(description),
    )


def parse(payload: Any) -> list[Job]:
    """Turn job-page HTML (or its JSON-LD) into jobs (pure function, tested on fixtures)."""
    jobs: list[Job] = []
    for item in _postings(payload):
        try:
            jobs.append(_job(item))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            logger.debug("skipping malformed JobPosting error=%s", type(exc).__name__)
    return jobs


def _sitemap_entries(http: HttpClient, url: str) -> list[tuple[str, str]]:
    """``(loc, lastmod)`` pairs of a (possibly gzipped) sitemap."""
    body = http.get(url).content
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return [(m.group(1), m.group(2) or "") for m in _LOC_RE.finditer(body.decode("utf-8"))]


class WelcomeToTheJungleSource:
    """Welcome to the Jungle public job pages (FR/EU, JSON-LD)"""

    name = SOURCE_NAME
    description = "Welcome to the Jungle public job pages (FR/EU, JSON-LD)"
    enabled_by_default = False
    disabled_reason: str | None = (
        "welcometothejungle.com answers HTTP 403 to non-browser clients on job pages (2026-12)."
    )

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Read the newest job-sitemap entries matching the search terms, parse their pages."""
        http = self._http or HttpClient(self.name)
        terms = [t.casefold() for t in profile.search_terms_for(self.name)]
        shards = [u for u, _ in _sitemap_entries(http, SITEMAP_INDEX) if "/job-listings." in u]
        entries = _sitemap_entries(http, shards[-1]) if shards else []
        wanted = sorted(((mod, url) for url, mod in entries if _matches(url, terms)), reverse=True)
        jobs: list[Job] = []
        for _, url in wanted[: min(limit, MAX_PAGES)]:
            try:
                jobs.extend(parse(http.get_text(url)))
            except SourceError as exc:
                logger.debug("skipping page error=%s", exc)
        return jobs[:limit]

    def health_check(self) -> SourceHealth:
        """Report DISABLED with the reason (the site blocks us); no network access."""
        return SourceHealth(
            name=self.name,
            status=HealthStatus.DISABLED,
            message=self.disabled_reason or "disabled",
        )


def _matches(url: str, terms: list[str]) -> bool:
    """Whether the job slug (last path part) contains any search term."""
    slug = url.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").casefold()
    return not terms or any(t in slug for t in terms)


SOURCE = WelcomeToTheJungleSource()
