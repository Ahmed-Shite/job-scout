"""Environment diagnostics (WP9a)."""

from __future__ import annotations

import importlib.util
import logging
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from job_scout.apply.answers import is_example_answers, load_answers
from job_scout.config import load_settings
from job_scout.interfaces import (
    ApplyError,
    JobScoutError,
    ProfileError,
    ProfilePaths,
    ProviderName,
    RemoteType,
    Settings,
)
from job_scout.logging_setup import redact
from job_scout.profile_loader import (
    EXAMPLE_PROFILE,
    list_profiles,
    load_profile_yaml,
    read_cv,
    validate_profile_name,
)

logger = logging.getLogger(__name__)

MIN_PYTHON = (3, 11)
MIN_SQLITE = (3, 24, 0)  # upsert (ON CONFLICT DO UPDATE) support
CORE_MODULES: tuple[tuple[str, str], ...] = (
    ("typer", "typer"),
    ("pydantic", "pydantic"),
    ("httpx", "httpx"),
    ("jinja2", "jinja2"),
    ("yaml", "pyyaml"),
    ("dotenv", "python-dotenv"),
    ("bs4", "beautifulsoup4"),
)
NETWORK_URL = "https://pypi.org/simple/"
NETWORK_TIMEOUT_S = 5.0


@dataclass
class DoctorCheck:
    """One diagnostic result."""

    name: str
    status: Literal["ok", "warn", "fail"]
    message: str


