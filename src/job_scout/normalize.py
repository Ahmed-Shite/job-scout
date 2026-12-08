"""Shared parsing and inference helpers, and the pipeline's normalize stage (WP1)."""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Final, NamedTuple

from bs4 import BeautifulSoup, Tag

from job_scout.interfaces import (
    ContractType,
    Job,
    RemoteType,
    SalaryPeriod,
    Seniority,
    normalize_key_text,
    utcnow,
)

logger = logging.getLogger(__name__)


class SalaryInfo(NamedTuple):
    """A parsed salary range."""

    min: float | None
    max: float | None
    currency: str | None
    period: SalaryPeriod | None


# --------------------------------------------------------------------------- #
# HTML
# --------------------------------------------------------------------------- #

_BLOCK_TAGS: Final = [
    "p",
    "div",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "table",
    "section",
    "article",
    "blockquote",
]


def html_to_text(html: str) -> str:
    """Convert HTML to readable plain text."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert(0, "- ")
        li.append("\n")
    for block in soup.find_all(_BLOCK_TAGS):
        if isinstance(block, Tag):
            block.insert(0, "\n")
            block.append("\n")
    text = soup.get_text().replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --------------------------------------------------------------------------- #
# Dates
# --------------------------------------------------------------------------- #

_UNIT_SECONDS: Final = {
    "minute": 60,
    "min": 60,
    "hour": 3600,
    "heure": 3600,
    "day": 86400,
    "jour": 86400,
    "week": 7 * 86400,
    "semaine": 7 * 86400,
    "month": 30 * 86400,
    "mois": 30 * 86400,
}
_RELATIVE_RE: Final = re.compile(
    r"(?:il y a\s+)?(\d+)\+?\s*(minute|min|hour|heure|day|jour|week|semaine|month|mois)s?"
    r"(?:\s+ago)?"
)
_NOW_WORDS: Final = frozenset({"today", "now", "just now", "aujourd'hui", "aujourd\u2019hui"})
_EPOCH_MS_THRESHOLD: Final = 100_000_000_000


def _parse_relative(text: str, now: datetime) -> datetime | None:
    """Parse "today", "3 days ago", "il y a 2 heures" ... relative to ``now``."""
    if text in _NOW_WORDS:
        return now
    if text in {"yesterday", "hier"}:
        return now - timedelta(days=1)
    match = _RELATIVE_RE.fullmatch(text)
    if match is None or not (text.endswith("ago") or text.startswith("il y a")):
        return None
    return now - timedelta(seconds=_UNIT_SECONDS[match.group(2)] * int(match.group(1)))


def _to_aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _from_epoch(number: float) -> datetime | None:
    seconds = number / 1000 if abs(number) >= _EPOCH_MS_THRESHOLD else number
    try:
        return datetime.fromtimestamp(seconds, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _parse_text_date(text: str, now: datetime) -> datetime | None:
    lowered = text.lower()
    relative = _parse_relative(lowered, now)
    if relative is not None:
        return relative
    if re.fullmatch(r"\d{9,13}(?:\.\d+)?", lowered):
        return _from_epoch(float(lowered))
    try:
        return _to_aware(datetime.fromisoformat(text))
    except ValueError:
        pass
    try:
        return _to_aware(parsedate_to_datetime(text))
    except (TypeError, ValueError, IndexError):
        return None


def parse_datetime(
    value: str | int | float | datetime | None, *, now: datetime | None = None
) -> datetime | None:
    """Parse ISO, RFC 2822, epoch seconds or relative phrases into UTC; None if unknown."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return _to_aware(value)
    if isinstance(value, int | float):
        return _from_epoch(float(value))
    text = value.strip()
    if not text:
        return None
    return _parse_text_date(text, _to_aware(now) if now is not None else utcnow())


# --------------------------------------------------------------------------- #
# Remote type
# --------------------------------------------------------------------------- #

_HYBRID_RE: Final = re.compile(
    r"\bhybrid\w*|\bhybride\b|partial(?:ly)? remote|t[ée]l[ée]travail partiel"
    r"|\d\s*(?:days?|jours?)\s*(?:per week|a week|/\s*week|par semaine)?\s*"
    r"(?:remote|in[- ]office|on[- ]?site)"
)
_NOT_REMOTE_RE: Final = re.compile(r"\b(?:no|not|non|without|sans)[ -]remote\b|\bremote[ -]not\b")
_REMOTE_RE: Final = re.compile(
    r"\bremote\w*|work(?:ing)? from home|\bwfh\b|t[ée]l[ée]travail"
    r"|[àa] distance|\banywhere\b"
)
_ONSITE_RE: Final = re.compile(
    r"\bon[- ]?site\b|\bin[- ]office\b|\bin[- ]person\b|pr[ée]sentiel|\bsur site\b"
)


