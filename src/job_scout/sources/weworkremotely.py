"""We Work Remotely RSS feed (WP8).

Each item title reads ``Company: Job title``. The feed has no keyword search,
so items are kept only when their title or category mentions a search term.
"""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from typing import Final

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SourceHealth,
)
from job_scout.normalize import html_to_text, infer_country, parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

FEED_URL = "https://weworkremotely.com/remote-jobs.rss"
CATEGORY_URL: Final = "https://weworkremotely.com/categories/{slug}.rss"
SOURCE_NAME = "weworkremotely"
UNKNOWN_COMPANY = "Unknown company"


def _matches(text: str, terms: list[str]) -> bool:
    """True if any term appears in ``text`` as whole words (case-insensitive)."""
    folded = text.casefold()
    return any(re.search(rf"(?<!\w){re.escape(t.casefold())}(?!\w)", folded) for t in terms)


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

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Read the main feed (or the configured category feeds), keep matching items."""
        cfg = profile.source_config(self.name)
        slugs = cfg.options.get("categories")
        urls = (
            [CATEGORY_URL.format(slug=slug) for slug in slugs if slug]
            if isinstance(slugs, list) and slugs
            else [FEED_URL]
        )
        terms = profile.search_terms_for(self.name)
        jobs: dict[str, Job] = {}
        for url in urls:
            for job in parse(self._client().get_text(url)):
                if _matches(f"{job.title} {' '.join(job.tags)}", terms):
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
