"""Tests for the doctor diagnostics."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

from job_scout import doctor
from job_scout.doctor import DoctorCheck, run_doctor
from job_scout.interfaces import LLMResponse

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("JOB_SCOUT_PROVIDER", "JOB_SCOUT_MODEL", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _no_playwright(monkeypatch: pytest.MonkeyPatch) -> None:
    """Doctor tests never start Playwright, whether or not the extra is installed."""
    from job_scout.apply import browser

    monkeypatch.setattr(browser, "playwright_available", lambda: False)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A profiles root with a clean copy of ``_example``."""
    target = tmp_path / "profiles"
    target.mkdir()
    for name in ("cv.md", "profile.yaml", ".env.example"):
        (target / "_example").mkdir(exist_ok=True)
        shutil.copyfile(REPO_ROOT / "profiles" / "_example" / name, target / "_example" / name)
    return target


def _by_name(checks: list[DoctorCheck]) -> dict[str, DoctorCheck]:
    return {c.name: c for c in checks}


def _make_profile(root: Path, name: str = "amy") -> Path:
    directory = root / name
    shutil.copytree(root / "_example", directory)
    return directory


def test_healthy_setup_has_no_failures(root: Path) -> None:
    (_make_profile(root) / "cv.md").write_text("My own CV. Python, SQL.\n", encoding="utf-8")
    checks = run_doctor(root, "amy", check_network=False)
    assert not [c for c in checks if c.status == "fail"], checks
    by_name = _by_name(checks)
    assert by_name["python"].status == "ok"
    assert by_name["dependencies"].status == "ok"
    assert by_name["amy: profile.yaml"].status == "ok"
    assert by_name["amy: cv.md"].status == "ok"
    assert by_name["amy: AI provider"].status == "warn"
    assert "demo mode" in by_name["amy: AI provider"].message
    assert by_name["amy: .env"].status == "warn"
    assert "network" not in by_name


def test_example_cv_copy_is_a_warning_but_the_example_itself_is_not(root: Path) -> None:
    _make_profile(root)
    checks = _by_name(run_doctor(root, check_network=False))
    assert checks["amy: cv.md"].status == "warn"
    assert "still the example CV" in checks["amy: cv.md"].message
    assert "paste your own" in checks["amy: cv.md"].message
    example = _by_name(run_doctor(root, "_example", check_network=False))
    assert example["_example: cv.md"].status == "ok"


def test_all_profiles_are_checked_when_none_is_named(root: Path) -> None:
    _make_profile(root, "amy")
    _make_profile(root, "bob")
    names = {c.name for c in run_doctor(root, check_network=False)}
    assert "amy: cv.md" in names
    assert "bob: cv.md" in names


def test_no_profiles_yet_is_a_warning(root: Path) -> None:
    by_name = _by_name(run_doctor(root, check_network=False))
    assert by_name["profiles"].status == "warn"
    assert "job-scout init" in by_name["profiles"].message


def test_missing_profiles_root_fails(tmp_path: Path) -> None:
    checks = _by_name(run_doctor(tmp_path / "nowhere", check_network=False))
    assert checks["profiles folder"].status == "fail"
    assert "--profiles-dir" in checks["profiles folder"].message


def test_missing_example_is_a_warning(tmp_path: Path) -> None:
    checks = _by_name(run_doctor(tmp_path, check_network=False))
    assert checks["profiles folder"].status == "warn"


def test_unknown_profile_fails_with_fix(root: Path) -> None:
    checks = _by_name(run_doctor(root, "ghost", check_network=False))
    assert checks["profile ghost"].status == "fail"
    assert "job-scout init ghost" in checks["profile ghost"].message


def test_invalid_profile_name_fails(root: Path) -> None:
    checks = _by_name(run_doctor(root, "../etc", check_network=False))
    assert checks["profile ../etc"].status == "fail"


def test_empty_cv_and_bad_yaml_fail(root: Path) -> None:
    directory = _make_profile(root)
    (directory / "cv.md").write_text("   \n", encoding="utf-8")
    (directory / "profile.yaml").write_text("target_titles: []\nzzz: 1\n", encoding="utf-8")
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    assert checks["amy: cv.md"].status == "fail"
    assert "empty" in checks["amy: cv.md"].message
    assert checks["amy: profile.yaml"].status == "fail"
    assert "zzz" in checks["amy: profile.yaml"].message


def test_missing_env_file_warns(root: Path) -> None:
    _make_profile(root)
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    assert checks["amy: .env"].status == "warn"
    assert ".env.example" in checks["amy: .env"].message