def infer_remote_type(*texts: str) -> RemoteType:
    """Infer the work mode from free text."""
    text = " ".join(texts).casefold()
    if _HYBRID_RE.search(text):
        return RemoteType.HYBRID
    if _NOT_REMOTE_RE.search(text):
        return RemoteType.ONSITE
    if _REMOTE_RE.search(text):
        return RemoteType.REMOTE
    if _ONSITE_RE.search(text):
        return RemoteType.ONSITE
    return RemoteType.UNKNOWN


# --------------------------------------------------------------------------- #
# Country
# --------------------------------------------------------------------------- #

_COUNTRY_NAMES: Final[dict[str, tuple[str, ...]]] = {
    "FR": ("france",),
    "MA": ("morocco", "maroc"),
    "US": ("united states", "united states of america", "usa", "us", "etats unis"),
    "GB": ("united kingdom", "uk", "great britain", "england", "scotland", "wales", "royaume uni"),
    "DE": ("germany", "deutschland", "allemagne"),
    "ES": ("spain", "espana", "espagne"),
    "IT": ("italy", "italia", "italie"),
    "NL": ("netherlands", "the netherlands", "holland", "nederland", "pays bas"),
    "BE": ("belgium", "belgique", "belgie"),
    "CH": ("switzerland", "suisse", "schweiz"),
    "LU": ("luxembourg",),
    "IE": ("ireland", "irlande"),
    "PT": ("portugal",),
    "AT": ("austria", "autriche", "osterreich"),
    "PL": ("poland", "pologne", "polska"),
    "SE": ("sweden", "suede", "sverige"),
    "NO": ("norway", "norvege", "norge"),
    "DK": ("denmark", "danemark", "danmark"),
    "FI": ("finland", "finlande", "suomi"),
    "CZ": ("czech republic", "czechia", "tchequie"),
    "RO": ("romania", "roumanie"),
    "GR": ("greece", "grece"),
    "HU": ("hungary", "hongrie"),
    "BG": ("bulgaria", "bulgarie"),
    "HR": ("croatia", "croatie"),
    "UA": ("ukraine",),
    "TR": ("turkey", "turkiye", "turquie"),
    "IL": ("israel",),
    "CA": ("canada",),
    "AU": ("australia", "australie"),
    "NZ": ("new zealand", "nouvelle zelande"),
    "IN": ("india", "inde"),
    "SG": ("singapore", "singapour"),
    "JP": ("japan", "japon"),
    "CN": ("china", "chine"),
    "AE": ("united arab emirates", "uae", "emirats arabes unis"),
    "SA": ("saudi arabia", "arabie saoudite"),
    "QA": ("qatar",),
    "EG": ("egypt", "egypte"),
    "TN": ("tunisia", "tunisie"),
    "DZ": ("algeria", "algerie"),
    "SN": ("senegal",),
    "CI": ("ivory coast", "cote d ivoire"),
    "NG": ("nigeria",),
    "KE": ("kenya",),
    "ZA": ("south africa", "afrique du sud"),
    "BR": ("brazil", "bresil", "brasil"),
    "MX": ("mexico", "mexique"),
    "AR": ("argentina", "argentine"),
    "CL": ("chile", "chili"),
    "CO": ("colombia", "colombie"),
    "PH": ("philippines",),
    "VN": ("vietnam",),
    "ID": ("indonesia", "indonesie"),
    "MY": ("malaysia", "malaisie"),
    "TH": ("thailand", "thailande"),
    "PK": ("pakistan",),
}
_CITIES: Final[dict[str, tuple[str, ...]]] = {
    "FR": (
        "paris",
        "lyon",
        "marseille",
        "toulouse",
        "nantes",
        "bordeaux",
        "lille",
        "nice",
        "strasbourg",
        "rennes",
        "montpellier",
        "grenoble",
    ),
    "MA": ("casablanca", "rabat", "marrakech", "tangier", "tanger", "fes", "agadir", "tetouan"),
    "GB": ("london", "londres", "manchester", "edinburgh", "birmingham", "bristol", "glasgow"),
    "DE": ("berlin", "munich", "munchen", "hamburg", "frankfurt", "cologne", "koln", "stuttgart"),
    "ES": ("madrid", "barcelona", "barcelone", "valencia", "seville"),
    "IT": ("rome", "roma", "milan", "milano", "turin", "torino"),
    "NL": ("amsterdam", "rotterdam", "utrecht", "eindhoven"),
    "BE": ("brussels", "bruxelles", "antwerp", "anvers"),
    "CH": ("zurich", "geneva", "geneve", "lausanne", "basel", "bale"),
    "PT": ("lisbon", "lisbonne", "lisboa", "porto"),
    "IE": ("dublin", "cork"),
    "AT": ("vienna", "vienne", "wien"),
    "PL": ("warsaw", "varsovie", "krakow", "cracovie", "wroclaw"),
    "SE": ("stockholm", "gothenburg"),
    "NO": ("oslo",),
    "DK": ("copenhagen", "copenhague"),
    "FI": ("helsinki",),
    "CZ": ("prague",),
    "US": ("new york", "san francisco", "seattle", "austin", "boston", "chicago", "los angeles"),
    "CA": ("toronto", "vancouver", "montreal", "ottawa"),
    "AU": ("sydney", "melbourne"),
    "IN": ("bangalore", "bengaluru", "mumbai", "delhi", "hyderabad", "pune"),
    "JP": ("tokyo",),
    "AE": ("dubai", "abu dhabi"),
    "EG": ("cairo", "le caire"),
    "TN": ("tunis",),
    "DZ": ("algiers", "alger"),
    "SN": ("dakar",),
    "NG": ("lagos",),
    "KE": ("nairobi",),
    "ZA": ("cape town", "johannesburg"),
    "BR": ("sao paulo",),
    "MX": ("mexico city",),
    "IL": ("tel aviv",),
    "TR": ("istanbul",),
}
_PLACE_TO_COUNTRY: Final[dict[str, str]] = {
    normalize_key_text(name): code
    for table in (_COUNTRY_NAMES, _CITIES)
    for code, names in table.items()
    for name in names
}
_ISO_CODES: Final = frozenset(_COUNTRY_NAMES)
_LOCATION_SPLIT_RE: Final = re.compile(r"[,;|()/\u2013\u2014]|\s-\s")
_MAX_PLACE_WORDS: Final = 4


