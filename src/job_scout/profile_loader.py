"""Find, validate, load and scaffold profiles (WP9a)."""

from __future__ import annotations

import logging
import os
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from job_scout.interfaces import LoadedProfile, Profile, ProfileError, ProfilePaths, Source
from job_scout.sources.registry import discover_sources

logger = logging.getLogger(__name__)

PROFILE_NAME_RE: re.Pattern[str] = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

EXAMPLE_PROFILE = "_example"
PROFILES_DIR_ENV = "JOB_SCOUT_PROFILES_DIR"

_SOURCES_HEADER = re.compile(r"^sources:\s*(?:#.*)?$")
_SOURCE_NAME_LINE = re.compile(r"^  ([A-Za-z0-9_]+):\s*(?:#.*)?$")
_ENABLED_LINE = re.compile(r"^(    enabled:\s*)(?:true|false)(\s*(?:#.*)?)$")


def resolve_profiles_root(cli_value: Path | None = None) -> Path:
    """Profiles root: CLI value, else JOB_SCOUT_PROFILES_DIR, else ``./profiles``."""
    if cli_value is not None:
        return cli_value.expanduser()
    from_env = os.environ.get(PROFILES_DIR_ENV, "").strip()
    return Path(from_env).expanduser() if from_env else Path("profiles")


def validate_profile_name(name: str) -> str:
    """Return ``name`` if valid (or ``_example``); raise ``ProfileError`` otherwise."""
    if name == EXAMPLE_PROFILE or PROFILE_NAME_RE.fullmatch(name):
        return name
    raise ProfileError(
        f"Invalid profile name {name!r}.",
        hint="Use lowercase letters, digits, '-' or '_' (1-40 characters, starting with a "
        "letter or digit), for example 'yourname'.",
    )


def list_profiles(profiles_root: Path) -> list[str]:
    """Names of the profile directories under ``profiles_root`` (excluding ``_example``)."""
    if not profiles_root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in profiles_root.iterdir()
        if entry.is_dir() and PROFILE_NAME_RE.fullmatch(entry.name)
    )


def _profile_dir(name: str, profiles_root: Path) -> Path:
    """Directory of an existing profile; raises ``ProfileError`` when it is missing."""
    validate_profile_name(name)
    directory = profiles_root / name
    if directory.is_dir():
        return directory
    existing = list_profiles(profiles_root)
    known = f"Existing profiles: {', '.join(existing)}. " if existing else ""
    raise ProfileError(
        f"Profile {name!r} not found in {profiles_root}.",
        hint=f"{known}Create one with: job-scout init {name}",
    )


def _format_validation_error(error: ValidationError) -> str:
    lines = []
    for item in error.errors():
        field = ".".join(str(part) for part in item["loc"]) or "(whole file)"
        lines.append(f"  - {field}: {item['msg']}")
    return "\n".join(lines)


