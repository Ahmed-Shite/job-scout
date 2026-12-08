"""Cheap keyword and skill overlap pre-rank (WP1)."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from job_scout.interfaces import Job, PrerankedJob, Profile, normalize_key_text

logger = logging.getLogger(__name__)

_WEIGHT_TITLE = 0.40
_WEIGHT_MUST = 0.45
_WEIGHT_NICE = 0.15


def _title_component(job_title: str, targets: Sequence[str]) -> float:
    job_tokens = set(normalize_key_text(job_title).split())
    best = 0.0
    for target in targets:
        tokens = set(normalize_key_text(target).split())
        if tokens:
            best = max(best, len(tokens & job_tokens) / len(tokens))
    return best


def _skill_component(haystack: str, skills: Sequence[str]) -> float | None:
    """Share of ``skills`` found in ``haystack``; None when there are no usable skills."""
    phrases = [p for p in (normalize_key_text(s) for s in skills) if p]
    if not phrases:
        return None
    return sum(1 for phrase in phrases if f" {phrase} " in haystack) / len(phrases)


def prerank_score(job: Job, profile: Profile) -> float:
    """Relevance of ``job`` to ``profile`` in [0, 1]."""
    haystack = f" {normalize_key_text(job.title)} {normalize_key_text(job.description)} "
    parts: list[tuple[float, float]] = [
        (_WEIGHT_TITLE, _title_component(job.title, profile.target_titles))
    ]
    for weight, skills in (
        (_WEIGHT_MUST, profile.skills.must_have),
        (_WEIGHT_NICE, profile.skills.nice_to_have),
    ):
        component = _skill_component(haystack, skills)
        if component is not None:
            parts.append((weight, component))
    total_weight = sum(weight for weight, _ in parts)
    score = sum(weight * value for weight, value in parts) / total_weight
    return round(min(max(score, 0.0), 1.0), 4)


def _sort_key(item: tuple[float, Job]) -> tuple[float, bool, float, str]:
    score, job = item
    posted = job.posted_at
    return (-score, posted is None, -posted.timestamp() if posted else 0.0, job.job_id)


def prerank(
    jobs: Sequence[Job], profile: Profile, top_k: int
) -> tuple[list[PrerankedJob], list[Job]]:
    """Return the top ``top_k`` jobs by pre-rank score, and the jobs that were cut."""
    scored = sorted(((prerank_score(job, profile), job) for job in jobs), key=_sort_key)
    cutoff = max(top_k, 0)
    kept = [PrerankedJob(job=job, prerank_score=score) for score, job in scored[:cutoff]]
    cut = [job for _, job in scored[cutoff:]]
    logger.debug("prerank kept=%d cut=%d", len(kept), len(cut))
    return kept, cut
