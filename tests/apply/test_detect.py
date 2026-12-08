"""Hiring-system detection by URL (and by embedded markers)."""

from __future__ import annotations

import pytest

from job_scout.apply.detect import HiringSystem, detect_system


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://boards.greenhouse.io/acme/jobs/123", HiringSystem.GREENHOUSE),
        ("https://job-boards.greenhouse.io/acme/jobs/123", HiringSystem.GREENHOUSE),
        ("https://job-boards.eu.greenhouse.io/acme/jobs/1", HiringSystem.GREENHOUSE),
        ("https://jobs.lever.co/acme/abc-def/apply", HiringSystem.LEVER),
        ("https://jobs.eu.lever.co/acme/abc", HiringSystem.LEVER),
        ("https://jobs.ashbyhq.com/acme/abc/application", HiringSystem.ASHBY),
        ("https://apply.workable.com/acme/j/ABC123/", HiringSystem.WORKABLE),
        ("https://careers.example.com/jobs/1", HiringSystem.GENERIC),
        ("https://example.com/greenhouse.io/jobs", HiringSystem.GENERIC),
        ("https://evil-boards.greenhouse.io.example.com/x", HiringSystem.GENERIC),
        ("not a url", HiringSystem.GENERIC),
    ],
)
def test_detect_by_url(url: str, expected: HiringSystem) -> None:
    assert detect_system(url) is expected


def test_embedded_forms_are_found_in_the_page() -> None:
    page = '<iframe id="grnhse_iframe" src="https://boards.greenhouse.io/embed/job_app?for=acme">'
    assert detect_system("https://careers.example.com/jobs/1", page) is HiringSystem.GREENHOUSE
    assert detect_system("https://careers.example.com/jobs/1", "<p>hello</p>") is (
        HiringSystem.GENERIC
    )
