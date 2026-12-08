"""Metadata line of a digest card: no leading separators, no 'unclear' level."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from job_scout.interfaces import Job, Profile, RunStats, ScoredJob, ScoreResult, SeniorityMatch
from job_scout.report import render_digest, select_entries


def _entry(make_job: Callable[..., Job], match: SeniorityMatch, score: int = 70) -> ScoredJob:
    return ScoredJob(
        job=make_job(),
        result=ScoreResult(score=score, fit_summary="Fits. Gap.", seniority_match=match),
        model="m",
        profile_hash="h",
        prompt_version="v",
    )


@pytest.mark.parametrize(
    ("match", "shown"),
    [
        (SeniorityMatch.UNCLEAR, False),
        (SeniorityMatch.MATCH, True),
        (SeniorityMatch.OVER, True),
    ],
)
def test_unclear_level_is_not_shown(
    make_job: Callable[..., Job], sample_profile: Profile, match: SeniorityMatch, shown: bool
) -> None:
    html, markdown = render_digest(
        [_entry(make_job, match)], sample_profile, RunStats(profile="sample")
    )
    assert "Level unclear" not in html
    assert "Level unclear" not in markdown
    assert ("Seniority:" in markdown) is shown


def test_separators_are_dividers_clipped_at_line_start() -> None:
    """Dividers are left borders of ``li`` clipped by the wrapper, so no line ends with one."""
    from job_scout.report.digest import _make_env

    css = (
        _make_env(html=True)
        .get_template("digest.html.j2")
        .render(
            profile_name="p",
            run_date="d",
            stats=RunStats(profile="p"),
            cost_line="",
            sections=[],
            shown=0,
            hidden_note="",
        )
    )
    assert ".meta-wrap { overflow: hidden;" in css
    assert ".meta li { padding: 0 10px; border-left:" in css
    assert "::after" not in css


def test_select_entries_is_the_single_selection_rule(
    make_job: Callable[..., Job],
) -> None:
    entries = [_entry(make_job, SeniorityMatch.MATCH, score) for score in (40, 90, 55, 70)]
    assert [e.result.score for e in select_entries(entries, 2)] == [90, 70]
