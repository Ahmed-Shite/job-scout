"""Remotive public JSON API (WP8).

Terms (from the API's own notice): link back to the Remotive posting, mention
Remotive as the source, and fetch no more than about four times a day. Jobs
are published with a 24-hour delay.

Because of the request limit, ``fetch`` makes ONE request per run.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SourceHealth,
)
from job_scout.normalize import (
    html_to_text,
    infer_country,
    matches_search_terms,
    parse_datetime,
    parse_salary,
)
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://remotive.com/api/remote-jobs"
SOURCE_NAME = "remotive"


def _contract(value: object) -> ContractType:
    """Map Remotive's job_type (e.g. ``full_time``) to ContractType, else UNKNOWN."""
    try:
        return ContractType(str(value).strip().lower())
    except ValueError:
        return ContractType.UNKNOWN


def _to_job(item: dict[str, Any]) -> Job:
    """Build one Job from a raw Remotive item; raises on malformed data."""
    location = str(item.get("candidate_required_location") or "")
    salary = parse_salary(str(item.get("salary") or ""))
    raw_tags = item.get("tags")
    tags = [str(tag) for tag in raw_tags] if isinstance(raw_tags, list) else []
    return Job(
        title=item["title"],
        company=str(item.get("company_name") or "").strip() or "Unknown company",
        location=location,
        remote_type=RemoteType.REMOTE,  # Remotive only lists remote work
        country=infer_country(location),
        description=html_to_text(str(item.get("description") or "")),
        url=item["url"],
        source=SOURCE_NAME,
        source_job_id=str(item["id"]) if item.get("id") is not None else None,
        posted_at=parse_datetime(item.get("publication_date")),
        salary_min=salary.min,
        salary_max=salary.max,
        salary_currency=salary.currency,
        salary_period=salary.period,
        contract_type=_contract(item.get("job_type")),
        tags=tags,
    )


def _searchable(job: Job) -> str:
    """Title and tags: the text search terms are matched against."""
    return f"{job.title} {' '.join(job.tags)}"


def parse(payload: dict[str, Any]) -> list[Job]:
    """Turn the raw payload into jobs (pure function, tested on fixtures)."""
    raw_jobs = payload.get("jobs") if isinstance(payload, dict) else None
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


class RemotiveSource:
    """Remotive public JSON API (remote jobs)"""

    name = SOURCE_NAME
    description = "Remotive public JSON API (remote jobs)"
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
        """Fetch the list ONCE and keep jobs matching the profile's search terms.

        Remotive asks for at most about four requests a day, so a run makes
        exactly one request (never one per search term) and filters locally.
        """
        category = profile.source_config(self.name).options.get("category")
        params: dict[str, str | int] = {}
        if isinstance(category, str) and category:
            params["category"] = category
        payload = self._client().get_json(API_URL, params=params or None)
        terms = profile.search_terms_for(self.name)
        matched = [job for job in parse(payload) if matches_search_terms(_searchable(job), terms)]
        return matched[:limit]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            payload = self._client().get_json(API_URL, params={"search": "python", "limit": 1})
            count = len(parse(payload))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = RemotiveSource()
