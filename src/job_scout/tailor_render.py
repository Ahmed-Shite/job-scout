"""Turn tailored Markdown into a print-ready HTML page and, when possible, a PDF.

The PDF step is injectable (``PdfRenderer``) so tests need no browser. The default
renderer uses Playwright's Chromium from the optional ``apply`` extra; without it the
caller keeps the HTML and tells the user how to print it to PDF.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from jinja2 import Environment, PackageLoader, StrictUndefined

from job_scout.cv_markdown import parse_document
from job_scout.interfaces import PdfRenderError

PdfRenderer = Callable[[str, Path], None]
"""``renderer(html, pdf_path)`` writes ``pdf_path`` or raises ``PdfRenderError``."""

EXTRA_INSTALL = "uv sync --extra apply && uv run playwright install chromium"
NO_PDF_MESSAGE = (
    f"No PDF was written. Open cv.html in a browser and print to PDF, or run: {EXTRA_INSTALL}"
)


def render_html(
    markdown: str, *, kind: Literal["cv", "letter"], title: str, lang: str = "en"
) -> str:
    """A self-contained A4 page (inline CSS, no scripts, no external files)."""
    env = Environment(
        loader=PackageLoader("job_scout.report", "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    template = env.get_template("cv.html.j2")
    document = parse_document(markdown, contact=kind == "cv")
    return template.render(document=document, kind=kind, title=title, lang=lang)


def default_pdf_renderer() -> PdfRenderer | None:
    """Chromium renderer when the ``apply`` extra is installed, else ``None``."""
    if importlib.util.find_spec("playwright") is None:
        return None
    from job_scout.apply.browser import render_pdf_chromium

    return render_pdf_chromium


def write_pdf(html: str, path: Path, renderer: PdfRenderer | None) -> str | None:
    """Write ``path`` with ``renderer``; return ``None`` on success, else the reason."""
    if renderer is None:
        return NO_PDF_MESSAGE
    try:
        renderer(html, path)
    except PdfRenderError as exc:
        return exc.message if exc.hint is None else f"{exc.message} {exc.hint}"
    return None if path.is_file() else NO_PDF_MESSAGE
