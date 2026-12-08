"""`job-scout sources`: --all flag and one-line health messages."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from job_scout import cli
from job_scout.cli import app
from job_scout.interfaces import HealthStatus, Job, Profile, SourceHealth
from job_scout.sources.registry import discover_sources

runner = CliRunner()


class _Fake:
    description = "fake"

    def __init__(self, name: str, *, default: bool, reason: str | None = None) -> None:
        self.name = name
        self.enabled_by_default = default
        self.disabled_reason = reason

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        return []

    def health_check(self) -> SourceHealth:
        return SourceHealth(name=self.name, status=HealthStatus.OK, message="fine")


@pytest.fixture(autouse=True)
def _fresh_registry() -> None:
    discover_sources.cache_clear()


def _invoke(tmp_path: Path, *args: str) -> str:
    result = runner.invoke(app, ["--profiles-dir", str(tmp_path), *args])
    assert result.exit_code == 0, result.output
    return str(result.output)


def test_all_flag_contacts_sources_that_are_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "discover_sources", lambda: {"d": _Fake("d", default=False)})
    assert "health: off" in _invoke(tmp_path, "sources")
    assert "health: ok: fine" in _invoke(tmp_path, "sources", "--all")
    assert "--all" in _invoke(tmp_path, "sources", "--help")


def test_health_message_stays_on_one_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "discover_sources", lambda: {"x": _Fake("x", default=True)})
    message = "HTTP 403 from site.example\nHint: the site may block automated access"
    health = SourceHealth(name="x", status=HealthStatus.FAILING, message=message)
    monkeypatch.setattr(cli, "check_health", lambda sources, **_: [health])
    lines = [ln for ln in _invoke(tmp_path, "sources").splitlines() if "health:" in ln]
    assert len(lines) == 1
    assert lines[0].strip() == (
        "health: FAILING: HTTP 403 from site.example - hint: the site may block automated access"
    )
