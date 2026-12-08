"""Orchestrates one ``job-scout run`` (WP9a)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from job_scout.interfaces import LLMProvider, LoadedProfile, RunStats, Settings, Source, Storage
from job_scout.llm.cache import ScoreCache


def run_pipeline(
    loaded: LoadedProfile,
    settings: Settings,
    *,
    dry_run: bool = False,
    source_names: Sequence[str] | None = None,
    limit: int | None = None,
    sources: Sequence[Source] | None = None,
    provider: LLMProvider | None = None,
    storage: Storage | None = None,
    cache: ScoreCache | None = None,
    send: bool = True,
    now: datetime | None = None,
) -> RunStats:
    """Run fetch, normalize, dedupe, filter, pre-rank, score, digest and notify."""
    raise NotImplementedError
