"""Environment diagnostics (WP9a)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass
class DoctorCheck:
    """One diagnostic result."""

    name: str
    status: Literal["ok", "warn", "fail"]
    message: str


def run_doctor(
    profiles_root: Path,
    profile_name: str | None = None,
    *,
    check_network: bool = True,
    check_llm: bool = False,
) -> list[DoctorCheck]:
    """Run every diagnostic check and return the results."""
    raise NotImplementedError
