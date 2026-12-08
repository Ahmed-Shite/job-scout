"""LinkedIn, Indeed, Glassdoor, Google Jobs via python-jobspy, an optional extra (WP4)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from job_scout.interfaces import Job, Profile, SourceHealth
from job_scout.sources._http import HttpClient


def rows_to_jobs(rows: Iterable[Mapping[str, Any]]) -> list[Job]:
    """Convert jobspy result rows into jobs (pure function, tested on fixtures)."""
    raise NotImplementedError


class JobSpySource:
    """LinkedIn, Indeed, Glassdoor and Google Jobs via python-jobspy"""

    name = "jobspy"
    description = "LinkedIn, Indeed, Glassdoor and Google Jobs via python-jobspy"
    enabled_by_default = True
    disabled_reason: str | None = None

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` jobs matching the profile."""
        raise NotImplementedError

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        raise NotImplementedError


SOURCE = JobSpySource()
