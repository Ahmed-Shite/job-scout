"""Arbeitnow public JSON API (WP8).

Paginated (``?page=n``, about 300 jobs a page, newest first). The API has no
keyword search, so items are kept only when their title or tags mention a
search term. Free public API: please keep requests modest (``max_pages``).
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

from job_scout.interfaces import (
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SourceHealth,
)
from job_scout.normalize import (
    html_to_text,
    infer_contract_type,
    infer_country,
    infer_remote_type,
    parse_datetime,
)
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://www.arbeitnow.com/api/job-board-api"
SOURCE_NAME = "arbeitnow"
DEFAULT_MAX_PAGES = 3


def _matches(text: str, terms: list[str]) -> bool:
    """True if any term appears in ``text`` as whole words (case-insensitive)."""
    folded = text.casefold()
    return any(re.search(rf"(?<!\w){re.escape(t.casefold())}(?!\w)", folded) for t in terms)


def _to_job(item: dict[str, Any]) -> Job:
    """Build one Job from a raw Arbeitnow item; raises on malformed data."""
    raw_tags = item.get("tags")
    raw_types = item.get("job_types")
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
    job_types = " ".join(str(t) for t in raw_types) if isinstance(raw_types, list) else ""
    title = item["title"]
    location = str(item.get("location") or "")
    description = html_to_text(str(item.get("description") or ""))
    if item.get("remote") is True:
        remote_type = RemoteType.REMOTE
    else:
        remote_type = infer_remote_type(title, location, description)
    return Job(
        title=title,
        company=str(item.get("company_name") or "").strip() or "Unknown company",
        location=location,
        remote_type=remote_type,
        country=infer_country(location),
        description=description,
        url=item["url"],
        source=SOURCE_NAME,
        source_job_id=str(item["slug"]) if item.get("slug") else None,
        posted_at=parse_datetime(item.get("created_at")),
        contract_type=infer_contract_type(f"{job_types} {title}"),
        tags=tags,
    )


def parse(payload: dict[str, Any]) -> list[Job]:
    """Turn one page of the API response into jobs (pure function, tested on fixtures)."""
    raw_jobs = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(raw_jobs, list):
        return []
    jobs: list[Job] = []
    for item in raw_jobs:
        try:
            jobs.append(_to_job(item))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            logger.debug(
                "skipping malformed item source=%s error=%s", SOURCE_NAME, type(exc).__name__
            )
    return jobs


class ArbeitnowSource:
    """Arbeitnow public JSON API (Europe, remote)"""

    name = SOURCE_NAME
    description = "Arbeitnow public JSON API (Europe, remote)"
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
        """Page through the board (up to ``max_pages``) and keep matching jobs."""
        cfg = profile.source_config(self.name)
        max_pages = cfg.options.get("max_pages")
        pages = max_pages if isinstance(max_pages, int) and max_pages > 0 else DEFAULT_MAX_PAGES
        terms = profile.search_terms_for(self.name)
        jobs: dict[str, Job] = {}
        for page in range(1, pages + 1):
            payload = self._client().get_json(API_URL, params={"page": page})
            batch = parse(payload)
            for job in batch:
                if _matches(f"{job.title} {' '.join(job.tags)}", terms):
                    jobs.setdefault(job.job_id, job)
            if not batch or len(jobs) >= limit:
                break
        return list(jobs.values())[:limit]

    def health_check(self) -> SourceHealth:
        """One small live request (first page); never raises."""
        start = time.monotonic()
        try:
            count = len(parse(self._client().get_json(API_URL, params={"page": 1})))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = ArbeitnowSource()
