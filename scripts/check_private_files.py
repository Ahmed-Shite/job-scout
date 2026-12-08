"""Pre-commit guard that blocks private profile data (placeholder).

TODO(WP11): implement the rules from ARCHITECTURE.md section 6.4: exit 1 and
name the offending files when a staged path is under ``profiles/`` but not
``profiles/_example/``, is ``profiles/_example/.env`` or under its ``data/`` or
``reports/``, is named ``.env`` (``.env.example`` is allowed), or ends in ``.db``.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    """Return the process exit code (0 = nothing blocked). Placeholder."""
    return 0


if __name__ == "__main__":
    sys.exit(main())