def _country_from_ngrams(location: str) -> str | None:
    """Fallback: look for any known place name inside the normalised location."""
    tokens = normalize_key_text(location).split()
    for size in range(min(_MAX_PLACE_WORDS, len(tokens)), 0, -1):
        for start in range(len(tokens) - size, -1, -1):
            code = _PLACE_TO_COUNTRY.get(" ".join(tokens[start : start + size]))
            if code is not None:
                return code
    return None


def infer_country(location: str) -> str | None:
    """Infer an ISO alpha-2 country code from a location string."""
    parts: list[str] = [str(p).strip() for p in _LOCATION_SPLIT_RE.split(location) if p.strip()]
    for part in reversed(parts):
        code = _PLACE_TO_COUNTRY.get(normalize_key_text(part))
        if code is not None:
            return code
        if len(part) == 2 and part.isupper() and part in _ISO_CODES:
            return part
    return _country_from_ngrams(location)


# --------------------------------------------------------------------------- #
# Language
# --------------------------------------------------------------------------- #

_STOPWORD_SOURCE: Final[dict[str, str]] = {
    "en": "the and of to in for with is are on as we you our your will be have or at by from this "
    "that an it their about who what which work team experience skills role",
    "fr": "le les des du et un une pour avec dans sur est nous vous votre notre au aux ce cette "
    "par qui que ou sont ses leur poste équipe expérience vos rejoindre être sera",
    "de": "der die das und mit für von zu den im ist wir sie ein eine auf bei als auch nicht "
    "oder sich werden dem des einen unser unsere ihre aufgaben erfahrung",
    "es": "el los las del y para con por es que nuestro nuestra se su al como más una nos "
    "tu experiencia equipo puesto trabajo",
    "nl": "het een en van voor met op is je ons onze bij naar ook niet zijn wij jij ervaring "
    "functie werken",
    "pt": "os as do da em um uma para com por é não mais nosso nossa ao você nós "
    "experiência equipe vaga trabalho",
    "it": "il lo gli di della e che è nostro nostra si come più sono per con "
    "esperienza squadra lavoro ruolo",
}
_MIN_LANGUAGE_HITS: Final = 2
_LANGUAGE_SAMPLE_CHARS: Final = 4000
_ARABIC_MIN_CHARS: Final = 10
_ARABIC_SHARE: Final = 0.3


