"""A fake browser for the apply tests: records calls, never opens anything."""

from __future__ import annotations

from pathlib import Path

from job_scout.apply.driver import Mark, Obstacle
from job_scout.apply.models import FormField


class FakeDriver:
    """Implements ``FormDriver``. ``calls`` lists (method, detail) in order."""

    def __init__(
        self,
        pages: list[list[FormField]],
        *,
        obstacles: list[Obstacle | None] | None = None,
        apply_link: bool = False,
        url: str = "https://careers.example.com/job/1",
    ) -> None:
        self.pages = list(pages)  # fields returned by successive extract_fields() calls
        self.obstacles = list(obstacles or [])
        self.apply_link = apply_link
        self.url = url
        self.calls: list[tuple[str, str]] = []
        self.closed = False
        self.waited = False

    def _log(self, method: str, detail: str = "") -> None:
        self.calls.append((method, detail))

    def open(self, url: str) -> None:
        self._log("open", url)

    def current_url(self) -> str:
        return self.url

    def obstacle(self) -> Obstacle | None:
        return self.obstacles.pop(0) if self.obstacles else None

    def follow_external_apply_link(self) -> bool:
        self._log("follow_external_apply_link")
        followed, self.apply_link = self.apply_link, False
        return followed

    def extract_fields(self) -> list[FormField]:
        self._log("extract_fields")
        return self.pages.pop(0) if len(self.pages) > 1 else list(self.pages[0])

    def fill_text(self, field: FormField, value: str) -> None:
        self._log("fill_text", f"{field.label}={value}")

    def choose(self, field: FormField, option: str) -> None:
        self._log("choose", f"{field.label}={option}")

    def tick(self, field: FormField) -> None:
        self._log("tick", field.label)

    def upload(self, field: FormField, path: Path) -> None:
        self._log("upload", f"{field.label}={path.name}")

    def mark(self, field: FormField, mark: Mark) -> None:
        self._log("mark", f"{field.label}:{mark.value}")

    def banner(self, text: str) -> None:
        self._log("banner")

    def screenshot(self, path: Path) -> None:
        self._log("screenshot", str(path))

    def wait_until_closed(self) -> None:
        self.waited = True
        self._log("wait_until_closed")

    def close(self) -> None:
        self.closed = True
        self._log("close")

    def methods(self) -> set[str]:
        return {name for name, _ in self.calls}
