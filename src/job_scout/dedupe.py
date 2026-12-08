"""In-batch and cross-run de-duplication (WP1)."""

from __future__ import annotations

from collections.abc import Sequence

from job_scout.interfaces import Job, Storage

FUZZY_TITLE_THRESHOLD: float = 0.92


def dedupe_batch(jobs: Sequence[Job]) -> list[Job]:
    """Remove duplicates within one batch (by id, fuzzy key, then title similarity)."""
    raise NotImplementedError


def drop_seen(jobs: Sequence[Job], storage: Storage) -> list[Job]:
    """Drop jobs already marked seen in ``storage`` (by id or fuzzy key)."""
    raise NotImplementedError


def dedupe(jobs: Sequence[Job], storage: Storage | None) -> list[Job]:
    """Batch de-duplication, then ``drop_seen`` when ``storage`` is given."""
    raise NotImplementedError
