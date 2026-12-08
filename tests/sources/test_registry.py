"""Registry: discovery, selection, failure isolation, health (fake sources only)."""

from __future__ import annotations

import logging
import types
from collections.abc import Iterator
from typing import Any

import pytest

from job_scout.interfaces import (
    ConfigError,
    HealthStatus,
    Job,
    Profile,
    SourceConfig,
    SourceError,
    SourceHealth,
)
from job_scout.sources import registry


class FakeSource:
    """Configurable fake plugin."""

    description = "fake"
    disabled_reason: str | None = None

    def __init__(
        self,
        name: str,
        *,
        enabled: bool = True,
        jobs: int = 2,
        error: Exception | None = None,
        health_error: Exception | None = None,
    ) -> None:
        self.name = name
        self.enabled_by_default = enabled
        self._jobs = jobs
        self._error = error
        self._health_error = health_error

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        if self._error:
            raise self._error
        return [
            Job(
                title=f"T{i}",
                company="C",
                url=f"https://x.example.com/{self.name}/{i}",
                source=self.name,
            )
            for i in range(self._jobs)
        ]

    def health_check(self) -> SourceHealth:
        if self._health_error:
            raise self._health_error
        return SourceHealth(name=self.name, status=HealthStatus.OK)


@pytest.fixture(autouse=True)
def _clear_cache() -> Iterator[None]:
    registry.discover_sources.cache_clear()
    yield
    registry.discover_sources.cache_clear()


def fake_modules(monkeypatch: pytest.MonkeyPatch, modules: dict[str, Any]) -> None:
    """Make discovery see ``modules`` (module name -> module object or exception)."""
    infos = [types.SimpleNamespace(name=n) for n in modules]
    monkeypatch.setattr(registry.pkgutil, "iter_modules", lambda path: infos)

    def fake_import(full_name: str) -> Any:
        value = modules[full_name.rsplit(".", 1)[1]]
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(registry.importlib, "import_module", fake_import)


def mod(source: object) -> types.SimpleNamespace:
    return types.SimpleNamespace(SOURCE=source)


def test_real_discovery_finds_demo_and_skips_private_and_registry() -> None:
    found = registry.discover_sources()
    assert "demo" in found
    assert list(found) == sorted(found)
    assert not any(name.startswith("_") or name == "registry" for name in found)


