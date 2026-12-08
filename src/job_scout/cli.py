"""Typer command line interface (WP9a). Commands are stubs until implemented."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from job_scout import __version__

app = typer.Typer(
    name="job-scout",
    help="Find jobs, rank them against your CV, and explain why each fits.",
    no_args_is_help=True,
    add_completion=False,
)

ProfileOpt = Annotated[
    str | None, typer.Option("--profile", "-p", help="Profile name (folder under profiles/).")
]


def _not_implemented(command: str) -> None:
    typer.echo(f"job-scout {command}: not implemented yet")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"job-scout {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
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


@app.command()
def init(name: Annotated[str, typer.Argument(help="New profile name.")]) -> None:
    """Create a new profile from the example."""
    _not_implemented("init")


@app.command()
def run(
    profile: ProfileOpt = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="No paid calls, no writes.")] = False,
    sources: Annotated[
        list[str] | None, typer.Option("--sources", help="Comma list of sources (repeatable).")
    ] = None,
    limit: Annotated[int | None, typer.Option("--limit", help="Max jobs per source.")] = None,
) -> None:
    """Fetch, rank and score jobs for a profile."""
    _not_implemented("run")


@app.command()
def report(
    profile: ProfileOpt = None,
    no_open: Annotated[bool, typer.Option("--no-open", help="Do not open the browser.")] = False,
    markdown: Annotated[
        bool, typer.Option("--markdown", help="Print the Markdown digest.")
    ] = False,
) -> None:
    """Show or open the latest digest."""
    _not_implemented("report")


@app.command("list")
def list_jobs(
    profile: ProfileOpt = None,
    status: Annotated[
        list[str] | None, typer.Option("--status", help="Only these statuses (repeatable).")
    ] = None,
    min_score: Annotated[int | None, typer.Option("--min-score", help="Minimum score.")] = None,
    limit: Annotated[int, typer.Option("--limit", help="Max rows.")] = 50,
    all_jobs: Annotated[bool, typer.Option("--all", help="Include unscored jobs.")] = False,
) -> None:
    """List stored jobs."""
    _not_implemented("list")


@app.command()
def mark(
    job_id: Annotated[str, typer.Argument(help="Job id or unique prefix (4+ chars).")],
    status: Annotated[str, typer.Argument(help="New status.")],
    profile: ProfileOpt = None,
    note: Annotated[str | None, typer.Option("--note", help="Optional note.")] = None,
) -> None:
    """Set the tracking status of a job."""
    _not_implemented("mark")


@app.command()
def tailor(
    job_id: Annotated[str, typer.Argument(help="Job id or unique prefix (4+ chars).")],
    profile: ProfileOpt = None,
) -> None:
    """Draft a tailored CV summary and cover letter for a job."""
    _not_implemented("tailor")


@app.command()
def sources(
    profile: ProfileOpt = None,
    no_check: Annotated[bool, typer.Option("--no-check", help="Skip live health checks.")] = False,
) -> None:
    """List job sources and their health."""
    _not_implemented("sources")


@app.command()
def doctor(
    profile: ProfileOpt = None,
    no_network: Annotated[bool, typer.Option("--no-network", help="Skip network checks.")] = False,
    check_llm: Annotated[bool, typer.Option("--check-llm", help="Test the AI provider.")] = False,
) -> None:
    """Diagnose the environment."""
    _not_implemented("doctor")


def main() -> None:
    """Console-script entry point."""
    app()
