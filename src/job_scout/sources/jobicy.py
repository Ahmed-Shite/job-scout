"""Jobicy public JSON API (https://jobicy.com/api/v2/remote-jobs): remote jobs only.

The feed has little server-side search, so we fetch the newest postings and let
the pipeline's filters do the rest. Optional knobs: ``options.geo`` and
``options.tag`` are passed straight to the API when set.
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
    parse_datetime,
)
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

API_URL = "https://jobicy.com/api/v2/remote-jobs"
MAX_COUNT = 50  # page size we ask for per request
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

    def _request(self, count: int, options: dict[str, Any]) -> list[Job]:
        params: dict[str, str | int] = {"count": count}
        for key in ("geo", "tag"):
            value = options.get(key)
            if isinstance(value, str) and value:
                params[key] = value
        return parse(self._client().get_json(API_URL, params=params))

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` recent remote jobs (one request per run)."""
        cfg = profile.source_config(self.name)
        want = min(limit, cfg.max_results)
        return self._request(min(want, MAX_COUNT), cfg.options)[:want]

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
