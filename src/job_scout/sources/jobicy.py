"""Jobicy public JSON API (https://jobicy.com/api/v2/remote-jobs): remote jobs only.

Each of the profile's search terms is sent as the API's ``tag`` keyword (at most
``MAX_SEARCH_TERMS`` requests per run). The API matches loosely, so results are
kept only when their title or industry mentions a search term. If nothing
matches, we fall back to the newest postings. Optional knobs: ``options.geo`` is
passed to the API; ``options.tag`` replaces the per-term search with one request.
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
    SalaryPeriod,
    SourceHealth,
)
from job_scout.normalize import (
    html_to_text,
    infer_contract_type,
    infer_country,
    infer_remote_type,
    matches_search_terms,
    parse_datetime,
)
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://jobicy.com/api/v2/remote-jobs"
MAX_COUNT = 50  # page size we ask for per request
MAX_SEARCH_TERMS = 3  # one request per search term; the API asks for light use
_PERIODS: dict[str, SalaryPeriod] = {
    "yearly": SalaryPeriod.YEAR,
    "monthly": SalaryPeriod.MONTH,
    "daily": SalaryPeriod.DAY,
    "hourly": SalaryPeriod.HOUR,
}


def _contract(job_types: list[str]) -> ContractType:
    """Map Jobicy's ``jobType`` labels (e.g. "Full-Time") to a contract type."""
    return infer_contract_type(" ".join(job_types))


def _salary(item: dict[str, Any]) -> dict[str, Any]:
    """Salary fields when the posting states them; empty dict otherwise."""
    period = _PERIODS.get(str(item.get("salaryPeriod") or "").lower())
    minimum, maximum = item.get("salaryMin"), item.get("salaryMax")
    if period is None or (minimum is None and maximum is None):
        return {}
    return {
        "salary_min": minimum,
        "salary_max": maximum if maximum is not None else minimum,
        "salary_currency": item.get("salaryCurrency"),
        "salary_period": period,
    }


def _to_job(item: dict[str, Any]) -> Job:
    """Build one job from a raw entry; raises on malformed data."""
    title = str(item["jobTitle"])
    geo = str(item.get("jobGeo") or "")
    description = html_to_text(str(item.get("jobDescription") or item.get("jobExcerpt") or ""))
    remote = infer_remote_type(title, geo, description)
    if remote is RemoteType.UNKNOWN:
        remote = RemoteType.REMOTE  # the whole feed is remote work
    return Job(
        title=title,
        company=str(item.get("companyName") or "Unknown company"),
        location=geo,
        remote_type=remote,
        country=infer_country(geo),
        description=description,
        url=str(item["url"]),
        source="jobicy",
        source_job_id=str(item["id"]),
        posted_at=parse_datetime(item.get("pubDate")),
        contract_type=_contract(list(item.get("jobType") or [])),
        tags=[str(t) for t in item.get("jobIndustry") or []],
        **_salary(item),
    )


def parse(payload: dict[str, Any]) -> list[Job]:
    """Turn the raw payload into jobs (pure function, tested on fixtures)."""
    raw = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    jobs: list[Job] = []
    for item in raw:
        try:
            jobs.append(_to_job(item))
        except (AttributeError, KeyError, TypeError, ValueError) as exc:  # pydantic: ValueError
            logger.debug("skipping malformed item error=%s", type(exc).__name__)
    return jobs


class JobicySource:
    """Jobicy public API (remote jobs worldwide)"""

    name = "jobicy"
    description = "Jobicy public JSON API (remote jobs worldwide)"
    enabled_by_default = True
    disabled_reason: str | None = None

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def _client(self) -> HttpClient:
        if self._http is None:
            self._http = HttpClient(self.name, min_interval_s=1.0)
        return self._http

    def _request(self, count: int, options: dict[str, Any], tag: str | None = None) -> list[Job]:
        params: dict[str, str | int] = {"count": count}
        geo = options.get("geo")
        if isinstance(geo, str) and geo:
            params["geo"] = geo
        if tag:
            params["tag"] = tag
        return parse(self._client().get_json(API_URL, params=params))

    def _search(self, terms: list[str], options: dict[str, Any]) -> list[Job]:
        """One keyword request per search term; keep only jobs that mention a term."""
        found: dict[str, Job] = {}
        for term in terms[:MAX_SEARCH_TERMS]:
            for job in self._request(MAX_COUNT, options, tag=term):
                if matches_search_terms(f"{job.title} {' '.join(job.tags)}", terms):
                    found.setdefault(job.job_id, job)
        return list(found.values())

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` remote jobs matching the profile's search terms."""
        cfg = profile.source_config(self.name)
        want = min(limit, cfg.max_results)
        tag = cfg.options.get("tag")
        if isinstance(tag, str) and tag:
            return self._request(min(want, MAX_COUNT), cfg.options, tag=tag)[:want]
        jobs = self._search(profile.search_terms_for(self.name), cfg.options)
        if not jobs:  # nothing matched: fall back to the newest postings
            jobs = self._request(min(want, MAX_COUNT), cfg.options)
        return jobs[:want]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(self._request(1, {}))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = JobicySource()