def _module_available(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _probe_network(url: str, timeout_s: float) -> int:
    """HTTP status of a GET to ``url`` (the body is not downloaded)."""
    with httpx.stream("GET", url, timeout=timeout_s, follow_redirects=True) as response:
        return response.status_code


def _check_python() -> DoctorCheck:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info[:2] >= MIN_PYTHON:
        return DoctorCheck("python", "ok", f"Python {version}")
    return DoctorCheck(
        "python", "fail", f"Python {version} is too old; job-scout needs 3.11 or newer."
    )


def _check_core_dependencies() -> list[DoctorCheck]:
    missing = [package for module, package in CORE_MODULES if not _module_available(module)]
    if missing:
        return [
            DoctorCheck(
                "dependencies",
                "fail",
                f"Missing packages: {', '.join(missing)}. Fix: run `uv sync` "
                "(or `pip install -e .`).",
            )
        ]
    return [DoctorCheck("dependencies", "ok", "core packages are installed")]


def _check_litellm(settings: Settings | None) -> DoctorCheck:
    needed = settings is not None and settings.provider not in (
        ProviderName.MOCK,
        ProviderName.CLAUDE_CLI,
    )
    if _module_available("litellm"):
        return DoctorCheck("litellm", "ok", "litellm is installed")
    fix = "Fix: run `uv sync`."
    if needed:
        return DoctorCheck(
            "litellm", "fail", f"litellm is missing but your provider needs it. {fix}"
        )
    return DoctorCheck(
        "litellm", "warn", f"litellm is missing (needed for real AI providers). {fix}"
    )


def _check_jobspy() -> DoctorCheck:
    if _module_available("jobspy"):
        return DoctorCheck("jobspy", "ok", "python-jobspy is installed (LinkedIn/Indeed source)")
    return DoctorCheck(
        "jobspy",
        "warn",
        "python-jobspy is not installed, so the jobspy source is off. "
        "Optional: install with `uv sync --extra jobspy`.",
    )


def _check_apply() -> DoctorCheck:
    """Warn-only: the optional apply assistant needs Playwright and its Chromium."""
    from job_scout.apply.browser import INSTALL_HINT, chromium_installed, playwright_available

    if not playwright_available():
        return DoctorCheck(
            "apply extra",
            "warn",
            f"Playwright is not installed, so `job-scout apply` cannot open a browser. "
            f"Optional: {INSTALL_HINT}",
        )
    if not chromium_installed():
        return DoctorCheck(
            "apply extra",
            "warn",
            "Playwright is installed but Chromium is not. Fix: uv run playwright install chromium",
        )
    return DoctorCheck("apply extra", "ok", "Playwright and Chromium are installed")


def _check_answers(paths: ProfilePaths, name: str) -> DoctorCheck:
    label = f"{name}: answers.yaml"
    if not paths.answers.is_file():
        return DoctorCheck(
            label,
            "warn",
            "not found (only `job-scout apply` needs it). Fix: copy "
            f"profiles/{EXAMPLE_PROFILE}/answers.yaml to {paths.answers} and edit it.",
        )
    example = paths.root.parent / EXAMPLE_PROFILE / "answers.yaml"
    if name != EXAMPLE_PROFILE and is_example_answers(paths.answers, example):
        return DoctorCheck(
            label,
            "warn",
            f"still the fictional example answers. Fix: put your own details in {paths.answers}.",
        )
    try:
        load_answers(paths.answers)
    except ApplyError as exc:
        return DoctorCheck(label, "fail", _one_line(exc))
    return DoctorCheck(label, "ok", "valid")


def _check_sqlite() -> DoctorCheck:
    version = sqlite3.sqlite_version
    if sqlite3.sqlite_version_info >= MIN_SQLITE:
        return DoctorCheck("sqlite", "ok", f"SQLite {version}")
    return DoctorCheck(
        "sqlite", "fail", f"SQLite {version} is too old (needs 3.24+). Use a newer Python build."
    )


def _check_profiles_root(profiles_root: Path) -> DoctorCheck:
    if not profiles_root.is_dir():
        return DoctorCheck(
            "profiles folder",
            "fail",
            f"{profiles_root} does not exist. Fix: run from the job-scout folder, or use "
            "--profiles-dir / JOB_SCOUT_PROFILES_DIR.",
        )
    if not (profiles_root / EXAMPLE_PROFILE).is_dir():
        return DoctorCheck(
            "profiles folder",
            "warn",
            f"{profiles_root} has no {EXAMPLE_PROFILE}/ folder, so `job-scout init` will not work.",
        )
    return DoctorCheck("profiles folder", "ok", str(profiles_root))


def _is_example_cv(paths: ProfilePaths, name: str) -> bool:
    """True when ``cv.md`` is byte-identical to the example profile's (and this is not it)."""
    example = paths.root.parent / EXAMPLE_PROFILE / "cv.md"
    if name == EXAMPLE_PROFILE or not example.is_file():
        return False
    try:
        return paths.cv.read_bytes() == example.read_bytes()
    except OSError:
        return False


def _check_cv(paths: ProfilePaths, label: str) -> DoctorCheck:
    try:
        text = read_cv(paths.cv)
    except ProfileError as exc:
        return DoctorCheck(f"{label}: cv.md", "fail", _one_line(exc))
    if _is_example_cv(paths, label):
        return DoctorCheck(
            f"{label}: cv.md",
            "warn",
            f"this is still the example CV ({len(text.split())} words). Fix: paste your own "
            f"CV into {paths.cv}.",
        )
    return DoctorCheck(f"{label}: cv.md", "ok", f"{len(text.split())} words")


def _check_profile_yaml(paths: ProfilePaths, name: str) -> DoctorCheck:
    label = f"{name}: profile.yaml"
    try:
        profile = load_profile_yaml(paths.root, name)
    except ProfileError as exc:
        return DoctorCheck(label, "fail", _one_line(exc, keep_lines=True))
    return DoctorCheck(label, "ok", f"valid ({len(profile.target_titles)} target titles)")


def _check_remote_from(paths: ProfilePaths, name: str) -> DoctorCheck | None:
    """Warn when remote jobs are wanted but ``remote_from`` is unset (region limits ignored)."""
    try:
        profile = load_profile_yaml(paths.root, name)
    except ProfileError:
        return None  # the profile.yaml check already reports this
    if RemoteType.REMOTE not in profile.remote_types or profile.remote_from is not None:
        return None
    return DoctorCheck(
        f"{name}: remote_from",
        "warn",
        "remote jobs are wanted but remote_from is not set, so jobs limited to other "
        "countries ('US only', 'Americas', ...) are not filtered out. Fix: add "
        "'remote_from: <your country code>' (for example MA) to profile.yaml.",
    )


def _check_env_file(paths: ProfilePaths, label: str) -> DoctorCheck:
    if paths.env.is_file():
        return DoctorCheck(f"{label}: .env", "ok", "found")
    return DoctorCheck(
        f"{label}: .env",
        "warn",
        f"{paths.env} not found; the free mock AI will be used. "
        "Fix: copy .env.example to .env and choose a provider.",
    )


def _check_provider(settings: Settings, label: str) -> DoctorCheck:
    name = f"{label}: AI provider"
    if settings.provider is ProviderName.MOCK:
        return DoctorCheck(
            name,
            "warn",
            "provider is mock (demo mode): scores are fake. Fix: set JOB_SCOUT_PROVIDER "
            "and its API key in .env for real scoring.",
        )
    if settings.provider is ProviderName.CLAUDE_CLI:
        return _check_claude_cli(settings, name)
    key = "no key needed" if settings.api_key is None else "API key set"
    return DoctorCheck(name, "ok", f"{settings.provider.value} / {settings.model}, {key}")


def _check_claude_cli(settings: Settings, name: str) -> DoctorCheck:
    from job_scout.llm.claude_cli_provider import claude_cli_version, find_claude_binary

    binary = find_claude_binary(settings.claude_cli_path)
    if binary is None:
        return DoctorCheck(
            name,
            "fail",
            "provider is claude-cli but the `claude` command was not found. Fix: install "
            "Claude Code and run `claude` once to log in (or set CLAUDE_CLI_PATH).",
        )
    version = claude_cli_version(binary) or "version unknown"
    return DoctorCheck(
        name,
        "ok",
        f"claude-cli / {settings.model}, Claude Code {version} at {binary} "
        "(login not checked; use --check-llm to test it)",
    )


def _check_writable(paths: ProfilePaths, label: str) -> DoctorCheck:
    target = paths.data_dir if paths.data_dir.is_dir() else paths.root
    if os.access(target, os.W_OK):
        return DoctorCheck(f"{label}: data folder", "ok", f"{paths.data_dir} is writable")
    return DoctorCheck(
        f"{label}: data folder",
        "fail",
        f"{target} is not writable. Fix: check the folder permissions.",
    )


def _check_network() -> DoctorCheck:
    try:
        status = _probe_network(NETWORK_URL, NETWORK_TIMEOUT_S)
    except Exception as exc:  # any failure is only a warning
        return DoctorCheck(
            "network",
            "warn",
            f"Cannot reach {NETWORK_URL} ({type(exc).__name__}). Job sources and cloud AI "
            "need internet; check your connection or proxy.",
        )
    if status >= 500:
        return DoctorCheck("network", "warn", f"{NETWORK_URL} answered HTTP {status}")
    return DoctorCheck("network", "ok", "internet reachable")


def _check_llm_ping(settings: Settings, label: str) -> DoctorCheck:
    from job_scout.llm import get_provider

    name = f"{label}: AI ping"
    try:
        provider = get_provider(settings)
        reply = provider.complete("Answer with one word.", "Reply with the word: OK")
    except Exception as exc:  # report any provider failure as a failed check
        return DoctorCheck(name, "fail", redact(_one_line(exc)))
    return DoctorCheck(name, "ok", f"{provider.name} answered ({len(reply.text)} characters)")


def _one_line(exc: Exception, *, keep_lines: bool = False) -> str:
    text = str(exc)
    return text if keep_lines else " ".join(text.split())


def _load_settings_check(paths: ProfilePaths, label: str) -> tuple[Settings | None, DoctorCheck]:
    try:
        settings = load_settings(paths.env)
    except JobScoutError as exc:
        return None, DoctorCheck(f"{label}: settings", "fail", _one_line(exc))
    return settings, _check_provider(settings, label)


def _check_profile(
    profiles_root: Path, name: str, *, check_llm: bool
) -> tuple[list[DoctorCheck], Settings | None]:
    try:
        validate_profile_name(name)
    except ProfileError as exc:
        return [DoctorCheck(f"profile {name}", "fail", _one_line(exc))], None
    paths = ProfilePaths.for_root(profiles_root / name)
    if not paths.root.is_dir():
        known = ", ".join(list_profiles(profiles_root)) or "none yet"
        message = f"{paths.root} not found (existing: {known}). Fix: job-scout init {name}"
        return [DoctorCheck(f"profile {name}", "fail", message)], None
    checks = [_check_profile_yaml(paths, name)]
    remote_warning = _check_remote_from(paths, name)
    if remote_warning is not None:
        checks.append(remote_warning)
    checks.append(_check_cv(paths, name))
    checks.append(_check_env_file(paths, name))
    checks.append(_check_answers(paths, name))
    settings, settings_check = _load_settings_check(paths, name)
    checks.append(settings_check)
    checks.append(_check_writable(paths, name))
    if check_llm and settings is not None:
        checks.append(_check_llm_ping(settings, name))
    return checks, settings


def _profiles_to_check(profiles_root: Path, profile_name: str | None) -> list[str]:
    return [profile_name] if profile_name else list_profiles(profiles_root)


def run_doctor(
    profiles_root: Path,
    profile_name: str | None = None,
    *,
    check_network: bool = True,
    check_llm: bool = False,
) -> list[DoctorCheck]:
    """Run every diagnostic check and return the results."""
    checks: list[DoctorCheck] = [_check_python(), *_check_core_dependencies()]
    profile_checks: list[DoctorCheck] = []
    first_settings: Settings | None = None
    names = _profiles_to_check(profiles_root, profile_name)
    for name in names:
        found, settings = _check_profile(profiles_root, name, check_llm=check_llm)
        profile_checks.extend(found)
        first_settings = first_settings or settings
    checks.append(_check_litellm(first_settings))
    checks.extend(
        [_check_jobspy(), _check_apply(), _check_sqlite(), _check_profiles_root(profiles_root)]
    )
    if not names and profiles_root.is_dir():
        checks.append(
            DoctorCheck("profiles", "warn", "No profiles yet. Fix: job-scout init <yourname>")
        )
    checks.extend(profile_checks)
    if check_llm and profile_name is None:
        checks.append(DoctorCheck("AI ping", "warn", "Skipped: add --profile NAME to test the AI."))
    if check_network:
        checks.append(_check_network())
    logger.debug("doctor finished checks=%d", len(checks))
    return checks
