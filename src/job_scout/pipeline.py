"""Orchestrates one ``job-scout run`` (WP9a).

``run_pipeline`` is the only place that knows the order of the stages
(ARCHITECTURE.md section 3). Stages never call each other.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime

from job_scout import dedupe as dedupe_mod
from job_scout import filters, normalize, prerank
from job_scout.interfaces import (
    ConfigError,
    Job,
    JobScoutError,
    LLMProvider,
    LoadedProfile,
    PrerankedJob,
    RunStats,
    ScoredJob,
    SeenOutcome,
    Settings,
    Source,
    Storage,
    utcnow,
)
from job_scout.llm import get_provider
from job_scout.llm.cache import ScoreCache
from job_scout.llm.cost import UsageTracker
from job_scout.llm.mock_provider import MockProvider
from job_scout.logging_setup import register_settings_secrets, suppress_litellm_noise
from job_scout.notify import send_notifications
from job_scout.report import render_digest, render_email_html, select_entries, write_digest
from job_scout.scoring import Scorer
from job_scout.sources import registry
from job_scout.storage import SQLiteStorage

logger = logging.getLogger(__name__)


@dataclass
class PipelineResult:
    """Everything a run produced: the stats, the digest entries and the usage line."""

    stats: RunStats
    entries: list[ScoredJob]
    usage_line: str


@dataclass
class _Context:
    """Shared state of one run, passed to every stage."""

    loaded: LoadedProfile
    storage: Storage
    cache: ScoreCache | None
    provider: LLMProvider
    tracker: UsageTracker
    stats: RunStats
    persist: bool
    now: datetime

    def mark(self, job: Job, outcome: SeenOutcome, reason: str | None = None) -> None:
        """Mark a job as seen (no-op in a dry run)."""
        if self.persist:
            self.storage.mark_seen(job.job_id, outcome, reason)


def _open_storage(loaded: LoadedProfile, dry_run: bool) -> Storage:
    """``jobs.db`` of the profile; a dry run without one uses memory instead."""
    if dry_run and not loaded.paths.db.exists():
        return SQLiteStorage(":memory:")
    return SQLiteStorage(loaded.paths.db)


def _fetch(ctx: _Context, sources: Sequence[Source], limit: int | None) -> list[Job]:
    jobs, results = registry.fetch_all(sources, ctx.loaded.profile, limit)
    ctx.stats.sources = results
    ctx.stats.fetched = len(jobs)
    logger.info("fetched jobs=%d sources=%d", len(jobs), len(results))
    return jobs


def _new_jobs(ctx: _Context, jobs: list[Job]) -> list[Job]:
    fresh = dedupe_mod.dedupe(normalize.normalize_jobs(jobs), ctx.storage)
    ctx.stats.new_jobs = len(fresh)
    if ctx.persist:
        ctx.storage.upsert_jobs(fresh)
    logger.info("deduped new=%d", len(fresh))
    return fresh


def _hard_filter(ctx: _Context, jobs: list[Job]) -> list[Job]:
    kept, rejected = filters.apply_hard_filters(jobs, ctx.loaded.profile, now=ctx.now)
    ctx.stats.filtered_out = len(rejected)
    for item in rejected:
        ctx.mark(item.job, SeenOutcome.FILTERED, item.reason)
    return kept


def _prerank(ctx: _Context, jobs: list[Job]) -> list[PrerankedJob]:
    profile = ctx.loaded.profile
    ranked, cut = prerank.prerank(jobs, profile, profile.prerank_top_k)
    ctx.stats.preranked = len(ranked)
    for job in cut:
        ctx.mark(job, SeenOutcome.PRERANK_CUT)
    return ranked


def _score(
    ctx: _Context, ranked: list[PrerankedJob], max_cost_usd: float | None
) -> list[ScoredJob]:
    scorer = Scorer(
        ctx.provider,
        ctx.loaded,
        cache=ctx.cache,
        tracker=ctx.tracker,
        max_cost_usd=max_cost_usd,
    )
    outcome = scorer.score_many(ranked)
    for scored in outcome.scored:
        if ctx.persist:
            ctx.storage.save_score(scored, ctx.stats.run_id)
        ctx.mark(scored.job, SeenOutcome.SCORED)
    stats = ctx.stats
    stats.scored = len(outcome.scored)
    stats.scoring_failures = outcome.not_scored
    stats.scoring_error = outcome.first_error
    stats.llm_failures = ctx.tracker.failed_calls
    stats.cache_hits = ctx.tracker.cache_hits
    stats.llm_calls = ctx.tracker.calls
    stats.usage = ctx.tracker.usage
    stats.cost_usd = ctx.tracker.cost_usd
    return outcome.scored


def _digest_entries(ctx: _Context, scored: list[ScoredJob]) -> list[ScoredJob]:
    profile = ctx.loaded.profile
    return select_entries(scored, profile.results_per_digest, profile.remote_from)


def _keep_latest_digest(ctx: _Context) -> bool:
    """True when nothing new was scored and an earlier digest exists: keep it as is."""
    target = ctx.loaded.paths.reports_dir
    target = target / "dry-run" if ctx.stats.dry_run else target
    latest_html, latest_md = target / "latest.html", target / "latest.md"
    if ctx.stats.scored > 0 or not (latest_html.is_file() and latest_md.is_file()):
        return False
    ctx.stats.digest_html = str(latest_html)
    ctx.stats.digest_md = str(latest_md)
    ctx.stats.digest_unchanged = True
    return True


def _write_digest(ctx: _Context, scored: list[ScoredJob]) -> tuple[str, str] | None:
    """Render and write the digest; returns ``(html, markdown)``, or None when kept as is."""
    if ctx.stats.scoring_failures and not ctx.stats.scored:
        # Scoring failed outright: an empty digest would claim "no matches". Keep what exists.
        _keep_latest_digest(ctx)
        return None
    if _keep_latest_digest(ctx):
        return None
    # All scored jobs go in: the digest selects what to show and explains what it hid.
    html, markdown = render_digest(scored, ctx.loaded.profile, ctx.stats)
    try:
        html_path, md_path = write_digest(
            html,
            markdown,
            ctx.loaded.paths.reports_dir,
            started_at=ctx.stats.started_at,
            dry_run=ctx.stats.dry_run,
        )
    except OSError as exc:
        raise JobScoutError(
            f"Could not write digest into {ctx.loaded.paths.reports_dir}: {exc}",
            hint="check that the reports folder is writable",
        ) from exc
    ctx.stats.digest_html = str(html_path)
    ctx.stats.digest_md = str(md_path)
    return html, markdown


def _execute(
    ctx: _Context,
    settings: Settings,
    sources: Sequence[Source],
    limit: int | None,
    *,
    send: bool,
) -> list[ScoredJob]:
    stats = ctx.stats
    if ctx.persist:
        ctx.storage.start_run(stats)
    jobs = _fetch(ctx, sources, limit)
    kept = _hard_filter(ctx, _new_jobs(ctx, jobs))
    scored = _score(ctx, _prerank(ctx, kept), settings.max_cost_usd_per_run)
    entries = _digest_entries(ctx, scored)
    written = _write_digest(ctx, scored)
    if send and ctx.persist and written is not None:
        html, markdown = written
        email_html = (
            render_email_html(scored, ctx.loaded.profile, stats)
            if ctx.loaded.profile.notify.email
            else None
        )
        delivered = send_notifications(
            ctx.loaded.profile, settings, entries, html, markdown, email_html=email_html
        )
        logger.info("notified channels=%s", ",".join(delivered) or "none")
    stats.finished_at = utcnow()
    if ctx.persist:
        ctx.storage.finish_run(stats)
    return entries


def _select_sources(
    loaded: LoadedProfile, names: Sequence[str] | None, sources: Sequence[Source] | None
) -> list[Source]:
    if sources is not None:
        return list(sources)
    selected = registry.select_sources(loaded.profile, names)
    if not selected:
        raise ConfigError(
            "No job sources are enabled for this profile.",
            hint="Set `enabled: true` under sources: in profile.yaml, "
            "or pass --sources remotive,arbeitnow.",
        )
    return selected


def run_pipeline_detailed(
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
) -> PipelineResult:
    """Like ``run_pipeline`` but also returns the digest entries and the usage line."""
    register_settings_secrets(settings)
    selected = _select_sources(loaded, source_names, sources)
    llm = provider or (MockProvider() if dry_run else get_provider(settings))
    suppress_litellm_noise()
    started = now or utcnow()
    stats = RunStats(
        profile=loaded.profile.name,
        started_at=started,
        dry_run=dry_run,
        provider=llm.name,
        model=llm.model,
    )
    with ExitStack() as stack:
        store = storage
        if store is None:
            store = _open_storage(loaded, dry_run)
            stack.callback(store.close)
        score_cache = None if dry_run else cache
        if not dry_run and cache is None:
            score_cache = ScoreCache(loaded.paths.llm_cache_db)
            stack.callback(score_cache.close)
        ctx = _Context(
            loaded, store, score_cache, llm, UsageTracker(), stats, persist=not dry_run, now=started
        )
        entries = _execute(ctx, settings, selected, limit, send=send)
    return PipelineResult(stats, entries, ctx.tracker.summary_line(llm.model))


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
    return run_pipeline_detailed(
        loaded,
        settings,
        dry_run=dry_run,
        source_names=source_names,
        limit=limit,
        sources=sources,
        provider=provider,
        storage=storage,
        cache=cache,
        send=send,
        now=now,
    ).stats