def _build_stopwords() -> dict[str, frozenset[str]]:
    """Per-language stop words, dropping words that appear in more than one language."""
    sets = {lang: set(words.split()) for lang, words in _STOPWORD_SOURCE.items()}
    counts = Counter(word for words in sets.values() for word in words)
    return {lang: frozenset(w for w in words if counts[w] == 1) for lang, words in sets.items()}


_STOPWORDS: Final = _build_stopwords()
_WORD_RE: Final = re.compile(r"[^\W\d_]+")


def detect_language(text: str) -> str | None:
    """Detect the ISO 639-1 language of ``text`` with an offline heuristic."""
    sample = text[:_LANGUAGE_SAMPLE_CHARS]
    letters = sum(1 for ch in sample if ch.isalpha())
    arabic = sum(1 for ch in sample if "؀" <= ch <= "ۿ")
    if arabic >= _ARABIC_MIN_CHARS and arabic / max(letters, 1) > _ARABIC_SHARE:
        return "ar"
    words = _WORD_RE.findall(sample.lower())
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in _STOPWORDS.items()}
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    best_lang, best = ranked[0]
    if best < _MIN_LANGUAGE_HITS or best == ranked[1][1]:
        return None
    return best_lang


# --------------------------------------------------------------------------- #
# Contract type and seniority
# --------------------------------------------------------------------------- #

_CONTRACT_RULES: Final[tuple[tuple[ContractType, re.Pattern[str]], ...]] = tuple(
    (kind, re.compile(pattern))
    for kind, pattern in (
        (ContractType.APPRENTICESHIP, r"apprenticeship|\bapprenti\w*|alternance|\balternant\b"),
        (
            ContractType.INTERNSHIP,
            r"\binternship\b|\bintern\b|\bstagiaire\b|\bstage (?:de|d'|en|\d)",
        ),
        (ContractType.PART_TIME, r"part[- ]time|temps partiel"),
        (ContractType.FREELANCE, r"\bfreelanc\w*|\bind[ée]pendant\b|\bself[- ]employed\b"),
        (
            ContractType.TEMPORARY,
            r"\bcdd\b|fixed[- ]term|\btemporary\b|\bint[ée]rim\b|\bseasonal\b",
        ),
        (ContractType.FULL_TIME, r"\bcdi\b|\bpermanent\b"),
        (ContractType.CONTRACT, r"\bcontract(?:or)?\b|\bb2b\b"),
        (ContractType.FULL_TIME, r"full[- ]time|temps plein"),
    )
)


def infer_contract_type(text: str) -> ContractType:
    """Infer the contract type from free text."""
    lowered = text.casefold()
    for kind, pattern in _CONTRACT_RULES:
        if pattern.search(lowered):
            return kind
    return ContractType.UNKNOWN


_SENIORITY_RULES: Final[tuple[tuple[Seniority, re.Pattern[str]], ...]] = tuple(
    (level, re.compile(pattern))
    for level, pattern in (
        (
            Seniority.INTERN,
            r"\bintern(?:ship)?\b|\bstagiaire\b|\bstage\b|\bapprenti\w*|\balternan\w+"
            r"|\bwerkstudent\b",
        ),
        (
            Seniority.PRINCIPAL,
            r"\bprincipal\b|\bdistinguished\b|\bfellow\b"
            r"|\bstaff\s+(?:\w+\s+)?(?:engineer|developer|scientist|designer|architect)\b",
        ),
        (
            Seniority.LEAD,
            r"\blead\b|\bhead of\b|\bdirector\b|\bdirecteur\b|\bvp\b|\bchef de\b"
            r"|\bengineering manager\b|\bresponsable\b",
        ),
        (Seniority.SENIOR, r"\bsenior\b|\bsr\b|\bs[ée]nior\b|\bexp[ée]riment[ée]\b"),
        (
            Seniority.JUNIOR,
            r"\bjunior\b|\bjr\b|\bd[ée]butant\b|\bentry[- ]level\b|\bgraduate\b|\btrainee\b",
        ),
        (Seniority.MID, r"\bmid[- ]?level\b|\bintermediate\b|\bconfirm[ée]\b|\bmid\b"),
    )
)