def _read_yaml_mapping(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ProfileError(
            f"profile.yaml not found at {path}.",
            hint="Copy profiles/_example/profile.yaml there, or run: job-scout init <name>",
        )
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ProfileError(
            f"{path.name} is not valid YAML: {exc}", hint=f"Fix the syntax in {path}"
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ProfileError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileError(
            f"{path.name} must contain a list of settings (key: value), not a bare value.",
            hint="See profiles/_example/profile.yaml for the expected layout.",
        )
    return data


def load_profile_yaml(profile_dir: Path, name: str) -> Profile:
    """Parse and validate ``<profile_dir>/profile.yaml``; errors name the bad field."""
    path = profile_dir / "profile.yaml"
    data = _read_yaml_mapping(path)
    data["name"] = name
    try:
        return Profile.model_validate(data)
    except ValidationError as exc:
        raise ProfileError(
            f"{path.name} has problems:\n{_format_validation_error(exc)}",
            hint=f"Edit {path} (see profiles/_example/profile.yaml and ARCHITECTURE.md 6.1).",
        ) from exc


def read_cv(path: Path) -> str:
    """Read ``cv.md``; raises ``ProfileError`` when it is missing or empty."""
    if not path.is_file():
        raise ProfileError(
            f"cv.md not found at {path}.", hint="Paste your CV (Markdown or plain text) there."
        )
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ProfileError(f"Cannot read {path}: {exc}", hint="Save cv.md as UTF-8 text.") from exc
    if not text.strip():
        raise ProfileError(f"cv.md at {path} is empty.", hint="Paste your CV into that file.")
    return text


def load_profile(name: str, profiles_root: Path) -> LoadedProfile:
    """Load and validate ``profiles/<name>`` (profile.yaml and cv.md)."""
    directory = _profile_dir(name, profiles_root)
    profile = load_profile_yaml(directory, name)
    paths = ProfilePaths.for_root(directory)
    cv_text = read_cv(paths.cv)
    logger.debug("profile loaded name=%s cv_chars=%d", name, len(cv_text))
    return LoadedProfile(profile=profile, cv_text=cv_text, paths=paths)


def _set_enabled(lines: list[str], wanted: dict[str, bool]) -> list[str]:
    """Flip ``enabled:`` for the sources in ``wanted``, keeping every other byte."""
    out: list[str] = []
    in_sources = False
    current: str | None = None
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body) :]
        if _SOURCES_HEADER.match(body):
            in_sources, current = True, None
        elif in_sources and body and not body[0].isspace() and body[0] != "#":
            in_sources, current = False, None
        elif in_sources:
            header = _SOURCE_NAME_LINE.match(body)
            if header:
                current = header.group(1)
            elif current in wanted:
                enabled = _ENABLED_LINE.match(body)
                if enabled:
                    value = "true" if wanted[current] else "false"
                    body = f"{enabled.group(1)}{value}{enabled.group(2)}"
        out.append(body + ending)
    return out


def enable_live_sources(yaml_text: str, sources: Mapping[str, Source] | None = None) -> str:
    """Return ``yaml_text`` with every source that works out of the box switched on.

    ON = each source with ``enabled_by_default`` (keyless and working). OFF = the
    offline ``demo`` and every source that is off by default (optional extra such as
    ``jobspy``, or a site that blocks automated clients; see ``disabled_reason``).
    A careful line-based edit (not a YAML re-dump) so comments survive.
    """
    found = discover_sources() if sources is None else sources
    wanted = {name: source.enabled_by_default for name, source in found.items()}
    return "".join(_set_enabled(yaml_text.splitlines(keepends=True), wanted))


def _copy_example_files(example: Path, target: Path) -> None:
    yaml_text = (example / "profile.yaml").read_text(encoding="utf-8")
    (target / "profile.yaml").write_text(enable_live_sources(yaml_text), encoding="utf-8")
    shutil.copyfile(example / "cv.md", target / "cv.md")
    shutil.copyfile(example / ".env.example", target / ".env")
    if (example / "answers.yaml").is_file():  # optional: only `job-scout apply` needs it
        shutil.copyfile(example / "answers.yaml", target / "answers.yaml")


def init_profile(name: str, profiles_root: Path) -> Path:
    """Scaffold ``profiles/<name>`` from ``profiles/_example``; return its path."""
    validate_profile_name(name)
    if name == EXAMPLE_PROFILE:
        raise ProfileError(
            "'_example' is reserved for the bundled example.", hint="Pick another name."
        )
    example = profiles_root / EXAMPLE_PROFILE
    missing = [f for f in ("cv.md", "profile.yaml", ".env.example") if not (example / f).is_file()]
    if missing:
        raise ProfileError(
            f"Cannot find the example profile files ({', '.join(missing)}) in {example}.",
            hint="Run from the job-scout folder, or point --profiles-dir at a folder "
            "that contains _example/.",
        )
    target = profiles_root / name
    if target.exists() or target.is_symlink():
        raise ProfileError(
            f"Profile {name!r} already exists at {target}.",
            hint="Choose another name, or delete that folder first (back up your CV and .env).",
        )
    try:
        target.mkdir(parents=True)
        _copy_example_files(example, target)
    except OSError as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise ProfileError(f"Could not create profile {name!r}: {exc}") from exc
    logger.info("profile created name=%s", name)
    return target
