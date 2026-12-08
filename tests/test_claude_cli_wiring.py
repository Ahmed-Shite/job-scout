"""Config and doctor tests for the ``claude-cli`` provider (no real CLI, no network)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from job_scout.config import load_settings
from job_scout.doctor import DoctorCheck, run_doctor
from job_scout.interfaces import ProviderName

REPO_ROOT = Path(__file__).resolve().parent.parent
_MODULE = "job_scout.llm.claude_cli_provider"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("JOB_SCOUT_PROVIDER", "JOB_SCOUT_MODEL", "CLAUDE_CLI_PATH"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A profiles root with a ``claude-cli`` profile named ``amy``."""
    target = tmp_path / "profiles"
    amy = target / "amy"
    amy.mkdir(parents=True)
    for name in ("cv.md", "profile.yaml"):
        shutil.copyfile(REPO_ROOT / "profiles" / "_example" / name, amy / name)
    (amy / "cv.md").write_text("My own CV. Python, SQL.\n", encoding="utf-8")
    (amy / ".env").write_text("JOB_SCOUT_PROVIDER=claude-cli\n", encoding="utf-8")
    return target


def _by_name(checks: list[DoctorCheck]) -> dict[str, DoctorCheck]:
    return {c.name: c for c in checks}


def test_claude_cli_needs_no_api_key_and_defaults_to_haiku() -> None:
    settings = load_settings(None, {"JOB_SCOUT_PROVIDER": "claude-cli"})
    assert settings.provider is ProviderName.CLAUDE_CLI
    assert settings.model == "claude-cli/haiku"
    assert settings.api_key is None
    assert settings.claude_cli_path is None


def test_claude_cli_path_and_model_override() -> None:
    settings = load_settings(
        None,
        {
            "JOB_SCOUT_PROVIDER": "Claude-CLI",
            "JOB_SCOUT_MODEL": "sonnet",
            "CLAUDE_CLI_PATH": "/opt/claude",
        },
    )
    assert settings.model == "sonnet"
    assert settings.claude_cli_path == "/opt/claude"


def test_doctor_reports_binary_and_version(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(f"{_MODULE}.shutil.which", lambda name: "/fake/bin/claude")
    monkeypatch.setattr(f"{_MODULE}.claude_cli_version", lambda binary: "2.1.0 (Claude Code)")
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    assert checks["amy: AI provider"].status == "ok"
    assert "2.1.0" in checks["amy: AI provider"].message


def test_doctor_fails_when_binary_is_missing(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(f"{_MODULE}.shutil.which", lambda name: None)
    check = _by_name(run_doctor(root, "amy", check_network=False))["amy: AI provider"]
    assert check.status == "fail"
    assert "Claude Code" in check.message


def test_doctor_live_ping_uses_the_provider(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(f"{_MODULE}.shutil.which", lambda name: "/fake/bin/claude")
    monkeypatch.setattr(f"{_MODULE}.claude_cli_version", lambda binary: "2.1.0")
    payload = '{"is_error": false, "result": "OK", "usage": {}}'
    monkeypatch.setattr(
        subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 0, payload, "")
    )
    checks = _by_name(run_doctor(root, "amy", check_network=False, check_llm=True))
    assert checks["amy: AI ping"].status == "ok"
    assert "claude-cli" in checks["amy: AI ping"].message
