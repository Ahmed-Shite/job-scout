"""Tests for scripts/check_private_files.py (loaded by path; it is not a package)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_private_files.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_private_files", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = _load()


@pytest.mark.parametrize(
    "path",
    [
        "profiles/_example/cv.md",
        "profiles/_example/profile.yaml",
        "profiles/_example/answers.yaml",
        "profiles/_example/.env.example",
        "src/x.py",
        "tests/fixtures/rekrute/listing.html",
        "tests/fixtures/profiles/alice/cv.md",
        "tests/fixtures/CV.md",
        "tests/fixtures/apply/answers.yaml",
        "docs/profile_notes.md",
        ".env.example",
    ],
)
def test_allowed_paths_pass(path: str) -> None:
    assert guard.main([path]) == 0


@pytest.mark.parametrize(
    "path",
    [
        "profiles/alice/cv.md",
        "profiles/alice/profile.yaml",
        "profiles/alice/.env",
        ".env",
        "src/deep/.env",
        "profiles/bob/data/jobs.db",
        "profiles/_example/.env",
        "profiles/_example/data/jobs.db",
        "profiles/_example/reports/latest.html",
        "stray.db",
        "./profiles/alice/cv.md",
        "profiles\\alice\\cv.md",
        "backup/profiles/alice/cv.md",
        "docs/profiles/notes.md",
        "backup/profiles/alice/profile.yaml",
        "backup/profiles/_example/.env",
        "backup/profiles/_example/data/jobs.db",
        "cv.md",
        "CV.md",
        "docs/My/Cv.MD",
        "profiles/alice/CV.md",
        "profiles/alice/answers.yaml",
        "profiles/alice/data/browser/Default/Cookies",
        "profiles/_example/data/browser/Local State",
        "answers.yaml",
        "Answers.YAML",
        "docs/answers.yml",
        "backup/profiles/alice/answers.yaml",
        "backup/profiles/_example/answers.yaml/../data/jobs.db",
    ],
)
def test_blocked_paths_fail(path: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert guard.main([path]) == 1
    err = capsys.readouterr().err
    assert path in err
    assert f"git restore --staged {path}" in err


def test_message_names_only_offenders(capsys: pytest.CaptureFixture[str]) -> None:
    code = guard.main(["src/x.py", "profiles/alice/cv.md", "profiles/_example/cv.md", ".env"])
    assert code == 1
    err = capsys.readouterr().err
    assert "profiles/alice/cv.md" in err
    assert ".env" in err
    assert "src/x.py" not in err
    assert "profiles/_example/cv.md" not in err


def test_no_args_checks_staged_files(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "_staged_files", lambda: ["profiles/alice/cv.md"])
    assert guard.main([]) == 1
    monkeypatch.setattr(guard, "_staged_files", lambda: ["src/x.py"])
    assert guard.main([]) == 0


def test_answers_guard_message_names_the_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert guard.main(["docs/answers.yaml", "profiles/_example/answers.yaml"]) == 1
    err = capsys.readouterr().err
    assert "docs/answers.yaml" in err and "answers file" in err
    assert "profiles/_example/answers.yaml  (" not in err


def test_gitignore_and_dockerignore_treat_answers_like_the_other_private_files() -> None:
    root = Path(__file__).resolve().parent.parent
    git_lines = (root / ".gitignore").read_text(encoding="utf-8").splitlines()
    docker_lines = (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    for lines in (git_lines, docker_lines):
        assert any(line.endswith("answers.yaml") and not line.startswith("!") for line in lines)
        assert "!profiles/_example/answers.yaml" in lines
    assert "**/data/browser" in docker_lines
    assert "profiles/*" in git_lines and "profiles/*" in docker_lines
