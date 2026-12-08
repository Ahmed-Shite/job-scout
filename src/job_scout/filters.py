"""Hard, rule-based job filter with no AI (WP1).

Principle: unknown data never excludes a job.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from job_scout.interfaces import ContractType, FilteredOut, Job, Profile, RemoteType, utcnow
from job_scout.normalize import is_remote_job, remote_regions

logger = logging.getLogger(__name__)

_Rule = Callable[[Job, Profile, datetime], str | None]


def _whole_word(keyword: str, text: str) -> bool:
    pattern = rf"(?<!\w){re.escape(keyword.casefold())}(?!\w)"
    return re.search(pattern, text.casefold()) is not None


def _excluded_company(job: Job, profile: Profile, now: datetime) -> str | None:
    company = job.company.casefold()
    for entry in profile.exclude.companies:
        if entry.strip() and entry.strip().casefold() in company:
            return f"excluded company: {entry}"
    return None


def _excluded_keyword(job: Job, profile: Profile, now: datetime) -> str | None:
    text = f"{job.title}\n{job.description}"
    for keyword in profile.exclude.keywords:
        if keyword.strip() and _whole_word(keyword.strip(), text):
            return f"excluded keyword: {keyword}"
    return None


def _too_old(job: Job, profile: Profile, now: datetime) -> str | None:
    if job.posted_at is None:
        return None
    age_days = (now - job.posted_at).days
    if age_days > profile.max_job_age_days:
        return f"too old: {age_days} days > {profile.max_job_age_days}"
    return None


def _remote_type(job: Job, profile: Profile, now: datetime) -> str | None:
    if job.remote_type == RemoteType.UNKNOWN or not profile.remote_types:
        return None
    if job.remote_type not in profile.remote_types:
        return f"remote type {job.remote_type.value} not wanted"
    return None


def _country(job: Job, profile: Profile, now: datetime) -> str | None:
    if profile.remote_from is not None and is_remote_job(job):
        return None  # remote jobs are judged by _remote_eligibility, not by one country
    if profile.countries and job.country is not None and job.country not in profile.countries:
        return f"country {job.country} not in profile"
    return None


def _remote_eligibility(job: Job, profile: Profile, now: datetime) -> str | None:
    """Drop a remote job whose ad limits it to places the person cannot work from.

    Only active when ``profile.remote_from`` is set. The job stays when it is worldwide,
    names ``remote_from`` (or a country in ``profile.countries``), or sits in a region that
    contains one of them. Nothing known, or a country the region table cannot place, keeps it.
    With ``profile.strict_remote`` only ``remote_from`` counts, so a job open only to a place
    in ``countries`` (relocation or local work rights) is dropped too.
    """
    home = profile.remote_from
    if home is None or not is_remote_job(job):
        return None
    eligibility = remote_regions(job.location, job.description)
    places = [home] if profile.strict_remote else [home, *profile.countries]
    verdicts = [eligibility.allows(code) for code in dict.fromkeys(places)]
    if any(verdict is not False for verdict in verdicts):
        return None
    return f"remote but limited to {eligibility.describe()}; you work from {home}"


def _location(job: Job, profile: Profile, now: datetime) -> str | None:
    if job.remote_type not in (RemoteType.ONSITE, RemoteType.HYBRID):
        return None
    if not profile.locations or not job.location:
        return None
    where = job.location.casefold()
    if any(entry.strip().casefold() in where for entry in profile.locations if entry.strip()):
        return None
    return f"location {job.location} not in profile"


def _language(job: Job, profile: Profile, now: datetime) -> str | None:
    if profile.languages and job.language is not None and job.language not in profile.languages:
        return f"language {job.language} not in profile"
    return None


def _contract(job: Job, profile: Profile, now: datetime) -> str | None:
    wanted = profile.contract_types
    if wanted and job.contract_type != ContractType.UNKNOWN and job.contract_type not in wanted:
        return f"contract {job.contract_type.value} not wanted"
    return None


def _salary(job: Job, profile: Profile, now: datetime) -> str | None:
    required = profile.min_salary
    if required is None:
        return None
    if job.salary_currency != required.currency or job.salary_period != required.period:
        return None
    offered = job.salary_max if job.salary_max is not None else job.salary_min
    if offered is not None and offered < required.amount:
        return "salary below minimum"
    return None


_RULES: tuple[_Rule, ...] = (
    _excluded_company,
    _excluded_keyword,
    _too_old,
    _remote_type,
    _country,
    _remote_eligibility,
    _location,
    _language,
    _contract,
    _salary,
)


def check_job(job: Job, profile: Profile, now: datetime) -> str | None:
    """Return the reject reason for ``job``, or None if it passes every rule."""
    aware_now = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    for rule in _RULES:
        reason = rule(job, profile, aware_now)
        if reason is not None:
            return reason
    return None


def apply_hard_filters(
    jobs: Sequence[Job], profile: Profile, *, now: datetime | None = None
) -> tuple[list[Job], list[FilteredOut]]:
    """Split jobs into kept and rejected (with reasons)."""
    moment = now if now is not None else utcnow()
    kept: list[Job] = []
    rejected: list[FilteredOut] = []
    for job in jobs:
        reason = check_job(job, profile, moment)
        if reason is None:
            kept.append(job)
        else:
            rejected.append(FilteredOut(job=job, reason=reason))
    logger.debug("hard filter kept=%d rejected=%d", len(kept), len(rejected))
    return kept, rejected
