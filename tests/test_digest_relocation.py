"""Remote jobs the person could only take by relocating: one place, own group, own note."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from job_scout.cli import _print_top
from job_scout.filters import check_job
from job_scout.interfaces import (
    Job,
    Profile,
    RemoteType,
    RunStats,
    ScoredJob,
    ScoreResult,
    SeniorityMatch,
)
from job_scout.notify.telegram import format_telegram_messages
from job_scout.report import needs_relocation, render_digest, render_email_html, select_entries

NOTE = (
    "Not open to remote work from Morocco: Europe only. Only relevant if you can work from there."
)


def _entry(make_job: Callable[..., Job], score: int, **job: Any) -> ScoredJob:
    result = ScoreResult(
        score=score, fit_summary="Fits well.", seniority_match=SeniorityMatch.MATCH
    )
    return ScoredJob(
        job=make_job(**{"remote_type": RemoteType.REMOTE, **job}),
        result=result,
        model="m",
        profile_hash="h",
        prompt_version="v",
    )


@pytest.fixture
def profile() -> Profile:
    return Profile(name="p", target_titles=["x"], remote_from="MA", countries=["MA", "FR"])


@pytest.fixture
def entries(make_job: Callable[..., Job]) -> list[ScoredJob]:
    return [
        _entry(make_job, 95, title="Europe only", location="Remote (Europe)"),
        _entry(make_job, 85, title="Worldwide", location="Remote (Worldwide)"),
        _entry(make_job, 70, title="Unclear", location="Remote"),
    ]


def test_relocation_jobs_form_the_last_group_in_every_format(
    entries: list[ScoredJob], profile: Profile
) -> None:
    stats = RunStats(profile="p")
    html, md = render_digest(entries, profile, stats)
    email = render_email_html(entries, profile, stats)
    label = "Needs relocation or local work rights"
    for text in (html, md, email):
        assert label in text and NOTE in text.replace("**", "")
        assert text.index("Worldwide") < text.index(label) < text.index("Europe only")
    assert 'class="t-relocation"' in html
    assert "Strong matches (1)" in html  # the 95 is not counted as a strong match
    assert "Good matches (1)" in html


def test_no_relocation_group_without_remote_from(entries: list[ScoredJob]) -> None:
    profile = Profile(name="p", target_titles=["x"])
    html, md = render_digest(entries, profile, RunStats(profile="p"))
    assert "Needs relocation" not in html and "Needs relocation" not in md
    assert "Not open to remote work" not in html


def test_selection_keeps_normal_matches_ahead_of_relocation(entries: list[ScoredJob]) -> None:
    assert [e.job.title for e in select_entries(entries, 2, "MA")] == ["Worldwide", "Unclear"]
    assert select_entries(entries, 3)[0].job.title == "Europe only"
    assert needs_relocation(entries[0].job, "MA") and not needs_relocation(entries[0].job, "DE")
    assert not needs_relocation(entries[1].job, "MA")


def test_place_is_shown_once_with_the_chip_first(
    entries: list[ScoredJob], profile: Profile
) -> None:
    html, md = render_digest(entries, profile, RunStats(profile="p"))
    assert html.count("Limited to Europe") == 1
    assert "<li>Remote</li>" not in html and "(Europe)" not in html
    assert "Remote (Europe)" not in md and "(Remote)" not in md
    chip = html.index("Limited to Europe")
    row = html[html.rindex('<ul class="meta">', 0, chip) : chip]
    assert row.count("<li>") == 1  # the chip leads the row


def test_a_real_place_stays_and_onsite_jobs_are_unchanged(
    make_job: Callable[..., Job], profile: Profile
) -> None:
    paris = _entry(make_job, 80, title="Paris", location="Paris, France")
    hybrid = _entry(
        make_job, 79, title="Hybrid", location="Lyon, France", remote_type=RemoteType.HYBRID
    )
    html, md = render_digest([paris, hybrid], profile, RunStats(profile="p"))
    assert "<li>Paris, France</li>" in html
    assert "<li>Lyon, France</li>" in html and "<li>Hybrid</li>" in html
    assert "- Location: Lyon, France (Hybrid)" in md


def test_cli_top_list_and_telegram_mark_relocation(
    entries: list[ScoredJob], capsys: pytest.CaptureFixture[str]
) -> None:
    ordered = select_entries(entries, 10, "MA")
    _print_top(ordered, "MA")
    lines = capsys.readouterr().out.splitlines()
    assert "needs relocation" not in lines[1] and "needs relocation" in lines[-1]
    (text,) = format_telegram_messages(entries, 5, "MA")
    assert text.index("Worldwide") < text.index("Europe only")
    assert text.count("Needs relocation or local work rights") == 1


class TestStrictRemote:
    NOW = datetime(2026, 12, 8, tzinfo=UTC)

    def test_strict_rejects_what_only_a_listed_country_allows(
        self, make_job: Callable[..., Job]
    ) -> None:
        job = make_job(remote_type=RemoteType.REMOTE, location="Remote (Europe)", country=None)
        loose = Profile(target_titles=["x"], remote_from="MA", countries=["MA", "FR"])
        strict = loose.model_copy(update={"strict_remote": True})
        assert check_job(job, loose, self.NOW) is None
        assert check_job(job, strict, self.NOW) == (
            "remote but limited to Europe; you work from MA"
        )

    def test_strict_still_keeps_open_jobs(self, make_job: Callable[..., Job]) -> None:
        strict = Profile(
            target_titles=["x"], remote_from="MA", countries=["MA", "FR"], strict_remote=True
        )
        for where in ("Remote (Worldwide)", "Remote (EMEA)", "Remote"):
            job = make_job(remote_type=RemoteType.REMOTE, location=where, country=None)
            assert check_job(job, strict, self.NOW) is None, where
