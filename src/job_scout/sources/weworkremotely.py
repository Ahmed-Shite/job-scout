"""We Work Remotely RSS (WP8)."""

from __future__ import annotations

from job_scout.interfaces import Job, Profile, SourceHealth
from job_scout.sources._http import HttpClient


def parse(xml_text: str) -> list[Job]:
    """Turn the raw payload into jobs (pure function, tested on fixtures)."""
    raise NotImplementedError


class WeWorkRemotelySource:
    """We Work Remotely RSS feed"""

    name = "weworkremotely"
    description = "We Work Remotely RSS feed"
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


SOURCE = WeWorkRemotelySource()
