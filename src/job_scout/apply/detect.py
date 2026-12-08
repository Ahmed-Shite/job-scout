"""Recognise the hiring system behind an application URL."""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import urlsplit


class HiringSystem(StrEnum):
    """Applicant tracking systems the assistant knows by name."""

    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"
    WORKABLE = "workable"
    GENERIC = "generic"


_HOSTS: tuple[tuple[re.Pattern[str], HiringSystem], ...] = (
    (re.compile(r"^(?:job-)?boards(?:\.[a-z]+)?\.greenhouse\.io$"), HiringSystem.GREENHOUSE),
    (re.compile(r"^jobs(?:\.[a-z]+)?\.lever\.co$"), HiringSystem.LEVER),
    (re.compile(r"^jobs\.ashbyhq\.com$"), HiringSystem.ASHBY),
    (re.compile(r"^apply\.workable\.com$"), HiringSystem.WORKABLE),
)
# Company pages often embed the form; these markers show which system it is.
_EMBED_MARKERS: tuple[tuple[str, HiringSystem], ...] = (
    ("greenhouse.io/embed", HiringSystem.GREENHOUSE),
    ("grnhse_iframe", HiringSystem.GREENHOUSE),
    ("jobs.lever.co", HiringSystem.LEVER),
    ("jobs.ashbyhq.com", HiringSystem.ASHBY),
    ("apply.workable.com", HiringSystem.WORKABLE),
)


def detect_system(url: str, page_html: str = "") -> HiringSystem:
    """The hiring system for ``url``; ``page_html`` (optional) catches embedded forms."""
    host = (urlsplit(url).hostname or "").lower()
    for pattern, system in _HOSTS:
        if pattern.match(host):
            return system
    lowered = page_html.lower()
    for marker, system in _EMBED_MARKERS:
        if marker in lowered:
            return system
    return HiringSystem.GENERIC
