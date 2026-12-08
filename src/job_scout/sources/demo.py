"""Offline source reading the bundled sample jobs (WP-S0).

All postings in ``data/demo_jobs.json`` are fictional. Each carries every field
already, so no inference from ``normalize`` is needed. ``days_ago`` is turned
into ``posted_at`` relative to "now" so the samples never age out.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import timedelta
from importlib import resources
from typing import Any

from job_scout.interfaces import HealthStatus, Job, Profile, SourceHealth, utcnow
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

SOURCE_NAME = "demo"
DATA_FILE = "demo_jobs.json"
_JOB_FIELDS = (
    "title",
    "company",
    "location",
    "country",
    "remote_type",
    "seniority",
    "contract_type",
    "language",
    "description",
    "url",
    "source_job_id",
    "salary_min",
    "salary_max",
    "salary_currency",
    "salary_period",
    "tags",
)


def _load_payload() -> list[dict[str, Any]]:
    """Read the bundled JSON file."""
    text = resources.files("job_scout").joinpath("data", DATA_FILE).read_text(encoding="utf-8")
    payload = json.loads(text)
    return payload if isinstance(payload, list) else []


def parse(payload: list[dict[str, Any]]) -> list[Job]:
    """Turn the raw payload into jobs (pure function, tested on fixtures)."""
    now = utcnow()
    jobs: list[Job] = []
    for item in payload:
        try:
            fields = {key: item[key] for key in _JOB_FIELDS if key in item}
            posted_at = now - timedelta(days=float(item.get("days_ago", 0)))
            jobs.append(Job(**fields, source=SOURCE_NAME, posted_at=posted_at, fetched_at=now))
        except (KeyError, TypeError, ValueError) as exc:  # pydantic errors are ValueErrors
            logger.debug("skipping malformed demo item error=%s", type(exc).__name__)
    return jobs


class DemoSource:
    """Offline sample jobs bundled with job-scout (demos and tests)"""

    name = SOURCE_NAME
    description = "Offline sample jobs bundled with job-scout (demos and tests)"
    enabled_by_default = False
    disabled_reason: str | None = "Offline sample data for demos and tests"

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Return at most ``limit`` sample jobs, newest first (the pipeline filters them)."""
        jobs = sorted(
            parse(_load_payload()), key=lambda j: j.posted_at or j.fetched_at, reverse=True
        )
        return jobs[:limit]

    def health_check(self) -> SourceHealth:
        """Check the bundled data parses; fully offline, never raises."""
        start = time.monotonic()
        try:
            count = len(parse(_load_payload()))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(
            name=self.name,
            status=status,
            message="bundled sample data (offline)",
            latency_ms=latency,
            sample_count=count,
        )


SOURCE = DemoSource()
