"""Rekrute.com HTML scraper (WP6).

Rekrute answers the honest job-scout user agent with HTTP 403 ("Access denied")
and its robots.txt disallows ``/offres.html`` for AI agents, so this source is
flagged off. The parser targets the listing markup (``li.post-id`` cards) and
is tested on a reconstructed fixture. Users can still force it on.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from job_scout.interfaces import HealthStatus, Job, Profile, SourceHealth
from job_scout.normalize import detect_language, html_to_text, infer_contract_type
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

SOURCE_NAME = "rekrute"
BASE_URL = "https://www.rekrute.com"
SEARCH_URL = f"{BASE_URL}/offres.html"
MAX_PAGES = 3
_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
_TITLE_RE = re.compile(r"^(?P<title>.+?)\s*\|\s*(?P<city>[^|()]+?)\s*(?:\([^)]*\))?\s*$")


def _text(tag: Tag | None) -> str:
    """Whitespace-normalised text of a tag, or an empty string."""
    return " ".join(tag.get_text(" ").split()) if tag is not None else ""


def _published(card: Tag) -> datetime | None:
    """Start of the 'Publication : du dd/mm/yyyy au dd/mm/yyyy' range."""
    match = _DATE_RE.search(_text(card.select_one("em.date")))
    if match is None:
        return None
    day, month, year = (int(g) for g in match.groups())
    try:
        return datetime(year, month, day, tzinfo=UTC)
    except ValueError:
        return None


def _parse_card(card: Tag, now: datetime) -> Job | None:
    """Build one job from a card; None when the title link is missing."""
    link = card.select_one("a.titreJob")
    href = link.get("href") if link else None
    if link is None or not isinstance(href, str) or not _text(link):
        return None
    raw_title = _text(link)
    match = _TITLE_RE.match(raw_title)
    title = match["title"].strip() if match else raw_title
    location = match["city"].strip() if match else ""
    logo = card.select_one("img.photo")
    company = str(logo.get("alt") or "").strip() if logo else ""
    infos = [_text(i) for i in card.select("div.info")]
    contract = next((i for i in infos if "contrat" in i.casefold()), "")
    description = html_to_text(" ".join(i for i in infos if i != contract))
    return Job(
        title=title,
        company=company or "Unknown company",
        location=location,
        country="MA",
        description=description,
        url=urljoin(BASE_URL, href),
        source=SOURCE_NAME,
        source_job_id=str(card.get("id") or "") or None,
        posted_at=_published(card),
        fetched_at=now,
        language=detect_language(description) or "fr",
        contract_type=infer_contract_type(f"{contract} {title}"),
    )


def parse(html: str) -> list[Job]:
    """Turn a results page into jobs (pure function, tested on fixtures)."""
    now = datetime.now(UTC)
    jobs: list[Job] = []
    for card in BeautifulSoup(html, "html.parser").select("li.post-id"):
        try:
            job = _parse_card(card, now)
        except (TypeError, ValueError) as exc:  # pydantic errors are ValueErrors
            logger.debug("skipping malformed rekrute card error=%s", type(exc).__name__)
            continue
        if job is not None:
            jobs.append(job)
    return jobs


class RekruteSource:
    """Rekrute.com job listings (Morocco)"""

    name = SOURCE_NAME
    description = "Rekrute.com job listings (Morocco)"
    enabled_by_default = False
    disabled_reason: str | None = (
        "Site returns HTTP 403 to non-browser clients and robots.txt disallows "
        "/offres.html for AI agents (2026-12)."
    )

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def _client(self) -> HttpClient:
        if self._http is None:
            self._http = HttpClient(self.name, min_interval_s=2.0)
        return self._http

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` jobs matching the profile (a few pages per term)."""
        limit = min(limit, profile.source_config(self.name).max_results)
        jobs: dict[str, Job] = {}
        for term in profile.search_terms_for(self.name):
            for page in range(1, MAX_PAGES + 1):
                params: dict[str, str | int] = {"s": 3, "p": page, "o": 1, "keyword": term}
                found = parse(self._client().get_text(SEARCH_URL, params=params))
                new = [j for j in found if j.job_id not in jobs]
                jobs.update((j.job_id, j) for j in new)
                if not new or len(jobs) >= limit:
                    break
            if len(jobs) >= limit:
                break
        return list(jobs.values())[:limit]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(parse(self._client().get_text(SEARCH_URL, params={"keyword": "python"})))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = RekruteSource()
