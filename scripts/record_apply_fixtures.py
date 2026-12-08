"""Record the field lists of the fixture forms in tests/fixtures/apply/ (developer tool).

Opens each ``<name>.html`` in headless Chromium through the same reader the apply
assistant uses and writes ``<name>.fields.json`` next to it. Needs the ``apply`` extra:

    uv sync --extra apply && uv run playwright install chromium
    uv run python scripts/record_apply_fixtures.py

Tests then plan against those recorded lists with no browser.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from pathlib import Path

from job_scout.apply.browser import PlaywrightDriver

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "apply"


def main() -> None:
    """Write one ``*.fields.json`` per ``*.html`` fixture."""
    with tempfile.TemporaryDirectory() as profile_dir:
        driver = PlaywrightDriver(Path(profile_dir), headless=True)
        try:
            for page in sorted(FIXTURES.glob("*.html")):
                driver.open(page.resolve().as_uri())
                fields = [asdict(f) | {"kind": f.kind.value} for f in driver.extract_fields()]
                for item in fields:
                    item["key"] = f"f:{item['name'] or item['label']}"  # stable across runs
                    item["options"] = list(item["options"])
                target = page.with_suffix(".fields.json")
                target.write_text(json.dumps(fields, indent=2, ensure_ascii=False) + "\n")
                print(f"{target.name}: {len(fields)} fields")
        finally:
            driver.close()


if __name__ == "__main__":
    main()