def test_discovery_skips_underscore_and_registry_and_sorts(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_modules(
        monkeypatch,
        {
            "_http": mod(FakeSource("hidden")),
            "registry": mod(FakeSource("hidden2")),
            "zeta": mod(FakeSource("zeta")),
            "alpha": mod(FakeSource("alpha")),
        },
    )
    assert list(registry.discover_sources()) == ["alpha", "zeta"]


def test_discovery_tolerates_broken_modules(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake_modules(
        monkeypatch,
        {
            "good": mod(FakeSource("good")),
            "broken": ImportError("no module named jobspy"),
            "nosource": types.SimpleNamespace(),
            "notasource": mod(object()),
        },
    )
    with caplog.at_level(logging.WARNING, logger="job_scout.sources.registry"):
        assert list(registry.discover_sources()) == ["good"]
    text = caplog.text
    assert "module=broken" in text
    assert "module=nosource" in text
    assert "module=notasource" in text


def test_discovery_keeps_first_duplicate(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    first, second = FakeSource("same"), FakeSource("same")
    fake_modules(monkeypatch, {"a": mod(first), "b": mod(second)})
    with caplog.at_level(logging.WARNING, logger="job_scout.sources.registry"):
        assert registry.discover_sources()["same"] is first
    assert "duplicate source" in caplog.text


def test_get_source_unknown_lists_valid_names(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_modules(monkeypatch, {"a": mod(FakeSource("alpha")), "b": mod(FakeSource("beta"))})
    assert registry.get_source("alpha").name == "alpha"
    with pytest.raises(ConfigError, match="Unknown source") as info:
        registry.get_source("nope")
    assert info.value.hint is not None
    assert "alpha, beta" in info.value.hint


def test_is_enabled_profile_override(sample_profile: Profile) -> None:
    on, off = FakeSource("on"), FakeSource("off", enabled=False)
    assert registry.is_enabled(on, sample_profile)
    assert not registry.is_enabled(off, sample_profile)
    forced = sample_profile.model_copy(update={"sources": {"off": SourceConfig(enabled=True)}})
    assert registry.is_enabled(off, forced)
    muted = sample_profile.model_copy(update={"sources": {"on": SourceConfig(enabled=False)}})
    assert not registry.is_enabled(on, muted)


def test_select_sources_default_and_explicit(
    monkeypatch: pytest.MonkeyPatch, sample_profile: Profile
) -> None:
    modules = {
        "a": mod(FakeSource("alpha")),
        "b": mod(FakeSource("beta", enabled=False)),
        "c": mod(FakeSource("gamma")),
    }
    fake_modules(monkeypatch, modules)
    assert [s.name for s in registry.select_sources(sample_profile)] == ["alpha", "gamma"]
    assert [s.name for s in registry.select_sources(sample_profile, ["beta", "alpha", "beta"])] == [
        "beta",
        "alpha",
    ]
    with pytest.raises(ConfigError):
        registry.select_sources(sample_profile, ["alpha", "missing"])


def test_fetch_all_isolates_failures_and_orders_by_name(
    sample_profile: Profile, caplog: pytest.LogCaptureFixture
) -> None:
    sources = [
        FakeSource("zeta", jobs=1),
        FakeSource("bad", error=SourceError("bad", "HTTP 503")),
        FakeSource("stub", error=NotImplementedError()),
        FakeSource("alpha", jobs=2),
    ]
    with caplog.at_level(logging.WARNING, logger="job_scout.sources.registry"):
        jobs, results = registry.fetch_all(sources, sample_profile)
    assert [j.source for j in jobs] == ["alpha", "alpha", "zeta"]
    by_name = {r.name: r for r in results}
    assert [r.name for r in results] == ["alpha", "bad", "stub", "zeta"]
    assert by_name["alpha"].ok and by_name["alpha"].job_count == 2
    assert not by_name["bad"].ok
    assert by_name["bad"].error is not None and "HTTP 503" in by_name["bad"].error
    assert by_name["stub"].error is not None and "NotImplementedError" in by_name["stub"].error
    assert "source failed source=bad" in caplog.text


def test_fetch_all_applies_limits(sample_profile: Profile) -> None:
    capped = sample_profile.model_copy(update={"sources": {"cfg": SourceConfig(max_results=3)}})
    sources = [FakeSource("cfg", jobs=10), FakeSource("free", jobs=10)]
    jobs, results = registry.fetch_all(sources, capped, limit=5)
    counts = {r.name: r.job_count for r in results}
    assert counts == {"cfg": 3, "free": 5}  # min(limit, max_results); default max_results is 50
    assert len(jobs) == 8
    _, unlimited = registry.fetch_all([FakeSource("free", jobs=10)], capped)
    assert unlimited[0].job_count == 10


def test_fetch_all_empty(sample_profile: Profile) -> None:
    assert registry.fetch_all([], sample_profile) == ([], [])
    assert registry.check_health([]) == []


def test_check_health_never_raises() -> None:
    sources = [
        FakeSource("fine"),
        FakeSource("boom", health_error=RuntimeError("kaput")),
        FakeSource("stub", health_error=NotImplementedError()),
    ]
    health = registry.check_health(sources)
    assert [h.name for h in health] == ["fine", "boom", "stub"]
    assert health[0].status is HealthStatus.OK
    assert health[1].status is HealthStatus.FAILING
    assert "kaput" in health[1].message
    assert health[2].status is HealthStatus.FAILING
