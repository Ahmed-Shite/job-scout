"""Pre-commit guard that blocks private profile data (ARCHITECTURE.md section 6.4).

Blocked paths:

* anything under a ``profiles/`` directory (at any depth) except ``profiles/_example/``;
* a file named ``cv.md`` (any case) outside ``profiles/_example/``;
* ``profiles/_example/.env`` and anything under ``profiles/_example/data/`` or
  ``profiles/_example/reports/``;
* a file named ``answers.yaml`` or ``answers.yml`` (application answers, private) anywhere
  except ``profiles/_example/``;
* any file named ``.env`` or ``.env.<suffix>`` (``.env.example`` is allowed);
* SQLite databases (``*.db``, ``*.db-wal``, ``*.db-shm``, ``*.db-journal``).

``tests/fixtures/**`` is exempt from the profile, ``cv.md`` and ``answers.yaml`` rules.

Usage: ``python scripts/check_private_files.py FILE...``. With no arguments it
checks the staged files (``git diff --cached --name-only``), so it also works as
a plain git hook. Pure standard library.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import PurePosixPath

_DB_SUFFIXES = (".db", ".db-wal", ".db-shm", ".db-journal")
_ANSWERS_NAMES = ("answers.yaml", "answers.yml")


def _parts(path: str) -> tuple[str, ...]:
    """Normalise a path (Windows separators, leading ``./``) into its parts."""
    posix = PurePosixPath(path.replace("\\", "/"))
    return tuple(p for p in posix.parts if p not in (".", "/"))


def blocked_reason(path: str) -> str | None:
    """Return why ``path`` must not be committed, or None if it is allowed."""
    parts = _parts(path)
    if not parts:
        return None
    name = parts[-1]
    # tests/fixtures/** holds fictional recorded data and is never treated as a profile.
    if parts[:2] == ("tests", "fixtures"):
        return _generic_reason(name)
    # A "profiles" directory anywhere in the path counts, not only at the top level
    # (for example backup/profiles/alice/cv.md).
    in_example = False
    for i, part in enumerate(parts[:-1]):
        if part != "profiles":
            continue
        if parts[i + 1] != "_example":
            return "private profile data (only profiles/_example/ may be committed)"
        in_example = True
        rest = parts[i + 2 :]
        if rest and rest[0] in ("data", "reports"):
            return f"generated data under profiles/_example/{rest[0]}/"
    if name.lower() == "cv.md" and not in_example:
        return "a CV file (only profiles/_example/cv.md may be committed)"
    if name.lower() in _ANSWERS_NAMES and not in_example:
        return "an answers file (only profiles/_example/answers.yaml may be committed)"
    return _generic_reason(name)


def _generic_reason(name: str) -> str | None:
    """Reasons that depend only on the file name."""
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return "environment file that may contain secrets"
    if name.endswith(_DB_SUFFIXES):
        return "SQLite database"
    return None


def _staged_files() -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        sys.stderr.write(result.stderr or "git diff --cached failed\n")
        raise SystemExit(2)
    return [line for line in result.stdout.splitlines() if line]


def main(argv: Sequence[str] | None = None) -> int:
    """Return 0 if nothing is blocked, else 1 after naming the offending files."""
    paths = list(argv) if argv is not None else sys.argv[1:]
    if not paths:
        paths = _staged_files()

    offenders = [(p, reason) for p in paths if (reason := blocked_reason(p)) is not None]
    if not offenders:
        return 0

    lines = ["Blocked: these files must never be committed (private data):", ""]
    lines += [f"  {path}  ({reason})" for path, reason in offenders]
    lines += ["", "Unstage them with:"]
    lines += [f"  git restore --staged {path}" for path, _ in offenders]
    sys.stderr.write("\n".join(lines) + "\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
