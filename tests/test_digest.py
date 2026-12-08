"""Tests for the HTML / Markdown digest (WP9b)."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from job_scout.interfaces import (
    Job,
    Profile,
    RemoteType,
    RunStats,
    SalaryPeriod,
    ScoredJob,
    ScoreResult,
    SeniorityMatch,
    TokenUsage,
)
from job_scout.report import latest_digest, render_digest, render_email_html, write_digest
from job_scout.report.digest import format_salary, md_escape, md_url, safe_url

STARTED = datetime(2026, 3, 4, 9, 30, 15, tzinfo=UTC)


@pytest.fixture
def scored(make_job: Callable[..., Job]) -> Callable[..., ScoredJob]:
    def _scored(score: int, **job_overrides: Any) -> ScoredJob:
        result = ScoreResult(
            score=score,
            fit_summary="Good Python match. The level is a bit above yours.",
            matched_skills=["Python", "SQL"],
            missing_skills=["Kubernetes"],
            red_flags=[],
            seniority_match=SeniorityMatch.MATCH,
        )
        return ScoredJob(
            job=make_job(**job_overrides),
            result=result,
            model="mock/deterministic",
            profile_hash="abc",
            prompt_version="v1",
        )

    return _scored


@pytest.fixture
def stats() -> RunStats:
    return RunStats(
        profile="sample",
        started_at=STARTED,
        fetched=120,
        new_jobs=45,
        scored=30,
        usage=TokenUsage(prompt_tokens=9000, completion_tokens=1500),
        cost_usd=0.0123,
    )


def _titles_in_order(text: str, titles: list[str]) -> list[str]:
    return sorted(titles, key=lambda t: text.index(t))


def test_tier_grouping_and_ordering(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entries = [
        scored(55, title="Stretch Role"),
        scored(70, title="Good Role"),
        scored(92, title="Top Role"),
        scored(85, title="Strong Role"),
    ]
    html, md = render_digest(entries, sample_profile, stats)
    expected = ["Top Role", "Strong Role", "Good Role", "Stretch Role"]
    for text in (html, md):
        assert _titles_in_order(text, expected) == expected
    assert html.index("Strong matches") < html.index("Good matches") < html.index("Stretch matches")
    assert "Strong matches (2)" in html
    assert "## Strong matches (2)" in md


def test_low_scores_are_cut_off(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entries = [scored(49, title="Too Low"), scored(50, title="Just In")]
    html, md = render_digest(entries, sample_profile, stats)
    assert "Just In" in html and "Just In" in md
    assert "Too Low" not in html and "Too Low" not in md


def test_digest_is_capped_at_results_per_digest(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    profile = sample_profile.model_copy(update={"results_per_digest": 2})
    entries = [scored(60 + i, title=f"Role {i}") for i in range(5)]
    html, md = render_digest(entries, profile, stats)
    assert "Role 4" in html and "Role 3" in html
    assert "Role 2" not in html and "Role 2" not in md


def test_empty_state(sample_profile: Profile, stats: RunStats) -> None:
    html, md = render_digest([], sample_profile, stats)
    assert "No new matching jobs this run" in html
    assert "No new matching jobs this run" in md
    assert "<article" not in html


def test_header_counts_and_cost(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    html, md = render_digest([scored(80)], sample_profile, stats)
    assert "<b>120</b><span>fetched</span>" in html
    assert "<b>45</b><span>new</span>" in html
    assert "<b>30</b><span>scored</span>" in html
    assert "10,500 tokens" in html and "cost $0.01" in html and "$0.0123" not in html
    assert "fetched 120" in md and "new 45" in md and "scored 30" in md
    assert sample_profile.name in html


def test_unknown_cost_and_free_runs(sample_profile: Profile) -> None:
    unknown = RunStats(profile="p", usage=TokenUsage(prompt_tokens=10), cost_usd=None)
    free = RunStats(profile="p")
    assert "cost unknown" in render_digest([], sample_profile, unknown)[0]
    assert "no AI cost" in render_digest([], sample_profile, free)[0]


@pytest.mark.parametrize(
    ("cost", "text"),
    [(0.0, "cost $0.00"), (0.002, "cost under $0.01"), (0.0123, "cost $0.01"), (1.5, "cost $1.50")],
)
def test_cost_is_plain_with_two_decimals(sample_profile: Profile, cost: float, text: str) -> None:
    run = RunStats(profile="p", model="mock/deterministic", cost_usd=cost)
    html, md = render_digest([], sample_profile, run)
    assert text in html and text in md
    assert html.count("mock/deterministic") == 1
    assert "AI: mock /" not in html


def test_hidden_jobs_are_explained(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    profile = sample_profile.model_copy(update={"results_per_digest": 2})
    entries = [scored(90), scored(80), scored(70), scored(30), scored(20)]
    stats = stats.model_copy(update={"new_jobs": 12, "filtered_out": 4, "preranked": 5})
    html, md = render_digest(entries, profile, stats)
    note = (
        "Not shown: 4 filtered out by your rules, 3 cut by the pre-rank limit, "
        "2 scored below 50, 1 more cut by the cap of 2 per digest."
    )
    assert note in html and note in md
    assert note in render_email_html(entries, profile, stats)
    quiet = stats.model_copy(update={"new_jobs": 5, "filtered_out": 0, "preranked": 5})
    assert "Not shown" not in render_digest([scored(90)], sample_profile, quiet)[0]


def test_profile_heading_source_label_and_score_markup(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    html, md = render_digest([scored(92, source="remotive")], sample_profile, stats)
    assert f"Job digest for {sample_profile.name}" in html
    assert md.startswith("# Job digest for ")
    assert "via Remotive" in html and "Via Remotive" in md
    assert '<div class="score" aria-hidden="true">92</div>' in html
    assert '</a><span class="sr-only">, score 92 out of 100</span></h3>' in html
    assert html.count("score 92 out of 100") == 1
    assert "user-select: all" in html and '<code tabindex="0">job-scout mark' in html
    assert "<p>Shortlist it:</p>" in html and "Id `" not in md


def test_email_variant_has_no_css_variables_and_inline_tier_colours(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entries = [scored(90, title="A"), scored(70, title="B"), scored(55, title="C")]
    html = render_email_html(entries, sample_profile, stats)
    assert "var(" not in html and "(--" not in html
    for colour in ("#14602f", "#1d4f8c", "#85540a"):
        assert re.search(rf'style="[^"]*(background|border-left)[^"]*{colour}', html)
    assert html.count("border-left:5px solid") == 3
    assert "Stretch matches (1)" in html and "via " in html


def test_email_variant_escapes_untrusted_text_and_links(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    evil = "<script>alert('x')</script>"
    entry = scored(88, title=evil, company="<img src=x onerror=alert(1)>")
    entry.result.fit_summary = evil
    entry.result.matched_skills.append(evil)
    bad = scored(75, title="Sneaky")
    bad = bad.model_copy(update={"job": bad.job.model_copy(update={"url": "javascript:alert(1)"})})
    html = render_email_html([entry, bad], sample_profile, stats)
    assert "<script" not in html.lower()
    assert "<img src=x" not in html
    assert "&lt;script&gt;alert" in html
    assert 'href="javascript' not in html and "Sneaky" in html


def test_card_contents(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entry = scored(
        82,
        title="Senior Data Engineer",
        company="Globex",
        location="Lyon, France",
        remote_type=RemoteType.HYBRID,
        salary_min=60000,
        salary_max=80000,
        salary_currency="EUR",
        salary_period=SalaryPeriod.YEAR,
        posted_at=datetime(2026, 3, 1, tzinfo=UTC),
    )
    html, md = render_digest([entry], sample_profile, stats)
    short = entry.job.job_id[:8]
    assert f'href="{entry.job.url}"' in html
    assert 'rel="noopener noreferrer"' in html and 'target="_blank"' in html
    for needle in ("Globex", "Lyon, France", "Hybrid", "EUR 60,000 - 80,000 / year", "2026-03-01"):
        assert needle in html
        assert needle in md
    assert (
        f"job-scout mark {short} shortlisted" in html
        and '<span class="nb">--profile sample</span>' in html
    )
    assert f"job-scout tailor {short}" in md
    assert "Kubernetes" in html and "Level fits" in html


def test_red_flags_rendered(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entry = scored(70)
    entry.result.red_flags.append("Unpaid trial week")
    html, md = render_digest([entry], sample_profile, stats)
    assert "Unpaid trial week" in html and "Unpaid trial week" in md


def test_html_is_self_contained_and_scriptless(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    html, _ = render_digest([scored(90)], sample_profile, stats)
    assert "<script" not in html.lower()
    assert 'name="viewport"' in html
    assert "prefers-color-scheme: dark" in html
    assert not re.search(r'(src|href)="(?!https://example\.com)[^"]*(\.css|\.js|fonts)', html)
    assert "@import" not in html


def test_html_escapes_untrusted_text(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    evil = "<script>alert('x')</script>"
    entry = scored(
        88,
        title=evil,
        company="<img src=x onerror=alert(1)>",
        description=evil,
    )
    entry.result.fit_summary = f"Summary {evil}"
    entry.result.matched_skills.append(evil)
    html, _ = render_digest([entry], sample_profile, stats)
    assert "<script>alert" not in html
    assert "<img src=x" not in html
    assert "&lt;script&gt;alert" in html


def test_javascript_url_is_not_linked(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entry = scored(75, title="Sneaky")
    # Bypass validation to simulate bad data that slipped past a source.
    bad = entry.job.model_copy(update={"url": "javascript:alert(1)"})
    entry = entry.model_copy(update={"job": bad})
    html, md = render_digest([entry], sample_profile, stats)
    assert 'href="javascript' not in html
    assert "](javascript" not in md
    assert "Sneaky" in html and "javascript:alert" in html  # shown as inert text


def test_markdown_escaping(
    scored: Callable[..., ScoredJob], sample_profile: Profile, stats: RunStats
) -> None:
    entry = scored(
        66,
        title="[Click](http://evil.example) *bold*\n# heading",
        company="A|B <b>x</b>",
        url="https://example.com/a b/(x)",
    )
    _, md = render_digest([entry], sample_profile, stats)
    assert r"\[Click\]\(http://evil.example)" not in md or "[Click]" not in md.replace(r"\[", "")
    assert "\n# heading" not in md
    assert r"\*bold\*" in md
    assert r"A\|B \<b\>x\</b\>" in md
    assert "(https://example.com/a%20b/%28x%29)" in md


def test_helpers() -> None:
    assert safe_url(" https://a.example/x ") == "https://a.example/x"
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("data:text/html,hi") is None
    assert safe_url("http://") is None
    assert safe_url("http://[bad") is None
    assert md_escape("- item\n  two") == r"\- item two"
    assert md_escape("1. x") == r"1\. x"
    assert md_url("a (b)") == "a%20%28b%29"


def test_format_salary_variants(make_job: Callable[..., Job]) -> None:
    assert format_salary(make_job()) == ""
    assert format_salary(make_job(salary_min=50000)) == "from 50,000"
    assert format_salary(make_job(salary_max=90000, salary_currency="usd")) == "USD up to 90,000"
    assert format_salary(make_job(salary_min=500, salary_max=500)) == "500"
    assert (
        format_salary(make_job(salary_min=400, salary_max=500, salary_period=SalaryPeriod.DAY))
        == "400 - 500 / day"
    )


def test_write_digest_and_latest(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    assert latest_digest(reports) is None
    html_path, md_path = write_digest("<p>h</p>", "# m", reports, started_at=STARTED)
    assert html_path == reports / "digest-20260304-093015.html"
    assert md_path == reports / "digest-20260304-093015.md"
    assert html_path.read_text(encoding="utf-8") == "<p>h</p>"
    assert (reports / "latest.md").read_text(encoding="utf-8") == "# m"
    assert latest_digest(reports) == reports / "latest.html"


def test_write_digest_dry_run_uses_subfolder(tmp_path: Path) -> None:
    reports = tmp_path / "reports"
    html_path, _ = write_digest("x", "y", reports, started_at=STARTED, dry_run=True)
    assert html_path.parent == reports / "dry-run"
    assert (reports / "dry-run" / "latest.html").exists()
    assert latest_digest(reports) is None


def test_render_sample_digest(
    scored: Callable[..., ScoredJob],
    sample_profile: Profile,
    stats: RunStats,
    tmp_path: Path,
) -> None:
    """Render a varied sample so a human can open it (path printed with -s)."""
    entries = [
        scored(94, title="Staff Data Engineer", company="Globex", remote_type=RemoteType.REMOTE),
        scored(88, title="Data Platform Engineer", company="Initech", location="Paris, France"),
        scored(
            81,
            title="Analytics Engineer",
            company="Umbrella",
            salary_min=55000,
            salary_max=70000,
            salary_currency="EUR",
            salary_period=SalaryPeriod.YEAR,
        ),
        scored(72, title="Backend Engineer (Python)", company="Hooli " * 8),
        scored(68, title="ML Engineer", company="Soylent", remote_type=RemoteType.HYBRID),
        scored(61, title="BI Developer", company="Wayne Enterprises"),
        scored(57, title="Junior Data Analyst", company="Stark Industries"),
        scored(52, title="Data Engineer " + "Very Long Title " * 6, company="Cyberdyne"),
    ]
    entries[3].result.red_flags.extend(["Pay not stated", "Unpaid trial period mentioned"])
    html, md = render_digest(entries, sample_profile, stats)
    out = tmp_path / "sample.html"
    out.write_text(html, encoding="utf-8")
    (tmp_path / "sample.md").write_text(md, encoding="utf-8")
    assert html.count("<article") == 8
    assert md.count("\n### ") == 8


def test_source_names_are_readable_in_the_digest() -> None:
    from job_scout.report.digest import source_label

    assert source_label("remotive") == "Remotive"
    assert source_label("weworkremotely") == "We Work Remotely"
    assert source_label("emploi_ma") == "Emploi.ma"
    assert source_label("some_new_board") == "Some New Board"


class TestEligibilityChip:
    """The "who can apply" chip comes from the same parser as the hard filter."""

    def _profile(self, **extra: Any) -> Profile:
        return Profile(name="sample", target_titles=["Data Engineer"], **extra)

    @pytest.mark.parametrize(
        ("location", "remote_from", "text", "kind"),
        [
            ("Worldwide", "MA", "Open worldwide", "open"),
            ("EMEA", "MA", "Open to EMEA", "open"),
            ("Africa, Europe", "MA", "Open to Africa, Europe", "open"),
            ("USA Only", "MA", "Limited to United States", "limited"),
            ("USA Only", None, "Limited to United States", "limited"),
            ("EMEA", None, "Limited to EMEA", "limited"),
            ("", "MA", "Region unclear", "unclear"),
            ("Remote", "MA", "Region unclear", "unclear"),
            ("Remote job", None, "Region unclear", "unclear"),
            ("Homeoffice", "MA", "Region unclear", "unclear"),
            ("Anywhere", "MA", "Open worldwide", "open"),
            ("Global", None, "Open worldwide", "open"),
            ("Remote, worldwide", "MA", "Open worldwide", "open"),
        ],
    )
    def test_chip_text_in_every_format(
        self,
        scored: Callable[..., ScoredJob],
        stats: RunStats,
        location: str,
        remote_from: str | None,
        text: str,
        kind: str,
    ) -> None:
        entries = [scored(80, location=location, remote_type=RemoteType.REMOTE)]
        profile = self._profile(remote_from=remote_from)
        html, md = render_digest(entries, profile, stats)
        email = render_email_html(entries, profile, stats)
        assert f'<span class="chip elig-{kind}">{text}</span>' in html
        assert f"- Remote eligibility: {text}" in md
        assert f">{text}</span>" in email

    def test_no_chip_for_onsite_and_hybrid_jobs(
        self, scored: Callable[..., ScoredJob], stats: RunStats
    ) -> None:
        entries = [
            scored(80, title="Onsite", remote_type=RemoteType.ONSITE),
            scored(79, title="Hybrid", remote_type=RemoteType.HYBRID),
        ]
        profile = self._profile(remote_from="MA")
        html, md = render_digest(entries, profile, stats)
        email = render_email_html(entries, profile, stats)
        for text in (html, md, email):
            assert "Region unclear" not in text
        assert "Remote eligibility" not in md
        assert 'class="chip elig-' not in html

    def test_description_restriction_shows_as_limited(
        self, scored: Callable[..., ScoredJob], stats: RunStats
    ) -> None:
        entries = [
            scored(
                80,
                location="Remote",
                remote_type=RemoteType.REMOTE,
                description="You must be based in the United States.",
            )
        ]
        html, _ = render_digest(entries, self._profile(remote_from="MA"), stats)
        assert "Limited to United States" in html

    def test_chip_text_is_escaped(self, scored: Callable[..., ScoredJob], stats: RunStats) -> None:
        entries = [scored(80, location="<script>alert(1)</script>", remote_type=RemoteType.REMOTE)]
        profile = self._profile(remote_from="MA")
        html, _ = render_digest(entries, profile, stats)
        email = render_email_html(entries, profile, stats)
        assert "<script>" not in html
        assert "<script>" not in email
        assert "Region unclear" in html
