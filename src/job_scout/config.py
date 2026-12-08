"""Load ``.env`` plus the process environment into ``Settings`` (WP2)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from job_scout.interfaces import Settings


def load_settings(
    env_file: Path | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    """Build ``Settings`` from an optional ``.env`` file; the process environment wins."""
    raise NotImplementedError
