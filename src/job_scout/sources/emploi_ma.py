"""Emploi.ma (https://www.emploi.ma): public HTML job search, parsed with BeautifulSoup.

The live site sits behind a Cloudflare challenge that answers honest clients
with HTTP 403. We do not evade it, so the source is off by default; ``parse``
is written against the site's public card layout and tested on a fixture.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup, Tag

from job_scout.interfaces import HealthStatus, Job, Profile, SourceHealth
from job_scout.normalize import detect_language, html_to_text, infer_contract_type, parse_datetime
from job_scout.sources._http import HttpClient

logger = logging.getLogger(__name__)

BASE_URL = "https://www.emploi.ma"
SEARCH_URL = BASE_URL + "/recherche-jobs-maroc/"
MAX_PAGES = 3
_DMY_RE = re.compile(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})")
_ID_RE = re.compile(r"-(\d+)/?$")


def _label_value(card: Tag, label: str) -> str:
    """Value of the ``<li>Label : <strong>value</strong></li>`` entry, or ''."""
    for item in card.find_all("li"):
        if label in item.get_text(" ", strip=True).casefold():
            strong = item.find("strong")
            return strong.get_text(" ", strip=True) if strong else ""
    return ""


def _posted_at(card: Tag) -> datetime | None:
    """Read the publication date from ``<time>`` (``dd.mm.yyyy`` text or datetime attribute)."""
    node = card.find("time")
    if not isinstance(node, Tag):
        return None
    match = _DMY_RE.search(node.get_text(" ", strip=True))
    if match:
        day, month, year = (int(g) for g in match.groups())
        try:
            return datetime(year, month, day, tzinfo=UTC)
        except ValueError:
            return None
    stamp = node.get("datetime")
    return parse_datetime(stamp) if isinstance(stamp, str) else None


def _parse_card(card: Tag, now: datetime) -> Job | None:
    """Build one job from a card; None if it lacks a title or link."""
    link = card.select_one("h2 a[href], h3 a[href]")
    if link is None:
        return None
    title = link.get_text(" ", strip=True)
    url = urljoin(BASE_URL, str(link["href"]))
    company_node = card.select_one(".card-job-company, .company-name")
    company = company_node.get_text(" ", strip=True) if company_node else ""
    description_node = card.select_one(".card-job-description")
    description = html_to_text(str(description_node)) if description_node else ""
    contract = _label_value(card, "contrat")
    id_match = _ID_RE.search(url)
    return Job(
        title=title,
        company=company or "Unknown company",
        location=_label_value(card, "région"),
        country="MA",
        description=description,
        url=url,
        source="emploi_ma",
        source_job_id=id_match.group(1) if id_match else None,
        posted_at=_posted_at(card),
        fetched_at=now,
        contract_type=infer_contract_type(contract),
        language=detect_language(f"{title}. {description}"),
    )


def parse(html: str) -> list[Job]:
    """Turn a search results page into jobs (pure function, tested on fixtures)."""
    now = datetime.now(UTC)
    jobs: list[Job] = []
    for card in BeautifulSoup(html, "html.parser").select("div.card-job"):
        try:
            job = _parse_card(card, now)
        except (KeyError, TypeError, ValueError) as exc:  # pydantic errors are ValueErrors
            logger.debug("skipping malformed card error=%s", exc)
            continue
        if job is not None:
            jobs.append(job)
    return jobs


class EmploiMaSource:
    """Emploi.ma job listings (Morocco)"""

    name = "emploi_ma"
    description = "Emploi.ma job listings (Morocco)"
    enabled_by_default = False
    disabled_reason: str | None = (
        "emploi.ma answers automated clients with a Cloudflare challenge (HTTP 403); "
        "no evasion is attempted"
    )

    def __init__(self, http: HttpClient | None = None) -> None:
        """Remember an optional injected HTTP client; no network access."""
        self._http = http

    def _client(self) -> HttpClient:
        if self._http is None:
            self._http = HttpClient(self.name, min_interval_s=2.0)
        return self._http

    def _search(self, term: str, page: int) -> list[Job]:
        params = {"page": page} if page else None
        return parse(self._client().get_text(SEARCH_URL + quote(term), params=params))

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        """Fetch at most ``limit`` jobs matching the profile."""
        want = min(limit, profile.source_config(self.name).max_results)
        seen: set[str] = set()
        jobs: list[Job] = []
        for term in profile.search_terms_for(self.name):
            for page in range(MAX_PAGES):
                batch = [j for j in self._search(term, page) if j.url not in seen]
                if not batch:
                    break
                seen.update(j.url for j in batch)
                jobs.extend(batch)
                if len(jobs) >= want:
                    return jobs[:want]
        return jobs[:want]

    def health_check(self) -> SourceHealth:
        """One small live request; never raises."""
        start = time.monotonic()
        try:
            count = len(self._search("python", 0))
        except Exception as exc:  # health checks never raise
            return SourceHealth(name=self.name, status=HealthStatus.FAILING, message=str(exc))
        status = HealthStatus.OK if count else HealthStatus.DEGRADED
        latency = int((time.monotonic() - start) * 1000)
        return SourceHealth(name=self.name, status=status, latency_ms=latency, sample_count=count)


SOURCE = EmploiMaSource()
