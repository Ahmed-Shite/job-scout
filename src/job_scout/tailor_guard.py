"""A cheap, deterministic check that a tailored CV adds no facts the original lacks.

It is a safety net, not a proof. It looks for four kinds of facts in the tailored CV and
reports every one that does not also appear in the original CV: organisation names,
years, email addresses and phone numbers, and web addresses. Anything it reports is a
reason to check the line by hand. Nothing here reads or logs CV content beyond the
returned findings.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"https?://[^\s)\]>\"']+")
_BARE_URL = re.compile(
    r"(?<![\w@.-])[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*"
    r"\.(?:com|org|net|io|dev|ai|fr|ma|co|me|app|eu|de|uk|us|ca|ch|be|nl|info|tech)"
    r"(?:/[^\s)\]>\"',;]*)?(?![\w@-])"
)
_PHONE = re.compile(r"(?<![\w.])\+?\d[\d ().\-]{6,}\d(?![\w])")
_YEAR_RANGE = re.compile(r"^(?:19|20)\d{2}\s*[-\u2013]\s*(?:19|20)\d{2}$")
_MIN_PHONE_DIGITS = 9
_MIN_INTL_PHONE_DIGITS = 8

_ORG_SUFFIXES = (
    r"Inc\.?|Ltd\.?|LLC|GmbH|SARL|SAS|S\.A\.|Corp\.?|Co\.|Company|Group|University|"
    r"Université|Institute|Institut|School|École|Labs?|Technologies|Consulting|"
    r"Bank|Banque|Foundation|Agency"
)
_ORG = re.compile(rf"(?<![\w])(?:[A-Z][\w&'\u2019.-]*\s+){{1,4}}(?:{_ORG_SUFFIXES})(?![\w])")
_HEADING_LINE = re.compile(r"^\s*(?:\*\*|#{3,})")
_HEADING_SPLIT = re.compile(r"\s*(?:,|\||\u00b7|\u2014|\u2013|\s-\s|\sat\s|\s@\s|/)\s*")
_PARENS = re.compile(r"\([^)]*\)")
_MARKUP = re.compile(r"[*_#`]+")
_MAX_HEADING_CHARS = 120
_MIN_SEGMENT_CHARS = 3


@dataclass(frozen=True)
class GuardFinding:
    """One fact in the tailored CV that is not in the original CV."""

    kind: str  # organisation, year, email, phone or url
    text: str


def _fold(text: str) -> str:
    """Lower-case, accent-folded, single-spaced text for comparing."""
    plain = unicodedata.normalize("NFKD", text.replace("\u2019", "'"))
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    return " ".join(plain.casefold().split())


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def _url_key(url: str) -> str:
    key = re.sub(r"^https?://", "", url.strip().casefold())
    key = key.removeprefix("www.")
    return key.rstrip("/.,;")


def _phones(text: str) -> list[str]:
    found: list[str] = []
    for match in _PHONE.finditer(text):
        candidate = match.group(0).strip()
        digits = len(_digits(candidate))
        if _YEAR_RANGE.match(candidate):
            continue
        if digits >= _MIN_PHONE_DIGITS or (
            candidate.startswith("+") and digits >= _MIN_INTL_PHONE_DIGITS
        ):
            found.append(candidate)
    return found


def _heading_segments(tailored: str) -> list[str]:
    """Pieces of entry headings (``**Role, Company** (dates)``) that name roles and places."""
    segments: list[str] = []
    for line in tailored.splitlines():
        if not _HEADING_LINE.match(line) or len(line) > _MAX_HEADING_CHARS:
            continue
        text = _MARKUP.sub("", _PARENS.sub(" ", line))
        for piece in _HEADING_SPLIT.split(text):
            piece = piece.strip(" :.")
            if len(piece) >= _MIN_SEGMENT_CHARS and piece[0].isupper() and not _digits(piece):
                segments.append(piece)
    return segments


def _organisations(tailored: str) -> list[str]:
    names = [match.group(0).strip() for match in _ORG.finditer(tailored)]
    return names + _heading_segments(tailored)


def _missing(
    candidates: list[str], kind: str, present: Callable[[str], bool]
) -> list[GuardFinding]:
    seen: set[str] = set()
    findings: list[GuardFinding] = []
    for candidate in candidates:
        key = _fold(candidate)
        if key in seen:
            continue
        seen.add(key)
        if not present(candidate):
            findings.append(GuardFinding(kind, candidate))
    return findings


def check_tailored_cv(original: str, tailored: str) -> list[GuardFinding]:
    """Facts that appear in ``tailored`` but not in ``original`` (empty list = nothing flagged)."""
    folded = _fold(original)
    original_digits = _digits(original)
    original_years = set(_YEAR.findall(original))
    emails = _EMAIL.findall(tailored)
    without_emails = _EMAIL.sub(" ", tailored)
    urls = _URL.findall(without_emails) + _BARE_URL.findall(_URL.sub(" ", without_emails))
    return [
        *_missing(_organisations(tailored), "organisation", lambda t: _fold(t) in folded),
        *_missing(_YEAR.findall(tailored), "year", lambda t: t in original_years),
        *_missing(emails, "email", lambda t: _fold(t) in folded),
        *_missing(_phones(tailored), "phone", lambda t: _digits(t) in original_digits),
        *_missing(urls, "url", lambda t: _url_key(t) in folded.replace("https://", "")),
    ]
