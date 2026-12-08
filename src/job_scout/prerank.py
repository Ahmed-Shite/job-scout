"""Cheap keyword and skill overlap pre-rank (WP1)."""

from __future__ import annotations

from collections.abc import Sequence

from job_scout.interfaces import Job, PrerankedJob, Profile


def prerank_score(job: Job, profile: Profile) -> float:
    """Relevance of ``job`` to ``profile`` in [0, 1]."""
    raise NotImplementedError


def prerank(
    jobs: Sequence[Job], profile: Profile, top_k: int
) -> tuple[list[PrerankedJob], list[Job]]:
    """Return the top ``top_k`` jobs by pre-rank score, and the jobs that were cut."""
    raise NotImplementedError