def infer_seniority(title: str) -> Seniority:
    """Infer the seniority level from a job title."""
    lowered = title.casefold()
    for level, pattern in _SENIORITY_RULES:
        if pattern.search(lowered):
            return level
    return Seniority.UNKNOWN


# --------------------------------------------------------------------------- #
# Salary
# --------------------------------------------------------------------------- #

_CURRENCY_PATTERN: Final = (
    r"€|\$|£|(?<![a-z])(?:eur|euros?|usd|gbp|mad|chf|cad|dhs?|dirhams?)(?![a-z])"
)
_NUMBER_PATTERN: Final = r"\d{1,3}(?:[ ,.\u202f\u00a0]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d+)?"
_MONEY_RE: Final = re.compile(
    rf"(?P<c1>{_CURRENCY_PATTERN})?\s*(?P<n1>{_NUMBER_PATTERN})\s*(?P<k1>k(?![a-z]))?"
    rf"\s*(?P<c2>{_CURRENCY_PATTERN})?"
    rf"(?:\s*(?:-|\u2013|\u2014|to|à|and|et)\s*(?P<c3>{_CURRENCY_PATTERN})?\s*"
    rf"(?P<n2>{_NUMBER_PATTERN})\s*(?P<k2>k(?![a-z]))?\s*(?P<c4>{_CURRENCY_PATTERN})?)?"
)
_CURRENCY_CODES: Final = {
    "€": "EUR",
    "eur": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "$": "USD",
    "usd": "USD",
    "£": "GBP",
    "gbp": "GBP",
    "mad": "MAD",
    "dh": "MAD",
    "dhs": "MAD",
    "dirham": "MAD",
    "dirhams": "MAD",
    "chf": "CHF",
    "cad": "CAD",
}
_PERIOD_RULES: Final[tuple[tuple[SalaryPeriod, re.Pattern[str]], ...]] = tuple(
    (period, re.compile(pattern))
    for period, pattern in (
        (SalaryPeriod.HOUR, r"\bhour\w*|/\s*h\b|/\s*hr\b|\bheure\w*|\bhoraire\b"),
        (SalaryPeriod.DAY, r"(?<!-to-)\bday\b(?!-to-day)|\bdaily\b|\bjour\w*|\btjm\b|/\s*d\b"),
        (SalaryPeriod.MONTH, r"\bmonth\w*|\bmois\b|\bmensuel\w*|/\s*mo\b"),
        (
            SalaryPeriod.YEAR,
            r"\byear\w*|\byr\b|\bannum\b|\bannual\w*|\bp\.?a\b|\bpar an\b|/\s*an\b|\bannuel\w*",
        ),
    )
)
_MIN_ONLY_RE: Final = re.compile(r"(?:from|starting at|min(?:imum)?|à partir de)\s*$")
_MAX_ONLY_RE: Final = re.compile(r"(?:up to|max(?:imum)?|jusqu'?à)\s*$")
_ANNUAL_GUESS_MIN: Final = 20_000
_PERIOD_TAIL_CHARS: Final = 30
_GROUPED_NUMBER_RE: Final = re.compile(r"(\d{1,3}(?:[ ,.\u202f\u00a0]\d{3})+)(?:[.,](\d{1,2}))?")


def _parse_number(raw: str) -> float:
    """Parse "50,000", "50 000", "50.000", "1,234.56" or "45,5" into a float."""
    grouped = _GROUPED_NUMBER_RE.fullmatch(raw)
    if grouped is not None:
        whole = re.sub(r"\D", "", grouped.group(1))
        return float(f"{whole}.{grouped.group(2)}" if grouped.group(2) else whole)
    return float(raw.replace(",", "."))


def _apply_k(
    low: float, high: float | None, k_low: bool, k_high: bool
) -> tuple[float, float | None]:
    """Apply "k" thousands suffixes; ``50-60k`` multiplies both ends."""
    if high is not None and (k_low or k_high):
        k_low = k_low or low < 1000
        k_high = k_high or high < 1000
    return (low * 1000 if k_low else low, high * 1000 if high is not None and k_high else high)


