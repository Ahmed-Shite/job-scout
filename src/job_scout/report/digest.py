"""Render and write HTML and Markdown digests (WP9b).

Job ads are untrusted input: the HTML environment auto-escapes everything, only
``http`` / ``https`` URLs are ever turned into links, and the Markdown output
escapes characters that could break its structure or inject links.
"""

from __future__ import annotations

import logging
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from jinja2 import Environment, PackageLoader

from job_scout.interfaces import (
    TIER_STRETCH_MIN,
    Job,
    Profile,
    RemoteType,
    RunStats,
    SalaryPeriod,
    ScoredJob,
    SeniorityMatch,
    Tier,
)
from job_scout.normalize import RemoteEligibility, remote_regions

logger = logging.getLogger("job_scout.report.digest")

SHORT_ID_LEN = 8
_TIER_ORDER: tuple[Tier, ...] = (Tier.STRONG, Tier.GOOD, Tier.STRETCH)
_TIER_LABELS: dict[Tier, str] = {
    Tier.STRONG: "Strong matches",
    Tier.GOOD: "Good matches",
    Tier.STRETCH: "Stretch matches",
}
_TIER_BLURBS: dict[Tier, str] = {
    Tier.STRONG: "Score 80 and above. Worth applying to soon.",
    Tier.GOOD: "Score 65 to 79. Solid fit with some gaps.",
    Tier.STRETCH: "Score 50 to 64. Possible, but check the gaps first.",
}
_SOURCE_LABELS: dict[str, str] = {
    "remoteok": "RemoteOK",
    "weworkremotely": "We Work Remotely",
    "wttj": "Welcome to the Jungle",
    "emploi_ma": "Emploi.ma",
    "themuse": "The Muse",
    "jobspy": "JobSpy",
}
_SENIORITY_TEXT: dict[SeniorityMatch, str] = {
    SeniorityMatch.MATCH: "Level fits",
    SeniorityMatch.UNDER: "More junior than you",
    SeniorityMatch.OVER: "More senior than you",
}
_REMOTE_TEXT: dict[RemoteType, str] = {
    RemoteType.REMOTE: "Remote",
    RemoteType.HYBRID: "Hybrid",
    RemoteType.ONSITE: "On-site",
}
_PERIOD_TEXT: dict[SalaryPeriod, str] = {
    SalaryPeriod.YEAR: "year",
    SalaryPeriod.MONTH: "month",
    SalaryPeriod.DAY: "day",
    SalaryPeriod.HOUR: "hour",
}
_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]<>#|~!])")
_MD_LINE_START = re.compile(r"^(?:([-+])|(\d+)([.)]))(?=\s)")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class CardView:
    """Everything a template needs for one job card (plain strings, no logic)."""

    score: int
    title: str
    url: str | None
    raw_url: str
    company: str
    location: str
    remote: str
    salary: str
    source: str
    posted: str
    summary: str
    matched: list[str]
    missing: list[str]
    red_flags: list[str]
    seniority: str
    short_id: str
    mark_cmd: str
    mark_head: str  # ``mark_cmd`` without the trailing ``--profile`` option, for wrapping
    mark_opt: str
    tailor_cmd: str
    eligibility: str = ""  # "Open worldwide", "Open to EMEA", "Region unclear"; "" if not remote
    eligibility_kind: str = ""  # "open", "limited" or "unclear" (a CSS class); "" if not remote


@dataclass(frozen=True)
class SectionView:
    """One tier section of the digest."""

    key: str
    label: str
    blurb: str
    cards: list[CardView] = field(default_factory=list)


def safe_url(url: str) -> str | None:
    """Return ``url`` only if it is an absolute http(s) URL, else None."""
    candidate = url.strip()
    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None
    if parts.scheme.lower() in ("http", "https") and parts.netloc:
        return candidate
    return None


def _escape_list_marker(match: re.Match[str]) -> str:
    bullet, number, delimiter = match.groups()
    return f"\\{bullet}" if bullet else f"{number}\\{delimiter}"


def md_escape(text: str) -> str:
    """Escape Markdown structure characters and collapse whitespace to one line."""
    one_line = _WHITESPACE.sub(" ", text).strip()
    escaped = _MD_SPECIAL.sub(r"\\\1", one_line)
    return _MD_LINE_START.sub(_escape_list_marker, escaped)


