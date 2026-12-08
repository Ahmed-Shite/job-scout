"""LinkedIn, Indeed, Glassdoor, Google Jobs via python-jobspy, an optional extra (WP4)."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime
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
from job_scout.normalize import parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

HINT = "uv sync --extra jobspy"
DEFAULT_SITES = ["indeed", "linkedin", "google"]
# ISO code -> Indeed country name; other countries need the `country_indeed` option.
_COUNTRIES = {"FR": "france", "MA": "morocco", "US": "usa", "GB": "uk", "DE": "germany"}
_COUNTRIES |= {"ES": "spain", "IT": "italy", "NL": "netherlands", "BE": "belgium", "CA": "canada"}
_COUNTRIES |= {"CH": "switzerland", "IE": "ireland", "PT": "portugal", "EG": "egypt", "IN": "india"}
_PERIODS = {"yearly": SalaryPeriod.YEAR, "monthly": SalaryPeriod.MONTH}
_PERIODS |= {"daily": SalaryPeriod.DAY, "hourly": SalaryPeriod.HOUR}
_CONTRACTS = {"fulltime": ContractType.FULL_TIME, "parttime": ContractType.PART_TIME}
_CONTRACTS |= {"contract": ContractType.CONTRACT, "internship": ContractType.INTERNSHIP}
_CONTRACTS |= {"temporary": ContractType.TEMPORARY}


def _clean(value: object) -> Any:
    """Return None for None/NaN/NaT/pandas NA/blank strings, else the value."""
    try:
        if value is None or value != value:
            return None
    except (TypeError, ValueError):  # pandas NA refuses a truth test
        return None
    return (value.strip() or None) if isinstance(value, str) else value


def _number(value: object) -> float | None:
    number = _clean(value)
    if isinstance(number, bool) or not isinstance(number, int | float):
        return None
    return float(number) if math.isfinite(number) and number >= 0 else None


def _posted_at(value: object) -> datetime | None:
    posted = _clean(value)
    if isinstance(posted, date) and not isinstance(posted, datetime):
        return datetime(posted.year, posted.month, posted.day, tzinfo=UTC)
    return parse_datetime(posted) if isinstance(posted, str | datetime) else None


def rows_to_jobs(rows: Iterable[Mapping[str, Any]]) -> list[Job]:
    """Convert jobspy result rows into jobs (pure function, tested on fixtures)."""
    jobs: list[Job] = []
    for row in rows:
        title = _clean(row.get("title"))
        url = _clean(row.get("job_url")) or _clean(row.get("job_url_direct"))
        if not title or not url:
            continue
        low, high = _number(row.get("min_amount")), _number(row.get("max_amount"))
        site = _clean(row.get("site"))
        remote = _clean(row.get("is_remote")) is True
        try:
            jobs.append(
                Job(
                    title=title,
                    company=_clean(row.get("company")) or "Unknown company",
                    location=_clean(row.get("location")) or "",
                    remote_type=RemoteType.REMOTE if remote else RemoteType.UNKNOWN,
                    description=_clean(row.get("description")) or "",
                    url=url,
                    apply_url=_clean(row.get("job_url_direct")),
                    source="jobspy",
                    source_job_id=str(_clean(row.get("id")) or "") or None,
                    posted_at=_posted_at(row.get("date_posted")),
                    salary_min=low,
                    salary_max=high,
                    salary_currency=_clean(row.get("currency")) if low or high else None,
                    salary_period=_PERIODS.get(str(_clean(row.get("interval"))).lower()),
                    contract_type=_CONTRACTS.get(
                        str(_clean(row.get("job_type"))).lower(), ContractType.UNKNOWN
                    ),
                    tags=[str(site)] if site else [],
                )
            )
        except (TypeError, ValueError) as exc:  # pydantic errors are ValueErrors
            logger.debug("skipping malformed jobspy row error=%s", type(exc).__name__)
    return jobs


def _load_scrape() -> Callable[..., Any] | None:
    """Import jobspy lazily; None when the optional extra is not installed."""
    try:
        from jobspy import scrape_jobs
    except ImportError:
        return None
    scrape: Callable[..., Any] = scrape_jobs
    return scrape


def _scrape_site(scrape: Callable[..., Any], site: str, term: str, **kwargs: Any) -> list[Job]:
    """Scrape one site for one term; a failing site is logged and yields nothing."""
    where = f" in {kwargs['location']}" if kwargs.get("location") else ""
    try:
        frame = scrape(
            site_name=[site],
            search_term=term,
            google_search_term=f"{term} jobs{where}",
            verbose=0,
            **kwargs,
        )
    except Exception as exc:  # one blocked site must not lose the others
        logger.warning("jobspy site failed site=%s error=%s: %s", site, type(exc).__name__, exc)
        return []
    for failed, error in (getattr(frame, "attrs", None) or {}).get("errors", {}).items():
        logger.warning("jobspy site error site=%s error=%s", failed, error)
    return rows_to_jobs(frame.to_dict("records"))


class JobSpySource:
    """LinkedIn, Indeed, Glassdoor and Google Jobs via python-jobspy"""

    name = "jobspy"
    description = "LinkedIn, Indeed, Glassdoor and Google Jobs via python-jobspy"
    enabled_by_default = False
    disabled_reason: str | None = (
        f"optional extra: run `{HINT}`, then set `enabled: true` in your profile"
    )

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` jobs matching the profile, one scrape per site and term."""
        scrape = _load_scrape()
        if scrape is None:
            logger.warning("jobspy is not installed; install with `%s`", HINT)
            return []
        cfg = profile.source_config(self.name)
        sites = cfg.options.get("sites", DEFAULT_SITES)
        sites = [s.lower() for s in sites] if isinstance(sites, list) else DEFAULT_SITES
        hours = cfg.options.get("hours_old")
        hours = hours if isinstance(hours, int) else profile.max_job_age_days * 24
        extra: dict[str, Any] = {"location": cfg.location, "hours_old": hours}
        country = cfg.options.get("country_indeed") or _COUNTRIES.get(
            profile.country_for(self.name) or ""
        )
        if country:
            extra["country_indeed"] = str(country)
        terms = profile.search_terms_for(self.name)
        wanted = max(5, -(-limit // max(1, len(sites) * len(terms))))
        jobs: dict[str, Job] = {}
        for term in terms:
            for site in sites:
                for job in _scrape_site(scrape, site, term, results_wanted=wanted, **extra):
                    jobs.setdefault(job.url, job)
        return list(jobs.values())[:limit]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        scrape = _load_scrape()
        if scrape is None:
            msg = f"needs extra: {HINT}"
            return SourceHealth(name=self.name, status=HealthStatus.DISABLED, message=msg)
        start = time.monotonic()
        try:
            frame = scrape(
                site_name=["indeed"], search_term="developer", results_wanted=2, verbose=0
            )
            count = len(rows_to_jobs(frame.to_dict("records")))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = JobSpySource()
