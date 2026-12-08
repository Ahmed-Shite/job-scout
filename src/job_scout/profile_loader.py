"""Find, validate, load and scaffold profiles (WP9a)."""

from __future__ import annotations

import re
from pathlib import Path

from job_scout.interfaces import LoadedProfile

PROFILE_NAME_RE: re.Pattern[str] = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def resolve_profiles_root(cli_value: Path | None = None) -> Path:
    """Profiles root: CLI value, else JOB_SCOUT_PROFILES_DIR, else ``./profiles``."""
    raise NotImplementedError


def validate_profile_name(name: str) -> str:
    """Return ``name`` if valid (or ``_example``); raise ``ProfileError`` otherwise."""
    raise NotImplementedError


def list_profiles(profiles_root: Path) -> list[str]:
    """Names of the profile directories under ``profiles_root`` (excluding ``_example``)."""
    raise NotImplementedError


def load_profile(name: str, profiles_root: Path) -> LoadedProfile:
    """Load and validate ``profiles/<name>`` (profile.yaml and cv.md)."""
    raise NotImplementedError


def init_profile(name: str, profiles_root: Path) -> Path:
    """Scaffold ``profiles/<name>`` from ``profiles/_example``; return its path."""
    raise NotImplementedError
