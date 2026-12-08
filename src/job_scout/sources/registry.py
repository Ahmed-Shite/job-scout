"""Source auto-discovery, selection, safe fetching and health checks (WP-S0)."""

from __future__ import annotations

from collections.abc import Sequence

from job_scout.interfaces import Job, Profile, Source, SourceHealth, SourceRunResult


def discover_sources() -> dict[str, Source]:
    """Import every source module and return ``{name: SOURCE}`` sorted by name."""
    raise NotImplementedError


def get_source(name: str) -> Source:
    """Return one source by name; raises ``ConfigError`` for unknown names."""
    raise NotImplementedError


def is_enabled(source: Source, profile: Profile) -> bool:
    """Whether ``source`` runs for ``profile`` (profile override, else the default)."""
    raise NotImplementedError


def select_sources(profile: Profile, names: Sequence[str] | None = None) -> list[Source]:
    """Sources to run: exactly ``names`` if given, else all enabled ones."""
    raise NotImplementedError


def fetch_all(
    sources: Sequence[Source], profile: Profile, limit: int | None = None
) -> tuple[list[Job], list[SourceRunResult]]:
    """Fetch from all sources concurrently; a failing source never raises."""
    raise NotImplementedError


def check_health(sources: Sequence[Source]) -> list[SourceHealth]:
    """Run each source's health check."""
    raise NotImplementedError
