"""The Muse public JSON API (https://www.themuse.com/api/public/jobs).

Flagged off: when recorded, the live endpoint answered automated clients with a
Cloudflare challenge (HTTP 403). We do not evade it. The parser is written from
the public API shape and tested on a hand-made fixture, so the source can be
switched on once the API is reachable again (``--sources themuse``).
"""

from __future__ import annotations

import logging
import time
from typing import Any

from job_scout.interfaces import HealthStatus, Job, Profile, SourceHealth
from job_scout.normalize import html_to_text, infer_country, infer_remote_type, parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://www.themuse.com/api/public/jobs"
MAX_PAGES = 2  # pages requested per run (the API returns a fixed page size)


def _location_names(item: dict[str, Any]) -> list[str]:
    return [str(loc["name"]) for loc in item.get("locations") or [] if loc.get("name")]


def _to_job(item: dict[str, Any]) -> Job:
    """Build one job from a raw entry; raises on malformed data."""
    names = _location_names(item)
    location = ", ".join(names)
    remote = infer_remote_type(*names, str(item["name"]))
    return Job(
        title=str(item["name"]),
        company=str(item["company"]["name"]),
        location=location,
        remote_type=remote,
        country=infer_country(names[0]) if names else None,
        description=html_to_text(str(item.get("contents") or "")),
        url=str(item["refs"]["landing_page"]),
        source="themuse",
        source_job_id=str(item["id"]),
        posted_at=parse_datetime(item.get("publication_date")),
        tags=[str(c["name"]) for c in item.get("categories") or [] if c.get("name")],
    )


def parse(payload: dict[str, Any]) -> list[Job]:
    """Turn the raw payload into jobs (pure function, tested on fixtures)."""
    raw = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    jobs: list[Job] = []
    for item in raw:
        try:
            jobs.append(_to_job(item))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:  # pydantic: ValueError
            logger.debug("skipping malformed item error=%s", type(exc).__name__)
    return jobs


class TheMuseSource:
    """The Muse public API (tech, business and more; off: site blocks automated clients)"""

    name = "themuse"
    description = "The Muse public JSON API (jobs in many countries)"
    enabled_by_default = False
    disabled_reason: str | None = (
        "themuse.com answers automated clients with a Cloudflare challenge (HTTP 403); "
        "no evasion is attempted"
    )

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def _client(self) -> HttpClient:
        if self._http is None:
            self._http = HttpClient(self.name, min_interval_s=2.0)
        return self._http

    def _page(self, page: int, options: dict[str, Any], location: str | None) -> list[Job]:
        params: dict[str, str | int] = {"page": page}
        category = options.get("category")
        if isinstance(category, str) and category:
            params["category"] = category
        if location:
            params["location"] = location
        return parse(self._client().get_json(API_URL, params=params))

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` jobs, at most ``MAX_PAGES`` requests per run."""
        cfg = profile.source_config(self.name)
        want = min(limit, cfg.max_results)
        jobs: list[Job] = []
        for page in range(MAX_PAGES):
            if len(jobs) >= want:
                break
            batch = self._page(page, cfg.options, cfg.location)
            if not batch:
                break
            jobs.extend(batch)
        return jobs[:want]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(self._page(0, {}, None))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = TheMuseSource()