def test_env_file_present_is_ok(root: Path) -> None:
    directory = _make_profile(root)
    shutil.copyfile(directory / ".env.example", directory / ".env")
    assert _by_name(run_doctor(root, "amy", check_network=False))["amy: .env"].status == "ok"


def test_real_provider_without_key_fails_without_printing_secrets(root: Path) -> None:
    directory = _make_profile(root)
    (directory / ".env").write_text("JOB_SCOUT_PROVIDER=anthropic\n", encoding="utf-8")
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    assert checks["amy: settings"].status == "fail"
    assert "ANTHROPIC_API_KEY" in checks["amy: settings"].message


def test_real_provider_with_key_is_ok_and_key_is_not_shown(root: Path) -> None:
    directory = _make_profile(root)
    (directory / ".env").write_text(
        "JOB_SCOUT_PROVIDER=anthropic\nANTHROPIC_API_KEY=sk-ant-very-secret-value\n",
        encoding="utf-8",
    )
    checks = run_doctor(root, "amy", check_network=False)
    provider = _by_name(checks)["amy: AI provider"]
    assert provider.status == "ok"
    assert "API key set" in provider.message
    assert all("very-secret" not in c.message for c in checks)


def test_unknown_provider_name_fails(root: Path) -> None:
    directory = _make_profile(root)
    (directory / ".env").write_text("JOB_SCOUT_PROVIDER=skynet\n", encoding="utf-8")
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    assert checks["amy: settings"].status == "fail"


def test_ollama_needs_no_key(root: Path) -> None:
    directory = _make_profile(root)
    (directory / ".env").write_text("JOB_SCOUT_PROVIDER=ollama\n", encoding="utf-8")
    provider = _by_name(run_doctor(root, "amy", check_network=False))["amy: AI provider"]
    assert provider.status == "ok"
    assert "no key needed" in provider.message


def test_missing_dependency_fails(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "_module_available", lambda name: name != "bs4")
    checks = _by_name(run_doctor(root, check_network=False))
    assert checks["dependencies"].status == "fail"
    assert "beautifulsoup4" in checks["dependencies"].message
    assert checks["jobspy"].status == "ok"


def test_jobspy_missing_is_only_a_warning(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "_module_available", lambda name: name != "jobspy")
    checks = _by_name(run_doctor(root, check_network=False))
    assert checks["jobspy"].status == "warn"
    assert "uv sync --extra jobspy" in checks["jobspy"].message


