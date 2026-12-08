"""Render and write HTML and Markdown digests (WP9b)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from job_scout.interfaces import Profile, RunStats, ScoredJob


def render_digest(
    entries: Sequence[ScoredJob], profile: Profile, stats: RunStats
) -> tuple[str, str]:
    """Render the digest; returns ``(html, markdown)``."""
    raise NotImplementedError


def write_digest(
    html: str,
    markdown: str,
    reports_dir: Path,
    *,
    started_at: datetime,
    dry_run: bool = False,
) -> tuple[Path, Path]:
    """Write timestamped digest files plus ``latest.*`` copies; returns both paths."""
    raise NotImplementedError


def latest_digest(reports_dir: Path) -> Path | None:
    """Path of ``latest.html`` if it exists, else None."""
    raise NotImplementedError
