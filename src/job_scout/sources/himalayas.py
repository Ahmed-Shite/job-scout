"""Himalayas public JSON API (https://himalayas.app/jobs/api): remote jobs only.

Each of the profile's search terms is sent to the keyword search endpoint
(``/jobs/api/search``): one request per term, first page only (the site's
robots.txt disallows paged ``/jobs`` URLs), at most ``MAX_SEARCH_TERMS`` per run.
With ``remote_from`` set, the search asks only for jobs open to that country. If
the search fails or finds nothing, we fall back to the newest postings.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from job_scout.interfaces import (
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SalaryPeriod,
    SourceError,
    SourceHealth,
)
from job_scout.normalize import (
    html_to_text,
    infer_contract_type,
    infer_country,
    parse_datetime,
)
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://himalayas.app/jobs/api"
SEARCH_URL = "https://himalayas.app/jobs/api/search"
PAGE_SIZE = 20
MAX_PAGES = 3
MAX_SEARCH_TERMS = 8  # one search request per term
_PERIODS: dict[str, SalaryPeriod] = {
    "annual": SalaryPeriod.YEAR,
    "monthly": SalaryPeriod.MONTH,
    "daily": SalaryPeriod.DAY,
    "hourly": SalaryPeriod.HOUR,
}


def _salary(item: dict[str, Any]) -> dict[str, Any]:
    """Salary fields when the posting states them; empty dict otherwise."""
    period = _PERIODS.get(str(item.get("salaryPeriod") or "").lower())
    minimum, maximum = item.get("minSalary"), item.get("maxSalary")
    if period is None or (minimum is None and maximum is None):
        return {}
    return {
        "salary_min": minimum,
        "salary_max": maximum if maximum is not None else minimum,
        "salary_currency": item.get("currency"),
        "salary_period": period,
    }


def _to_job(item: dict[str, Any]) -> Job:
    """Build one job from a raw entry; raises on malformed data."""
    restrictions = [str(r) for r in item.get("locationRestrictions") or []]
    location = ", ".join(restrictions)
    description = html_to_text(str(item.get("description") or item.get("excerpt") or ""))
    return Job(
        title=str(item["title"]),
        company=str(item.get("companyName") or "Unknown company"),
        location=location,
        remote_type=RemoteType.REMOTE,  # the whole board is remote work
        country=infer_country(restrictions[0]) if len(restrictions) == 1 else None,
        description=description,
        url=str(item["guid"]),  # the posting page; applicationLink carries tracking params
        apply_url=item.get("applicationLink"),
        source="himalayas",
        posted_at=parse_datetime(item.get("pubDate")),
        contract_type=infer_contract_type(str(item.get("employmentType") or "")),
        tags=[str(c) for c in item.get("categories") or []][:20],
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


class HimalayasSource:
    """Himalayas public API (remote jobs worldwide)"""

    name = "himalayas"
    description = "Himalayas public JSON API (remote jobs worldwide)"
    enabled_by_default = True
    disabled_reason: str | None = None

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def _client(self) -> HttpClient:
        if self._http is None:
            self._http = HttpClient(self.name, min_interval_s=1.0)
        return self._http

    def _page(self, offset: int, limit: int) -> list[Job]:
        params: dict[str, str | int] = {"limit": limit, "offset": offset}
        return parse(self._client().get_json(API_URL, params=params))

    def _search(self, profile: Profile) -> list[Job]:
        """One keyword search per term; deduplicated. Empty when the search fails."""
        found: dict[str, Job] = {}
        try:
            for term in profile.search_terms_for(self.name)[:MAX_SEARCH_TERMS]:
                params: dict[str, str | int] = {"q": term}
                if profile.remote_from:
                    params["country"] = profile.remote_from
                for job in parse(self._client().get_json(SEARCH_URL, params=params)):
                    found.setdefault(job.job_id, job)
        except SourceError as exc:
            logger.warning("search_failed source=%s error=%s", self.name, exc)
        return list(found.values())

    def _browse(self, want: int) -> list[Job]:
        """The newest postings, with no keyword (fallback when search finds nothing)."""
        jobs: list[Job] = []
        for page in range(MAX_PAGES):
            if len(jobs) >= want:
                break
            batch = self._page(page * PAGE_SIZE, PAGE_SIZE)
            if not batch:
                break
            jobs.extend(batch)
        return jobs

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` remote jobs matching the profile's search terms."""
        want = min(limit, profile.source_config(self.name).max_results)
        jobs = self._search(profile) or self._browse(want)
        return jobs[:want]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(self._page(0, 1))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = HimalayasSource()