def test_litellm_missing_is_warn_for_mock_and_fail_for_real_provider(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(doctor, "_module_available", lambda name: name != "litellm")
    directory = _make_profile(root)
    assert _by_name(run_doctor(root, "amy", check_network=False))["litellm"].status == "warn"
    (directory / ".env").write_text("JOB_SCOUT_PROVIDER=ollama\n", encoding="utf-8")
    assert _by_name(run_doctor(root, "amy", check_network=False))["litellm"].status == "fail"


def test_old_python_fails(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "version_info", (3, 9, 0, "final", 0))
    assert _by_name(run_doctor(root, check_network=False))["python"].status == "fail"


def test_old_sqlite_fails(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor.sqlite3, "sqlite_version_info", (3, 8, 0))
    assert _by_name(run_doctor(root, check_network=False))["sqlite"].status == "fail"


def test_unwritable_data_folder_fails(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _make_profile(root)
    monkeypatch.setattr(doctor.os, "access", lambda path, mode: False)
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    assert checks["amy: data folder"].status == "fail"


def test_network_ok_warn_and_server_error(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(doctor, "_probe_network", lambda url, timeout_s: 200)
    assert _by_name(run_doctor(root))["network"].status == "ok"
    monkeypatch.setattr(doctor, "_probe_network", lambda url, timeout_s: 503)
    assert _by_name(run_doctor(root))["network"].status == "warn"

    def offline(url: str, timeout_s: float) -> int:
        raise OSError("no route")

    monkeypatch.setattr(doctor, "_probe_network", offline)
    result = _by_name(run_doctor(root))["network"]
    assert result.status == "warn"
    assert "Cannot reach" in result.message


def test_real_network_probe_is_blocked_in_tests() -> None:
    with pytest.raises(Exception, match="blocked"):
        doctor._probe_network("https://pypi.org/simple/", 1.0)


def test_llm_ping_with_mock_provider(root: Path) -> None:
    _make_profile(root)
    checks = _by_name(run_doctor(root, "amy", check_network=False, check_llm=True))
    assert checks["amy: AI ping"].status == "ok"


def test_llm_ping_failure_is_redacted(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = _make_profile(root)
    (directory / ".env").write_text("JOB_SCOUT_PROVIDER=ollama\n", encoding="utf-8")

    class Broken:
        name = "ollama"
        model = "ollama/x"

        def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
            raise RuntimeError("auth failed for sk-abcdefghijklmnop")

    monkeypatch.setattr("job_scout.llm.get_provider", lambda settings: Broken())
    checks = _by_name(run_doctor(root, "amy", check_network=False, check_llm=True))
    ping = checks["amy: AI ping"]
    assert ping.status == "fail"
    assert "sk-abcdefghijklmnop" not in ping.message
    assert "***" in ping.message


def test_llm_ping_without_profile_is_skipped(root: Path) -> None:
    checks = _by_name(run_doctor(root, check_network=False, check_llm=True))
    assert checks["AI ping"].status == "warn"


def test_llm_ping_is_not_run_when_settings_fail(root: Path) -> None:
    directory = _make_profile(root)
    (directory / ".env").write_text("JOB_SCOUT_PROVIDER=anthropic\n", encoding="utf-8")
    names = _by_name(run_doctor(root, "amy", check_network=False, check_llm=True))
    assert "amy: AI ping" not in names


def _set_remote_from(directory: Path, value: str | None) -> None:
    path = directory / "profile.yaml"
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if "remote_from" not in ln]
    if value is not None:
        lines.append(f"remote_from: {value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_remote_from_missing_warns_when_remote_jobs_are_wanted(root: Path) -> None:
    _set_remote_from(_make_profile(root), None)
    checks = _by_name(run_doctor(root, "amy", check_network=False))
    check = checks["amy: remote_from"]
    assert check.status == "warn"
    assert "remote_from: <your country code>" in check.message


def test_remote_from_set_has_no_warning(root: Path) -> None:
    _set_remote_from(_make_profile(root), "MA")
    assert "amy: remote_from" not in _by_name(run_doctor(root, "amy", check_network=False))


def test_remote_from_not_needed_without_remote_jobs(root: Path) -> None:
    import yaml

    directory = _make_profile(root)
    path = directory / "profile.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data.pop("remote_from", None)
    data["remote_types"] = ["onsite", "hybrid"]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert "amy: remote_from" not in _by_name(run_doctor(root, "amy", check_network=False))


# --------------------------------------------------------------------------- apply assistant


def test_apply_extra_missing_is_only_a_warning(root: Path) -> None:
    check = _by_name(run_doctor(root, "_example", check_network=False))["apply extra"]
    assert check.status == "warn"
    assert "uv sync --extra apply && uv run playwright install chromium" in check.message


def test_apply_extra_without_chromium_warns(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from job_scout.apply import browser

    monkeypatch.setattr(browser, "playwright_available", lambda: True)
    monkeypatch.setattr(browser, "chromium_installed", lambda: False)
    check = _by_name(run_doctor(root, "_example", check_network=False))["apply extra"]
    assert check.status == "warn" and "playwright install chromium" in check.message


def test_apply_extra_fully_installed_is_ok(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from job_scout.apply import browser

    monkeypatch.setattr(browser, "playwright_available", lambda: True)
    monkeypatch.setattr(browser, "chromium_installed", lambda: True)
    assert _by_name(run_doctor(root, "_example", check_network=False))["apply extra"].status == "ok"


def test_answers_yaml_states(root: Path) -> None:
    example = root / "_example" / "answers.yaml"
    shutil.copyfile(REPO_ROOT / "profiles" / "_example" / "answers.yaml", example)
    amy = _make_profile(root)
    (amy / "cv.md").write_text("My own CV.\n", encoding="utf-8")
    label = "amy: answers.yaml"

    def state() -> DoctorCheck:
        return _by_name(run_doctor(root, "amy", check_network=False))[label]

    assert "still the fictional example" in state().message and state().status == "warn"
    (amy / "answers.yaml").write_text(
        "full_name: Amy Real\nemail: amy@example.org\n", encoding="utf-8"
    )
    assert state().status == "ok"
    (amy / "answers.yaml").write_text("full_name: Amy\nbogus: 1\n", encoding="utf-8")
    assert state().status == "fail"
    (amy / "answers.yaml").unlink()
    assert state().status == "warn" and "not found" in state().message
    assert (
        _by_name(run_doctor(root, "_example", check_network=False))["_example: answers.yaml"].status
        == "ok"
    )