def _bounds(before: str, low: float, high: float | None) -> tuple[float | None, float | None]:
    """Decide min/max, honouring "up to X" and "from X" for a single number."""
    if high is not None:
        return min(low, high), max(low, high)
    if _MAX_ONLY_RE.search(before):
        return None, low
    if _MIN_ONLY_RE.search(before):
        return low, None
    return low, low


def _detect_period(tail: str, top: float, has_k: bool) -> SalaryPeriod | None:
    for period, pattern in _PERIOD_RULES:
        if pattern.search(tail):
            return period
    return SalaryPeriod.YEAR if has_k or top >= _ANNUAL_GUESS_MIN else None


def parse_salary(text: str) -> SalaryInfo:
    """Parse a salary range, currency and period from free text."""
    lowered = text.lower()
    for match in _MONEY_RE.finditer(lowered):
        currency_raw = next(
            (match.group(g) for g in ("c1", "c2", "c3", "c4") if match.group(g)), None
        )
        has_k = bool(match.group("k1") or match.group("k2"))
        if currency_raw is None and not has_k:
            continue
        high = _parse_number(match.group("n2")) if match.group("n2") else None
        low, high = _apply_k(
            _parse_number(match.group("n1")), high, bool(match.group("k1")), bool(match.group("k2"))
        )
        low_out, high_out = _bounds(lowered[: match.start()], low, high)
        top = high_out if high_out is not None else (low_out or 0.0)
        tail = (
            lowered[max(0, match.start() - 8) : match.start()]
            + " "
            + lowered[match.end() : match.end() + _PERIOD_TAIL_CHARS]
        )
        currency = _CURRENCY_CODES.get(currency_raw) if currency_raw else None
        return SalaryInfo(low_out, high_out, currency, _detect_period(tail, top, has_k))
    return SalaryInfo(None, None, None, None)


# --------------------------------------------------------------------------- #
# Search-term matching for feed-style sources
# --------------------------------------------------------------------------- #

_TOKEN_RE: Final = re.compile(r"\w+")
#: Words too generic to select a job alone ("Backend Engineer" must not match every engineer).
_SEARCH_STOPWORDS: Final = frozenset(
    {
        "and", "the", "for", "with", "senior", "junior", "lead", "principal", "staff", "head",
        "chief", "associate", "intern", "mid", "level", "engineer", "engineers", "engineering",
        "developer", "developers", "development", "manager", "remote",
    }
)  # fmt: skip


def _significant_words(term: str) -> set[str]:
    """Lower-cased words of ``term`` (3+ letters) that are not generic job-title filler."""
    words = _TOKEN_RE.findall(term.casefold())
    return {w for w in words if len(w) >= 3 and w not in _SEARCH_STOPWORDS}


def matches_search_terms(text: str, terms: Sequence[str]) -> bool:
    """True if any significant word of any search term appears in ``text``.

    Used by sources whose feed has no server-side search. Matching is by whole
    word, case-insensitive. A term made only of filler words (for example
    "Senior Engineer") falls back to matching the whole phrase. The pipeline's
    hard filter and pre-rank do the fine selection afterwards.
    """
    folded = text.casefold()
    words = set(_TOKEN_RE.findall(folded))
    for term in terms:
        significant = _significant_words(term)
        if significant:
            if significant & words:
                return True
        elif term.strip() and re.search(
            rf"(?<!\w){re.escape(term.casefold().strip())}(?!\w)", folded
        ):
            return True
    return False


# --------------------------------------------------------------------------- #
# Stage
# --------------------------------------------------------------------------- #


def _fill_unknown(job: Job) -> Job:
    """Return a copy of ``job`` with still-unknown inferable fields filled in."""
    update: dict[str, object] = {}
    if job.language is None:
        update["language"] = detect_language(job.description or job.title)
    if job.remote_type == RemoteType.UNKNOWN:
        update["remote_type"] = infer_remote_type(job.title, job.location, job.description)
    if job.country is None:
        update["country"] = infer_country(job.location)
    if job.contract_type == ContractType.UNKNOWN:
        update["contract_type"] = infer_contract_type(f"{job.title} {job.description}")
    if job.seniority == Seniority.UNKNOWN:
        update["seniority"] = infer_seniority(job.title)
    return job.model_copy(update=update)


def normalize_jobs(jobs: Sequence[Job]) -> list[Job]:
    """Fill still-unknown fields of each job; returns copies."""
    result = [_fill_unknown(job) for job in jobs]
    logger.debug("normalize done count=%d", len(result))
    return result