def md_url(url: str) -> str:
    """Make a URL safe inside a Markdown link destination."""
    replacements = {" ": "%20", "(": "%28", ")": "%29", "<": "%3C", ">": "%3E", "\n": "%0A"}
    return "".join(replacements.get(ch, ch) for ch in url)


def _format_amount(value: float) -> str:
    return f"{value:,.0f}"


def format_salary(job: Job) -> str:
    """Human salary text such as ``EUR 60,000 - 80,000 / year``; empty if unknown."""
    low, high = job.salary_min, job.salary_max
    if low is None and high is None:
        return ""
    if low is not None and high is not None and low != high:
        amount = f"{_format_amount(low)} - {_format_amount(high)}"
    elif low is not None and high is not None:
        amount = _format_amount(low)
    elif low is not None:
        amount = f"from {_format_amount(low)}"
    else:
        assert high is not None
        amount = f"up to {_format_amount(high)}"
    currency = f"{job.salary_currency} " if job.salary_currency else ""
    period = f" / {_PERIOD_TEXT[job.salary_period]}" if job.salary_period else ""
    return f"{currency}{amount}{period}"


def source_label(name: str) -> str:
    """Readable source name for the digest (sources such as Remotive require attribution)."""
    return _SOURCE_LABELS.get(name) or name.replace("_", " ").title()


def eligibility_chip(job: Job, remote_from: str | None) -> tuple[str, str]:
    """Short "who can apply" text and its kind for a remote job; ``("", "")`` for others.

    Built from the same parser as the hard filter (``normalize.remote_regions``).
    """
    if job.remote_type is not RemoteType.REMOTE:
        return "", ""
    found: RemoteEligibility = remote_regions(job.location, job.description)
    if found.explicit_worldwide:
        return "Open worldwide", "open"
    if not found.restricted:  # includes a bare "Remote": it does not say who may apply
        return "Region unclear", "unclear"
    if remote_from is not None and found.allows(remote_from) is not False:
        return f"Open to {found.describe()}", "open"
    return f"Limited to {found.describe()}", "limited"


def _card(entry: ScoredJob, profile_name: str, remote_from: str | None = None) -> CardView:
    job, result = entry.job, entry.result
    eligibility, eligibility_kind = eligibility_chip(job, remote_from)
    short_id = job.job_id[:SHORT_ID_LEN]
    profile_opt = f" --profile {profile_name}" if profile_name else ""
    return CardView(
        score=result.score,
        title=job.title,
        url=safe_url(job.url),
        raw_url=job.url,
        company=job.company,
        location=job.location,
        remote=_REMOTE_TEXT.get(job.remote_type, ""),
        salary=format_salary(job),
        source=source_label(job.source),
        posted=job.posted_at.strftime("%Y-%m-%d") if job.posted_at else "",
        summary=result.fit_summary,
        matched=list(result.matched_skills),
        missing=list(result.missing_skills),
        red_flags=list(result.red_flags),
        seniority=_SENIORITY_TEXT.get(result.seniority_match, ""),
        short_id=short_id,
        mark_cmd=f"job-scout mark {short_id} shortlisted{profile_opt}",
        mark_head=f"job-scout mark {short_id} shortlisted",
        mark_opt=profile_opt.strip(),
        tailor_cmd=f"job-scout tailor {short_id}{profile_opt}",
        eligibility=eligibility,
        eligibility_kind=eligibility_kind,
    )


def select_entries(entries: Sequence[ScoredJob], limit: int) -> list[ScoredJob]:
    """Drop LOW-tier entries, sort by score (high first, stable) and cap at ``limit``."""
    shown = [e for e in entries if e.tier is not Tier.LOW]
    shown.sort(key=lambda e: e.result.score, reverse=True)
    return shown[:limit]


def build_sections(
    entries: Sequence[ScoredJob], profile_name: str, remote_from: str | None = None
) -> list[SectionView]:
    """Group already-selected entries by tier, skipping empty tiers."""
    sections: list[SectionView] = []
    for tier in _TIER_ORDER:
        cards = [_card(e, profile_name, remote_from) for e in entries if e.tier is tier]
        if cards:
            sections.append(SectionView(tier.value, _TIER_LABELS[tier], _TIER_BLURBS[tier], cards))
    return sections


