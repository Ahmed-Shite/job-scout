"""Hard, rule-based job filter with no AI (WP1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from job_scout.interfaces import FilteredOut, Job, Profile


def check_job(job: Job, profile: Profile, now: datetime) -> str | None:
    """Return the reject reason for ``job``, or None if it passes every rule."""
    raise NotImplementedError


def apply_hard_filters(
    jobs: Sequence[Job], profile: Profile, *, now: datetime | None = None
) -> tuple[list[Job], list[FilteredOut]]:
    """Split jobs into kept and rejected (with reasons)."""
    raise NotImplementedError
