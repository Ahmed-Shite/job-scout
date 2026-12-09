"""We Work Remotely RSS feed (WP8).

Each item title reads ``Company: Job title``. The feed has no keyword search,
so items are kept only when their title or category mentions a search term.
The main feed holds only the newest 100 jobs, so we also read the category
feeds that fit the search terms (``_CATEGORY_WORDS``), or ``options.categories``.
"""

from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from typing import Final

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SourceError,
    SourceHealth,
)
from job_scout.normalize import html_to_text, infer_country, matches_search_terms, parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

FEED_URL = "https://weworkremotely.com/remote-jobs.rss"
CATEGORY_URL: Final = "https://weworkremotely.com/categories/{slug}.rss"
SOURCE_NAME = "weworkremotely"
UNKNOWN_COMPANY = "Unknown company"
#: Category feed slug -> words that, found in a search term, select that feed.
_CATEGORY_WORDS: Final[dict[str, tuple[str, ...]]] = {
    "remote-design-jobs": ("design", "ux", "ui", "creative", "illustrat", "brand"),
    "remote-front-end-programming-jobs": ("front", "ui", "ux", "react", "javascript", "web"),
    "remote-back-end-programming-jobs": ("back", "python", "java", "ruby", "php", "golang", "api"),
    "remote-full-stack-programming-jobs": ("full", "software", "developer", "programmer", "web"),
    "remote-devops-sysadmin-jobs": ("devops", "sre", "reliability", "cloud", "infrastructure"),
    "remote-product-jobs": ("product",),
    "remote-customer-support-jobs": ("support", "customer", "success"),
    "remote-sales-and-marketing-jobs": ("sales", "marketing", "growth", "seo", "content"),
    "remote-management-and-finance-jobs": ("finance", "account", "operations", "manager", "hr"),
}


def categories_for(terms: list[str]) -> list[str]:
    """Category feeds worth reading for these search terms (pure; may be empty)."""
    text = " ".join(terms).casefold()
    return [slug for slug, words in _CATEGORY_WORDS.items() if any(w in text for w in words)]


def _split_title(raw: str) -> tuple[str, str]:
    """Split ``Company: Job title`` on the first colon; company is 'Unknown company' if absent."""
    company, sep, title = raw.partition(": ")
    if not sep or not title.strip():
        return UNKNOWN_COMPANY, raw.strip()
    return company.strip() or UNKNOWN_COMPANY, title.strip()


def _contract(value: str) -> ContractType:
    """Map 'Full-Time' and similar to ContractType, else UNKNOWN."""
    try:
        return ContractType(value.strip().lower().replace("-", "_").replace(" ", "_"))
    except ValueError:
        return ContractType.UNKNOWN


def _text(item: ET.Element, tag: str) -> str:
    """Text of a child element, or empty string."""
    return (item.findtext(tag) or "").strip()


def _to_job(item: ET.Element) -> Job:
    """Build one Job from an RSS <item>; raises on malformed data."""
    company, title = _split_title(_text(item, "title"))
    region = _text(item, "region")
    category = _text(item, "category")
    url = _text(item, "link") or _text(item, "guid")
    return Job(
        title=title,
        company=company,
        location=region,
        remote_type=RemoteType.REMOTE,  # We Work Remotely only lists remote work
        country=infer_country(region),
        description=html_to_text(_text(item, "description")),
        url=url,
        source=SOURCE_NAME,
        posted_at=parse_datetime(_text(item, "pubDate") or None),
        contract_type=_contract(_text(item, "type")),
        tags=[category] if category else [],
    )


def parse(xml_text: str) -> list[Job]:
    """Turn the raw RSS text into jobs (pure function, tested on fixtures)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.debug("feed is not well-formed source=%s error=%s", SOURCE_NAME, exc)
        return []
    jobs: list[Job] = []
    for item in root.iter("item"):
        try:
            jobs.append(_to_job(item))
        except (ValueError, TypeError) as exc:
            logger.debug(
                "skipping malformed item source=%s error=%s", SOURCE_NAME, type(exc).__name__
            )
    return jobs


class WeWorkRemotelySource:
    """We Work Remotely RSS feed"""

    name = SOURCE_NAME
    description = "We Work Remotely RSS feed"
    enabled_by_default = True
    disabled_reason: str | None = None

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def _client(self) -> HttpClient:
        """Create the polite HTTP client on first use."""
        if self._http is None:
            self._http = HttpClient(self.name, min_interval_s=1.0)
        return self._http

    def _feed(self, url: str, *, optional: bool) -> list[Job]:
        """Read one feed. An optional (extra) feed that fails is logged and skipped."""
        try:
            return parse(self._client().get_text(url))
        except SourceError as exc:
            if not optional:
                raise
            logger.warning("category_feed_failed source=%s url=%s error=%s", self.name, url, exc)
            return []

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Read the main feed plus fitting category feeds, keep matching items."""
        cfg = profile.source_config(self.name)
        terms = profile.search_terms_for(self.name)
        slugs = cfg.options.get("categories")
        if isinstance(slugs, list) and slugs:  # explicit choice: only these feeds
            feeds = [(CATEGORY_URL.format(slug=slug), False) for slug in slugs if slug]
        else:
            extra = [(CATEGORY_URL.format(slug=slug), True) for slug in categories_for(terms)]
            feeds = [(FEED_URL, False), *extra]
        jobs: dict[str, Job] = {}
        for url, optional in feeds:
            batch = self._feed(url, optional=optional)
            if optional and not batch:  # a failing or empty extra feed: stop asking for more
                break
            for job in batch:
                if matches_search_terms(f"{job.title} {' '.join(job.tags)}", terms):
                    jobs.setdefault(job.job_id, job)
        return list(jobs.values())[:limit]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(parse(self._client().get_text(FEED_URL)))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = WeWorkRemotelySource()
