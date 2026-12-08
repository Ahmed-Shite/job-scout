"""What the assistant may ask a browser to do.

There is deliberately NO method here that submits, sends or presses a final button, and
none that logs in. The human does those. A test scans this package to keep it that way.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Protocol

from job_scout.apply.models import FormField


class Obstacle(StrEnum):
    """Something only the human can deal with."""

    LOGIN = "login"
    CAPTCHA = "captcha"


class Mark(StrEnum):
    """How a field is highlighted in the window."""

    FILLED = "filled"
    ATTENTION = "attention"


class FormDriver(Protocol):
    """A visible browser window the assistant fills (never submits)."""

    def open(self, url: str) -> None:
        """Go to ``url``."""

    def current_url(self) -> str:
        """The address of the page now shown."""

    def obstacle(self) -> Obstacle | None:
        """A login wall or CAPTCHA on the page, if any."""

    def follow_external_apply_link(self) -> bool:
        """Open the listing's external 'Apply' link once; False if there is none."""

    def extract_fields(self) -> list[FormField]:
        """Describe the form fields on the page."""

    def fill_text(self, field: FormField, value: str) -> None:
        """Type ``value`` into a text field."""

    def choose(self, field: FormField, option: str) -> None:
        """Pick an option of a dropdown or radio group."""

    def tick(self, field: FormField) -> None:
        """Tick a checkbox."""

    def upload(self, field: FormField, path: Path) -> None:
        """Attach a file to a file field."""

    def mark(self, field: FormField, mark: Mark) -> None:
        """Highlight a field."""

    def banner(self, text: str) -> None:
        """Show a note at the top of the page."""

    def screenshot(self, path: Path) -> None:
        """Save a picture of the whole page (used by tests of the assistant itself)."""

    def wait_until_closed(self) -> None:
        """Block until the human closes the window or presses Enter in the terminal."""

    def close(self) -> None:
        """Release the browser (the human may already have closed the window)."""