def _format_cost(cost: float | None, tokens: int) -> str:
    if cost is None:
        return "cost unknown" if tokens else "no AI cost"
    if 0 < cost < 0.005:
        return "under $0.01"
    return f"${cost:.2f}"


def _cost_line(stats: RunStats) -> str:
    tokens = stats.usage.total_tokens
    return f"AI model {stats.model}, {tokens:,} tokens, cost {_format_cost(stats.cost_usd, tokens)}"


def hidden_note(entries: Sequence[ScoredJob], limit: int) -> str:
    """Say why some scored jobs are not in the digest; empty when all of them are shown."""
    below = sum(1 for e in entries if e.tier is Tier.LOW)
    over_cap = max(0, len(entries) - below - limit)
    parts: list[str] = []
    if below:
        parts.append(f"{below} scored below {TIER_STRETCH_MIN}")
    if over_cap:
        parts.append(f"{over_cap} more cut by the cap of {limit} per digest")
    return f"Not shown: {', '.join(parts)}." if parts else ""


def _make_env(*, html: bool) -> Environment:
    # The HTML template is named ``*.html.j2``, which ``select_autoescape(["html"])`` would
    # not match, so autoescape is switched on explicitly for the HTML environment.
    env = Environment(
        loader=PackageLoader("job_scout.report", "templates"),
        autoescape=html,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
    env.filters["md"] = md_escape
    env.filters["mdurl"] = md_url
    return env


def _context(entries: Sequence[ScoredJob], profile: Profile, stats: RunStats) -> dict[str, object]:
    shown = select_entries(entries, profile.results_per_digest)
    return {
        "profile_name": profile.name or "profile",
        "run_date": stats.started_at.strftime("%Y-%m-%d %H:%M UTC"),
        "stats": stats,
        "cost_line": _cost_line(stats),
        "sections": build_sections(shown, profile.name, profile.remote_from),
        "shown": len(shown),
        "hidden_note": hidden_note(entries, profile.results_per_digest),
    }


def render_digest(
    entries: Sequence[ScoredJob], profile: Profile, stats: RunStats
) -> tuple[str, str]:
    """Render the digest; returns ``(html, markdown)``."""
    context = _context(entries, profile, stats)
    html = _make_env(html=True).get_template("digest.html.j2").render(**context)
    markdown = _make_env(html=False).get_template("digest.md.j2").render(**context)
    return html, markdown


def render_email_html(entries: Sequence[ScoredJob], profile: Profile, stats: RunStats) -> str:
    """Render the email variant: literal colours and inline styles, no CSS variables.

    Gmail and Outlook ignore ``var(--x)`` and often drop ``<style>`` blocks, so every
    essential style sits on the element itself. Same data, escaping and link rule as
    ``render_digest``; the file written to disk stays the browser version.
    """
    context = _context(entries, profile, stats)
    return _make_env(html=True).get_template("digest_email.html.j2").render(**context)


def write_digest(
    html: str,
    markdown: str,
    reports_dir: Path,
    *,
    started_at: datetime,
    dry_run: bool = False,
) -> tuple[Path, Path]:
    """Write timestamped digest files plus ``latest.*`` copies; returns both paths."""
    target = reports_dir / "dry-run" if dry_run else reports_dir
    target.mkdir(parents=True, exist_ok=True)
    stamp = started_at.strftime("%Y%m%d-%H%M%S")
    html_path = target / f"digest-{stamp}.html"
    md_path = target / f"digest-{stamp}.md"
    html_path.write_text(html, encoding="utf-8")
    md_path.write_text(markdown, encoding="utf-8")
    shutil.copyfile(html_path, target / "latest.html")
    shutil.copyfile(md_path, target / "latest.md")
    logger.info("digest written path=%s dry_run=%s", html_path.name, dry_run)
    return html_path, md_path


def latest_digest(reports_dir: Path) -> Path | None:
    """Path of ``latest.html`` if it exists, else None."""
    path = reports_dir / "latest.html"
    return path if path.is_file() else None
