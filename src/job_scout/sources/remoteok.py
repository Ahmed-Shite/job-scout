"""RemoteOK JSON API (WP8).

The API returns every recent job in one array; its first element is a legal
notice. Terms: keep the link back to each posting. Because the API has no
keyword search, items are kept only when their title or tags mention a search
term (whole word, case-insensitive).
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
    SalaryPeriod,
    SourceHealth,
)
from job_scout.normalize import html_to_text, infer_country, parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://remoteok.com/api"
SOURCE_NAME = "remoteok"


def _matches(text: str, terms: list[str]) -> bool:
    """True if any term appears in ``text`` as whole words (case-insensitive)."""
    folded = text.casefold()
    return any(re.search(rf"(?<!\w){re.escape(t.casefold())}(?!\w)", folded) for t in terms)


def _to_job(item: dict[str, Any]) -> Job:
    """Build one Job from a raw RemoteOK item; raises on malformed data."""
    raw_tags = item.get("tags")
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
    location = str(item.get("location") or "")
    salary_min = _positive(item.get("salary_min"))
    salary_max = _positive(item.get("salary_max"))
    has_salary = salary_min is not None or salary_max is not None
    return Job(
        title=item["position"],
        company=str(item.get("company") or "").strip() or "Unknown company",
        location=location,
        remote_type=RemoteType.REMOTE,  # RemoteOK only lists remote work
        country=infer_country(location),
        description=html_to_text(str(item.get("description") or "")),
        url=item["url"],
        source=SOURCE_NAME,
        source_job_id=str(item["id"]) if item.get("id") is not None else None,
        posted_at=parse_datetime(item.get("epoch") or item.get("date")),
        # RemoteOK publishes yearly USD figures; 0 means "not stated".
        salary_min=salary_min,
        salary_max=salary_max,
        salary_currency="USD" if has_salary else None,
        salary_period=SalaryPeriod.YEAR if has_salary else None,
        tags=tags,
    )


def _positive(value: object) -> float | None:
    """A salary figure as float, or None when absent or zero."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if number > 0 else None


def parse(payload: list[dict[str, Any]]) -> list[Job]:
    """Turn the raw payload into jobs (pure function, tested on fixtures).

    The first element is the legal notice; it has no ``position`` and is skipped.
    """
    if not isinstance(payload, list):
        return []
    jobs: list[Job] = []
    for item in payload:
        try:
            if "legal" in item and "position" not in item:
                continue
            jobs.append(_to_job(item))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            logger.debug(
                "skipping malformed item source=%s error=%s", SOURCE_NAME, type(exc).__name__
            )
    return jobs


class RemoteOKSource:
    """RemoteOK public JSON API (remote jobs)"""

    name = SOURCE_NAME
    description = "RemoteOK public JSON API (remote jobs)"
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
        """Fetch the feed once and keep jobs matching the profile's search terms."""
        cfg = profile.source_config(self.name)
        terms = profile.search_terms_for(self.name)
        extra_tags = cfg.options.get("tags")
        if isinstance(extra_tags, list):
            terms = [*terms, *extra_tags]
        payload = self._client().get_json(API_URL)
        matched = [
            job for job in parse(payload) if _matches(f"{job.title} {' '.join(job.tags)}", terms)
        ]
        return matched[:limit]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(parse(self._client().get_json(API_URL)))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = RemoteOKSource()
