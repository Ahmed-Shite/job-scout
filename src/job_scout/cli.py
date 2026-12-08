"""Typer command line interface (WP9a).

User errors (``JobScoutError``) print one clean line plus a hint and exit 1,
with no traceback. Anything else prints a short message and suggests ``-v``.
"""

from __future__ import annotations

import functools
import logging
import re
import traceback
import webbrowser
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, ParamSpec

import typer

from job_scout import __version__
from job_scout.apply import flow as apply_flow
from job_scout.apply.answers import load_answers
from job_scout.apply.models import ApplicationPlan
from job_scout.apply.plan_text import terminal_lines
from job_scout.apply.session import SessionIO
from job_scout.config import load_settings
from job_scout.doctor import DoctorCheck, run_doctor
from job_scout.interfaces import (
    HealthStatus,
    Job,
    JobQuery,
    JobRecord,
    JobScoutError,
    JobStatus,
    LoadedProfile,
    ProfileError,
    ProfilePaths,
    RunStats,
    ScoredJob,
    ScoreResult,
    Settings,
    Source,
    SourceHealth,
    Storage,
    utcnow,
)
from job_scout.llm import get_provider
from job_scout.llm.cost import UsageTracker
from job_scout.logging_setup import redact, register_settings_secrets, setup_logging
from job_scout.pipeline import PipelineResult, run_pipeline_detailed
from job_scout.profile_loader import (
    init_profile,
    list_profiles,
    load_profile,
    load_profile_yaml,
    resolve_profiles_root,
    validate_profile_name,
)
from job_scout.report import latest_digest, needs_relocation
from job_scout.sources.registry import check_health, discover_sources, is_enabled
from job_scout.storage import SQLiteStorage
from job_scout.tailor import TailoredFiles, TailoredPackage, find_existing_package, tailor_package
from job_scout.tailor_render import default_pdf_renderer

logger = logging.getLogger(__name__)

P = ParamSpec("P")

_ROOT_KEY = "job_scout.profiles_root"
_EXIT_INTERRUPTED = 130
_TOP_RESULTS = 5


_state = {"verbose": False}
_HINT_BREAK = re.compile(r"\s*\bHint:\s*", re.IGNORECASE)
_MAX_HEALTH_CHARS = 140


