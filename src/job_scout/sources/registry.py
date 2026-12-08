"""Source auto-discovery, selection, safe fetching and health checks (WP-S0)."""

from __future__ import annotations

import functools
import importlib
import logging
import pkgutil
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor

import job_scout.sources as sources_package
from job_scout.interfaces import (
    ConfigError,
    HealthStatus,
    Job,
    Profile,
    Source,
    SourceHealth,
    SourceRunResult,
)

logger = logging.getLogger(__name__)

MAX_WORKERS = 4
_SKIPPED_MODULES = frozenset({"registry"})


def _load_source(module_name: str) -> Source | None:
    """Import one plugin module and return its ``SOURCE``; None (with a warning) on failure."""
    full_name = f"{sources_package.__name__}.{module_name}"
    try:
        module = importlib.import_module(full_name)
    except Exception as exc:  # a broken plugin must not break the others
        logger.warning(
            "source import failed module=%s error=%s: %s", module_name, type(exc).__name__, exc
        )
        return None
    source = getattr(module, "SOURCE", None)
    if not isinstance(source, Source):
        logger.warning("source module has no valid SOURCE module=%s", module_name)
        return None
    return source


@functools.cache
def discover_sources() -> dict[str, Source]:
    """Import every source module and return ``{name: SOURCE}`` sorted by name."""
    found: dict[str, Source] = {}
    for info in pkgutil.iter_modules(sources_package.__path__):
        if info.name.startswith("_") or info.name in _SKIPPED_MODULES:
            continue
        source = _load_source(info.name)
        if source is None:
            continue
        if source.name in found:
            logger.warning("duplicate source name=%s module=%s ignored", source.name, info.name)
            continue
        found[source.name] = source
    return dict(sorted(found.items()))


def get_source(name: str) -> Source:
    """Return one source by name; raises ``ConfigError`` for unknown names."""
    available = discover_sources()
    if name not in available:
        raise ConfigError(
            f"Unknown source: {name!r}",
            hint=f"valid sources: {', '.join(available) or '(none)'}",
        )
    return available[name]


def is_enabled(source: Source, profile: Profile) -> bool:
    """Whether ``source`` runs for ``profile`` (profile override, else the default)."""
    configured = profile.source_config(source.name).enabled
    return source.enabled_by_default if configured is None else configured


def select_sources(profile: Profile, names: Sequence[str] | None = None) -> list[Source]:
    """Sources to run: exactly ``names`` if given, else all enabled ones."""
    if names:
        return [get_source(name) for name in dict.fromkeys(names)]
    return [s for s in discover_sources().values() if is_enabled(s, profile)]


def _run_one(
    source: Source, profile: Profile, limit: int | None
) -> tuple[list[Job], SourceRunResult]:
    """Fetch from one source; any failure becomes an ``ok=False`` result."""
    cap = profile.source_config(source.name).max_results
    effective = min(limit, cap) if limit else cap
    started = time.monotonic()
    try:
        jobs = source.fetch(profile, effective)[:effective]
    except Exception as exc:  # isolation boundary: one source never crashes the run
        error = f"{type(exc).__name__}: {exc}"
        logger.warning("source failed source=%s error=%s", source.name, error)
        elapsed = time.monotonic() - started
        return [], SourceRunResult(name=source.name, ok=False, error=error, duration_s=elapsed)
    elapsed = time.monotonic() - started
    result = SourceRunResult(name=source.name, ok=True, job_count=len(jobs), duration_s=elapsed)
    return jobs, result


def fetch_all(
    sources: Sequence[Source], profile: Profile, limit: int | None = None
) -> tuple[list[Job], list[SourceRunResult]]:
    """Fetch from all sources concurrently; a failing source never raises."""
    ordered = sorted(sources, key=lambda s: s.name)
    if not ordered:
        return [], []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        outcomes = list(pool.map(lambda s: _run_one(s, profile, limit), ordered))
    jobs = [job for found, _ in outcomes for job in found]
    return jobs, [result for _, result in outcomes]


def _health_one(source: Source) -> SourceHealth:
    """One health check that never raises."""
    try:
        return source.health_check()
    except Exception as exc:  # isolation boundary
        message = f"{type(exc).__name__}: {exc}"
        logger.warning("health check failed source=%s error=%s", source.name, message)
        return SourceHealth(name=source.name, status=HealthStatus.FAILING, message=message)


def _off_health(source: Source) -> SourceHealth:
    """Health of a source that is switched off: reported without contacting its site."""
    reason = source.disabled_reason or "switched off"
    return SourceHealth(name=source.name, status=HealthStatus.DISABLED, message=f"off — {reason}")


def check_health(
    sources: Sequence[Source],
    *,
    include_off: bool = False,
    enabled: Mapping[str, bool] | None = None,
) -> list[SourceHealth]:
    """Run each source's health check, in the order given.

    A source that is off (``enabled[name]``, else ``enabled_by_default``) is not
    contacted and reports ``DISABLED`` with its reason, unless ``include_off``.
    """

    def is_on(source: Source) -> bool:
        return source.enabled_by_default if enabled is None else enabled[source.name]

    skipped = {s.name for s in sources if not include_off and not is_on(s)}
    live = [s for s in sources if s.name not in skipped]
    if not live:
        return [_off_health(s) for s in sources]
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        checked = {h.name: h for h in pool.map(_health_one, live)}
    return [_off_health(s) if s.name in skipped else checked[s.name] for s in sources]
