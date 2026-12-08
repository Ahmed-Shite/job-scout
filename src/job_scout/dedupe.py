"""In-batch and cross-run de-duplication (WP1)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from difflib import SequenceMatcher

from job_scout.interfaces import Job, Storage, utcnow

logger = logging.getLogger(__name__)

FUZZY_TITLE_THRESHOLD: float = 0.92
#: Cross-run fuzzy matching only looks at jobs first seen this recently (URL ids: no limit).
FUZZY_LOOKBACK_DAYS: int = 30


def _collapse(jobs: Sequence[Job], key: Callable[[Job], str]) -> list[Job]:
    """Group by ``key``; keep the longest description, at the first appearance's position."""
    kept: dict[str, Job] = {}
    for job in jobs:
        k = key(job)
        current = kept.get(k)
        if current is None or len(job.description) > len(current.description):
            kept[k] = job
    return list(kept.values())


def _identity_key(job: Job) -> str:
    """Fuzzy key, or the unique job id when the company is unknown (never merged)."""
    return job.fuzzy_key() if job.has_fuzzy_identity() else job.job_id


def _is_similar(title: str, others: Sequence[str]) -> bool:
    return any(SequenceMatcher(None, title, o).ratio() >= FUZZY_TITLE_THRESHOLD for o in others)


def _drop_similar_titles(jobs: Sequence[Job]) -> list[Job]:
    """Drop later jobs whose title nearly equals a kept job's in the same company and city."""
    kept: list[Job] = []
    titles_by_place: dict[tuple[str, str], list[str]] = {}
    for job in jobs:
        if not job.has_fuzzy_identity():
            kept.append(job)
            continue
        company, title, city = job.fuzzy_key().split("|")
        known = titles_by_place.setdefault((company, city), [])
        if _is_similar(title, known):
            continue
        known.append(title)
        kept.append(job)
    return kept


def dedupe_batch(jobs: Sequence[Job]) -> list[Job]:
    """Remove duplicates within one batch (by id, fuzzy key, then title similarity)."""
    by_id = _collapse(jobs, lambda j: j.job_id)
    by_key = _collapse(by_id, _identity_key)
    result = _drop_similar_titles(by_key)
    logger.debug(
        "dedupe batch in=%d by_id=%d by_key=%d out=%d",
        len(jobs),
        len(by_id),
        len(by_key),
        len(result),
    )
    return result


def drop_seen(jobs: Sequence[Job], storage: Storage, *, now: datetime | None = None) -> list[Job]:
    """Drop jobs already marked seen in ``storage``.

    By id without limit; by fuzzy key only against jobs first seen in the last
    ``FUZZY_LOOKBACK_DAYS`` days, and never for jobs with an unknown company.
    """
    if not jobs:
        return []
    seen_ids = storage.seen_job_ids(job.job_id for job in jobs)
    since = (now or utcnow()) - timedelta(days=FUZZY_LOOKBACK_DAYS)
    seen_keys = storage.seen_fuzzy_keys(
        (job.fuzzy_key() for job in jobs if job.has_fuzzy_identity()), since
    )
    result = [
        j
        for j in jobs
        if j.job_id not in seen_ids and not (j.has_fuzzy_identity() and j.fuzzy_key() in seen_keys)
    ]
    logger.debug("dedupe drop_seen in=%d out=%d", len(jobs), len(result))
    return result


def dedupe(jobs: Sequence[Job], storage: Storage | None) -> list[Job]:
    """Batch de-duplication, then ``drop_seen`` when ``storage`` is given."""
    unique = dedupe_batch(jobs)
    return unique if storage is None else drop_seen(unique, storage)