def _guarded(func: Callable[P, None]) -> Callable[P, None]:
    """Turn exceptions from a command into clean one-line messages and exit codes."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            func(*args, **kwargs)
        except (typer.Exit, typer.Abort):
            raise
        except JobScoutError as exc:
            _print_user_error(exc)
            raise typer.Exit(1) from None
        except KeyboardInterrupt:
            typer.echo("Interrupted.", err=True)
            raise typer.Exit(_EXIT_INTERRUPTED) from None
        except Exception as exc:  # last-resort boundary: no raw traceback by default
            _print_unexpected_error(exc, verbose=_state["verbose"])
            raise typer.Exit(1) from None

    return wrapper


app = typer.Typer(
    name="job-scout",
    help="Find jobs, rank them against your CV, and explain why each fits.",
    no_args_is_help=True,
    add_completion=False,
)

ProfileReq = Annotated[str, typer.Option("--profile", "-p", help="Profile name (folder).")]
ProfileOpt = Annotated[
    str | None, typer.Option("--profile", "-p", help="Profile name (folder under profiles/).")
]


def _print_user_error(exc: JobScoutError) -> None:
    typer.echo(f"Error: {redact(exc.message)}", err=True)
    if exc.hint:
        typer.echo(f"Hint: {redact(exc.hint)}", err=True)


def _print_unexpected_error(exc: Exception, *, verbose: bool) -> None:
    detail = redact(f"{type(exc).__name__}: {exc}")
    typer.echo(f"Unexpected error: {detail} (re-run with -v for the full traceback)", err=True)
    if verbose:
        typer.echo(redact(traceback.format_exc()), err=True)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"job-scout {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    ctx: typer.Context,
    verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show debug logs.")] = False,
    profiles_dir: Annotated[
        Path | None,
        typer.Option(
            "--profiles-dir",
            help="Profiles folder (else JOB_SCOUT_PROFILES_DIR, else ./profiles).",
        ),
    ] = None,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version_callback, is_eager=True, help="Show the version."
        ),
    ] = False,
) -> None:
    """Global options shared by every command."""
    setup_logging(verbose)
    _state["verbose"] = verbose
    ctx.meta[_ROOT_KEY] = resolve_profiles_root(profiles_dir)


# --------------------------------------------------------------------------- helpers


def _root_dir(ctx: typer.Context) -> Path:
    root: Path = ctx.meta[_ROOT_KEY]
    return root


def _profile_paths(ctx: typer.Context, name: str) -> ProfilePaths:
    """Paths of an existing profile folder (validates the name)."""
    root = _root_dir(ctx)
    validate_profile_name(name)
    directory = root / name
    if not directory.is_dir():
        known = list_profiles(root)
        listed = f"Existing profiles: {', '.join(known)}. " if known else ""
        raise ProfileError(
            f"Profile {name!r} not found in {root}.",
            hint=f"{listed}Create one with: job-scout init {name}",
        )
    return ProfilePaths.for_root(directory)


def _open_existing_db(paths: ProfilePaths, name: str) -> SQLiteStorage:
    if not paths.db.is_file():
        raise ProfileError(
            f"No stored jobs yet for profile {name!r}.",
            hint=f"Run: job-scout run --profile {name}",
        )
    return SQLiteStorage(paths.db)


def _flatten(values: Sequence[str] | None) -> list[str] | None:
    """Split repeatable comma lists (``--sources a,b --sources c``) into one list."""
    if not values:
        return None
    names = [part.strip() for value in values for part in value.split(",") if part.strip()]
    return names or None


def _parse_status(text: str) -> JobStatus:
    try:
        return JobStatus(text.strip().lower())
    except ValueError:
        valid = ", ".join(status.value for status in JobStatus)
        raise JobScoutError(f"Unknown status {text!r}.", hint=f"Use one of: {valid}.") from None


def _fit(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _load_settings_for(paths: ProfilePaths) -> Settings:
    settings = load_settings(paths.env)
    register_settings_secrets(settings)
    return settings


# --------------------------------------------------------------------------- init


@app.command()
@_guarded
def init(
    ctx: typer.Context, name: Annotated[str, typer.Argument(help="New profile name.")]
) -> None:
    """Create a new profile from the example."""
    path = init_profile(name, _root_dir(ctx))
    typer.echo(f"Created profile '{name}' in {path}")
    typer.echo("The live job sources are switched on and the offline demo source is off.")
    typer.echo("")
    typer.echo("Next steps:")
    typer.echo(f"  1. Paste your CV into {path / 'cv.md'}")
    typer.echo(f"  2. Edit {path / 'profile.yaml'} (titles, skills, places, limits)")
    typer.echo("     Set 'countries' and 'remote_from' (the country you work from, e.g. MA):")
    typer.echo("     remote jobs limited to other countries or regions are then dropped.")
    typer.echo(f"  3. Choose an AI in {path / '.env'} (the default 'mock' gives fake scores)")
    typer.echo(f"  4. Check the setup:  job-scout doctor --profile {name}")
    typer.echo(f"  5. Run it:           job-scout run --profile {name}")
    typer.echo(f"  Later, for `job-scout apply`: fill in {path / 'answers.yaml'} (stays private).")


# --------------------------------------------------------------------------- run


def _all_sources_failed(stats: RunStats) -> bool:
    return bool(stats.sources) and not any(source.ok for source in stats.sources)


def _all_scoring_failed(stats: RunStats) -> bool:
    return stats.scoring_failures > 0 and stats.scored == 0


def _digest_lines(stats: RunStats) -> list[str]:
    """Lines about the digest; says "No new jobs" only when there really were none."""
    if stats.scoring_failures:
        reason = redact(stats.scoring_error or "no details")
        lines = [f"{stats.scoring_failures} jobs could not be scored: {reason}"]
        lines.append("They stay unseen and are retried on the next run.")
        if stats.digest_unchanged:
            lines.append(f"Previous digest kept as it was: {stats.digest_html}")
        return lines
    if _all_sources_failed(stats):
        return ["No jobs could be fetched: every source failed."]
    if stats.digest_unchanged and stats.new_jobs == 0:
        return [f"No new jobs since the last run; latest digest unchanged: {stats.digest_html}"]
    if stats.digest_unchanged:
        return [
            f"{stats.new_jobs} new jobs, but none needed scoring "
            f"(all filtered out or already scored); latest digest unchanged: {stats.digest_html}"
        ]
    return []


def _print_run_summary(
    result: PipelineResult, profile_name: str, remote_from: str | None = None
) -> None:
    stats = result.stats
    mode = " (dry run: nothing saved, fake AI scores)" if stats.dry_run else ""
    typer.echo(f"Run finished for profile '{profile_name}'{mode}")
    for source in stats.sources:
        detail = (
            f"{source.job_count} jobs" if source.ok else f"FAILED: {redact(source.error or '')}"
        )
        typer.echo(f"  source {source.name}: {detail}")
    typer.echo(
        f"  fetched {stats.fetched} | new {stats.new_jobs} | filtered out {stats.filtered_out} "
        f"| sent to AI {stats.preranked} | scored {stats.scored} "
        f"({stats.cache_hits} from cache) | failed {stats.scoring_failures}"
    )
    if stats.new_jobs == 0 and stats.fetched:
        typer.echo("  No new jobs since the last run: 0 AI calls made.")
    notes = _digest_lines(stats)
    for line in notes:
        typer.echo(line, err=_all_scoring_failed(stats))
    if not stats.digest_unchanged and stats.digest_html and not _all_scoring_failed(stats):
        _print_top(result.entries, remote_from)
        typer.echo(f"Digest: {stats.digest_html}")
        typer.echo(f"        {stats.digest_md}")
    typer.echo(result.usage_line)
    failed = [s.name for s in stats.sources if not s.ok]
    if failed:
        typer.echo(f"Failed sources: {', '.join(failed)} (run `job-scout sources` to check)")


def _print_top(entries: Sequence[ScoredJob], remote_from: str | None = None) -> None:
    if not entries:
        typer.echo("  No new matching jobs this run.")
        return
    typer.echo("Top results:")
    for entry in entries[:_TOP_RESULTS]:
        job = entry.job
        title = _fit(f"{job.title} at {job.company}", 60)
        mark = (
            "  (needs relocation or local work rights)"
            if needs_relocation(job, remote_from)
            else ""
        )
        typer.echo(f"  {entry.result.score:>3}  {job.job_id[:8]}  {title}{mark}")


@app.command()
@_guarded
def run(
    ctx: typer.Context,
    profile: ProfileReq,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Fake AI, nothing saved or sent.")
    ] = False,
    sources: Annotated[
        list[str] | None,
        typer.Option("--sources", help="Comma list of sources (repeatable)."),
    ] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", min=1, help="Max jobs per source.")
    ] = None,
) -> None:
    """Fetch, rank and score jobs for a profile."""
    loaded = load_profile(profile, _root_dir(ctx))
    settings = _settings_for_run(loaded.paths, dry_run=dry_run)
    result = run_pipeline_detailed(
        loaded, settings, dry_run=dry_run, source_names=_flatten(sources), limit=limit
    )
    _print_run_summary(result, profile, loaded.profile.remote_from)
    if _all_scoring_failed(result.stats) or _all_sources_failed(result.stats):
        raise typer.Exit(1)


def _settings_for_run(paths: ProfilePaths, *, dry_run: bool) -> Settings:
    """Settings for ``run``; a dry run never needs a working AI key."""
    try:
        return _load_settings_for(paths)
    except JobScoutError as exc:
        if not dry_run:
            raise
        typer.echo(f"Note: settings ignored in dry run ({redact(exc.message)})", err=True)
        return Settings()


# --------------------------------------------------------------------------- report


@app.command()
@_guarded
def report(
    ctx: typer.Context,
    profile: ProfileReq,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not open the browser.")] = False,
    markdown: Annotated[
        bool, typer.Option("--markdown", help="Print the Markdown digest.")
    ] = False,
) -> None:
    """Show or open the latest digest."""
    paths = _profile_paths(ctx, profile)
    latest = latest_digest(paths.reports_dir)
    if latest is None:
        raise ProfileError(
            f"No digest yet for profile {profile!r}.",
            hint=f"Run: job-scout run --profile {profile}",
        )
    if markdown:
        md_path = latest.with_suffix(".md")
        if not md_path.is_file():
            raise ProfileError(f"Markdown digest {md_path} is missing.")
        typer.echo(md_path.read_text(encoding="utf-8"))
        return
    typer.echo(f"Latest digest: {latest}")
    if not no_open and not webbrowser.open(latest.resolve().as_uri()):
        typer.echo("Could not open a browser; open the file above yourself.", err=True)


# --------------------------------------------------------------------------- list


def _row(record: JobRecord) -> str:
    job = record.job
    scored = record.scored
    score = f"{scored.result.score:>5}" if scored else "    -"
    tier = scored.tier.value if scored else "-"
    return (
        f"{job.job_id[:8]:<8}  {score}  {tier:<7}  {record.status.value:<12}  "
        f"{_fit(job.title, 38):<38}  {_fit(job.company, 22):<22}  "
        f"{_fit(job.location, 20):<20}  {job.source}"
    )


def _print_job_table(records: Sequence[JobRecord]) -> None:
    header = (
        f"{'ID':<8}  {'SCORE':>5}  {'TIER':<7}  {'STATUS':<12}  {'TITLE':<38}  "
        f"{'COMPANY':<22}  {'LOCATION':<20}  SOURCE"
    )
    typer.echo(header)
    for record in records:
        typer.echo(_row(record))
    typer.echo(f"{len(records)} job(s)")


@app.command("list")
@_guarded
def list_jobs(
    ctx: typer.Context,
    profile: ProfileReq,
    status: Annotated[
        list[str] | None, typer.Option("--status", help="Only these statuses (repeatable).")
    ] = None,
    min_score: Annotated[
        int | None, typer.Option("--min-score", min=0, max=100, help="Minimum score.")
    ] = None,
    limit: Annotated[int, typer.Option("--limit", min=1, help="Max rows.")] = 50,
    all_jobs: Annotated[bool, typer.Option("--all", help="Include unscored jobs.")] = False,
) -> None:
    """List stored jobs."""
    paths = _profile_paths(ctx, profile)
    statuses = [_parse_status(s) for s in status] if status else None
    query = JobQuery(statuses=statuses, min_score=min_score, scored_only=not all_jobs, limit=limit)
    with _open_existing_db(paths, profile) as storage:
        records = storage.list_jobs(query)
    if not records:
        typer.echo(
            f"No matching jobs. Try fewer filters, --all, or run: job-scout run --profile {profile}"
        )
        return
    _print_job_table(records)


# --------------------------------------------------------------------------- mark / tailor


def _resolve(storage: Storage, job_id: str) -> str:
    return storage.resolve_job_id(job_id)


@app.command()
@_guarded
def mark(
    ctx: typer.Context,
    job_id: Annotated[str, typer.Argument(help="Job id or unique prefix (4+ chars).")],
    status: Annotated[str, typer.Argument(help="New status.")],
    profile: ProfileReq,
    note: Annotated[str | None, typer.Option("--note", help="Optional note.")] = None,
) -> None:
    """Set the tracking status of a job."""
    new_status = _parse_status(status)
    paths = _profile_paths(ctx, profile)
    with _open_existing_db(paths, profile) as storage:
        full_id = _resolve(storage, job_id)
        storage.set_status(full_id, new_status, note)
        job = storage.get_job(full_id)
    title = f" ({job.title} at {job.company})" if job else ""
    typer.echo(f"Marked {full_id[:8]}{title} as {new_status.value}")


def _load_job(storage: Storage, job_id: str) -> tuple[str, Job, ScoreResult | None]:
    """Resolve an id or prefix; return the full id, the job and its latest score (if any)."""
    full_id = _resolve(storage, job_id)
    job = storage.get_job(full_id)
    if job is None:  # pragma: no cover - resolve_job_id guarantees the job exists
        raise ProfileError(f"Job {job_id!r} disappeared from the database.")
    scored = storage.get_score(full_id)
    return full_id, job, scored.result if scored is not None else None


def _tailor_and_report(
    job: Job, loaded: LoadedProfile, settings: Settings, score: ScoreResult | None
) -> TailoredPackage:
    """Run the tailor step, print where everything went and any warnings."""
    provider = get_provider(settings)
    try:
        package = tailor_package(job, loaded, provider, score, renderer=default_pdf_renderer())
    except OSError as exc:
        raise JobScoutError(f"Could not write the tailored files: {exc}") from exc
    tracker = UsageTracker()
    for response in package.responses:
        tracker.record(response)
    _print_package(package)
    typer.echo(tracker.summary_line(provider.model))
    return package


def _print_package(package: TailoredPackage) -> None:
    files = package.files
    typer.echo(f"Tailored files saved in: {files.folder}")
    for label, path in (
        ("CV (Markdown)", files.cv_md),
        ("CV (print page)", files.cv_html),
        ("CV (PDF)", files.cv_pdf),
        ("Cover letter", files.letter_md),
        ("Cover letter (PDF)", files.letter_pdf),
        ("Notes", files.notes_md),
    ):
        if path is not None:
            typer.echo(f"  {label:<20} {path}")
    if package.pdf_message:
        typer.echo(package.pdf_message, err=True)
    if not package.ai_used:
        typer.echo("No AI rewrite happened (mock provider): cv.md is a copy of your CV.")
    else:
        typer.echo("It is an AI draft: review and fact-check it before sending anything.")
    if package.findings:
        typer.echo(
            f"Warning: {len(package.findings)} item(s) in the tailored CV were not found in "
            "your CV. See 'Check: not found in your CV' in notes.md.",
            err=True,
        )


@app.command()
@_guarded
def tailor(
    ctx: typer.Context,
    job_id: Annotated[str, typer.Argument(help="Job id or unique prefix (4+ chars).")],
    profile: ProfileReq,
) -> None:
    """Write a tailored CV (PDF), cover letter and notes for a job."""
    loaded = load_profile(profile, _root_dir(ctx))
    settings = _load_settings_for(loaded.paths)
    with _open_existing_db(loaded.paths, profile) as storage:
        _, job, score = _load_job(storage, job_id)
    _tailor_and_report(job, loaded, settings, score)


# --------------------------------------------------------------------------- apply


def _wait_for_enter(message: str) -> None:
    """Show a message and wait for Enter (a closed terminal counts as Enter)."""
    typer.echo(message)
    try:
        input()
    except EOFError:
        return


def _session_io() -> SessionIO:
    def show(plan: ApplicationPlan) -> None:
        for line in terminal_lines(plan):
            typer.echo(line)

    return SessionIO(say=typer.echo, pause=_wait_for_enter, show_plan=show)


def _package_for(
    job: Job, loaded: LoadedProfile, settings: Settings, score: ScoreResult | None
) -> TailoredFiles:
    """The newest tailored folder for the job; it is created first if there is none."""
    existing = find_existing_package(loaded.paths.reports_dir, job.job_id)
    if existing is not None:
        typer.echo(f"Using the tailored files already in {existing.folder}")
        return existing
    return _tailor_and_report(job, loaded, settings, score).files


def _mark_applied(storage: Storage, job_id: str) -> None:
    today = utcnow().strftime("%Y-%m-%d")
    storage.set_status(job_id, JobStatus.APPLIED, f"applied {today} (job-scout apply)")
    typer.echo(f"Marked as applied on {today}.")


def _apply_one(
    storage: Storage,
    loaded: LoadedProfile,
    settings: Settings,
    job_id: str,
    *,
    offline: bool,
) -> None:
    _, job, score = _load_job(storage, job_id)
    typer.echo(f"{job.title} at {job.company}")
    files = _package_for(job, loaded, settings, score)
    provider = get_provider(settings)
    outcome = apply_flow.run_apply(
        job,
        loaded,
        files,
        provider,
        load_answers(loaded.paths.answers),
        no_browser=offline,
        factory=apply_flow.default_driver_factory,
        io=_session_io(),
    )
    typer.echo(f"Plan saved: {outcome.plan_path}")
    tracker = UsageTracker()
    for response in outcome.responses:
        tracker.record(response)
    if outcome.responses:
        typer.echo(tracker.summary_line(provider.model))
    if not outcome.opened_browser:
        typer.echo("Nothing was opened and nothing was sent.")
        return
    if typer.confirm("Did you submit it?", default=False):
        _mark_applied(storage, job.job_id)
    else:
        typer.echo("Status left unchanged.")


def _shortlisted_ids(storage: Storage) -> list[str]:
    query = JobQuery(statuses=[JobStatus.SHORTLISTED], scored_only=False, limit=200)
    return [record.job.job_id for record in storage.list_jobs(query)]


@app.command()
@_guarded
def apply(
    ctx: typer.Context,
    profile: ProfileReq,
    job_id: Annotated[
        str | None, typer.Argument(help="Job id or unique prefix (4+ chars).")
    ] = None,
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Only write application_plan.md; open nothing.")
    ] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Same as --no-browser: plan only.")
    ] = False,
    shortlisted: Annotated[
        bool, typer.Option("--shortlisted", help="Go through all shortlisted jobs, one by one.")
    ] = False,
) -> None:
    """Prepare an application: tailored CV, then fill the form for you to check and submit."""
    if (job_id is None) == (not shortlisted):
        raise JobScoutError(
            "Give either a job id or --shortlisted.",
            hint=f"Example: job-scout apply <job-id> --profile {profile}",
        )
    offline = no_browser or dry_run
    if not offline:
        apply_flow.ensure_extra()
    loaded = load_profile(profile, _root_dir(ctx))
    settings = _load_settings_for(loaded.paths)
    load_answers(loaded.paths.answers)  # fail early with a clear message
    with _open_existing_db(loaded.paths, profile) as storage:
        if job_id is not None:
            _apply_one(storage, loaded, settings, job_id, offline=offline)
            return
        _apply_shortlisted(storage, loaded, settings, offline=offline)


def _apply_shortlisted(
    storage: Storage, loaded: LoadedProfile, settings: Settings, *, offline: bool
) -> None:
    ids = _shortlisted_ids(storage)
    if not ids:
        typer.echo("No shortlisted jobs. Mark one with: job-scout mark <job-id> shortlisted")
        return
    for position, current in enumerate(ids, start=1):
        job = storage.get_job(current)
        label = f"{job.title} at {job.company}" if job else current[:8]
        if not typer.confirm(f"[{position}/{len(ids)}] Open the application for {label}?"):
            typer.echo("Skipped.")
            continue
        _apply_one(storage, loaded, settings, current, offline=offline)


# --------------------------------------------------------------------------- sources


def _source_state(source: Source, enabled_for: dict[str, bool] | None) -> str:
    enabled = source.enabled_by_default if enabled_for is None else enabled_for[source.name]
    return "on" if enabled else "off"


def _quiet_health(
    found: Sequence[Source], *, include_off: bool, enabled: dict[str, bool] | None
) -> list[SourceHealth]:
    """Run the health checks; the table below shows failures, so mute duplicate warnings."""
    registry_log = logging.getLogger("job_scout.sources.registry")
    previous = registry_log.level
    registry_log.setLevel(logging.ERROR)
    try:
        return check_health(found, include_off=include_off, enabled=enabled)
    finally:
        registry_log.setLevel(previous)


def _health_text(health: SourceHealth | None) -> str:
    if health is None:
        return "-"
    message = _HINT_BREAK.sub(" - hint: ", " ".join(health.message.split()))
    if health.status is HealthStatus.DISABLED:
        return message or "off"
    marker = {
        HealthStatus.OK: "ok",
        HealthStatus.DEGRADED: "degraded",
        HealthStatus.FAILING: "FAILING",
        HealthStatus.DISABLED: "disabled",
    }[health.status]
    return f"{marker}: {_fit(message, _MAX_HEALTH_CHARS)}" if message else marker


@app.command()
@_guarded
def sources(
    ctx: typer.Context,
    profile: ProfileOpt = None,
    no_check: Annotated[bool, typer.Option("--no-check", help="Skip live health checks.")] = False,
    all_sources: Annotated[
        bool,
        typer.Option(
            "--all", help="Also contact sources that are switched off (they are skipped otherwise)."
        ),
    ] = False,
) -> None:
    """List job sources and their health (sources that are off are not contacted)."""
    found = discover_sources()
    enabled_for: dict[str, bool] | None = None
    if profile is not None:
        paths = _profile_paths(ctx, profile)
        loaded_profile = load_profile_yaml(paths.root, profile)
        enabled_for = {name: is_enabled(src, loaded_profile) for name, src in found.items()}
    typer.echo("Checking sources..." if not no_check else "Sources:")
    checked = (
        []
        if no_check
        else _quiet_health(list(found.values()), include_off=all_sources, enabled=enabled_for)
    )
    health = {h.name: h for h in checked}
    for name, source in found.items():
        typer.echo(f"{name:<15} {_source_state(source, enabled_for):<4} {source.description}")
        checked_health = health.get(name)
        # A switched-off source's health line already carries the reason: print it once.
        reason_shown = checked_health is not None and checked_health.status is HealthStatus.DISABLED
        if source.disabled_reason and not source.enabled_by_default and not reason_shown:
            typer.echo(f"{'':<20} off by default: {source.disabled_reason}")
        if not no_check:
            typer.echo(f"{'':<20} health: {_health_text(checked_health)}")


# --------------------------------------------------------------------------- doctor


def _print_check(check: DoctorCheck) -> None:
    label, color = {
        "ok": ("ok  ", typer.colors.GREEN),
        "warn": ("warn", typer.colors.YELLOW),
        "fail": ("FAIL", typer.colors.RED),
    }[check.status]
    typer.echo(f"[{typer.style(label, fg=color)}] {check.name}: {check.message}")


@app.command()
@_guarded
def doctor(
    ctx: typer.Context,
    profile: ProfileOpt = None,
    no_network: Annotated[bool, typer.Option("--no-network", help="Skip network checks.")] = False,
    check_llm: Annotated[bool, typer.Option("--check-llm", help="Test the AI provider.")] = False,
) -> None:
    """Diagnose the environment."""
    checks = run_doctor(_root_dir(ctx), profile, check_network=not no_network, check_llm=check_llm)
    for check in checks:
        _print_check(check)
    failed = sum(1 for c in checks if c.status == "fail")
    warned = sum(1 for c in checks if c.status == "warn")
    typer.echo(f"{len(checks) - failed - warned} ok, {warned} warning(s), {failed} failed")
    if failed:
        raise typer.Exit(1)


def main() -> None:
    """Console-script entry point."""
    app()
