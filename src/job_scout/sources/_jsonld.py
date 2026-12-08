"""schema.org JSON-LD helpers shared by sources that read ``JobPosting`` pages."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

logger = logging.getLogger(__name__)

_JSONLD_RE = re.compile(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", re.S | re.I)


def _loads(raw: str) -> Any:
    """Decode one JSON-LD block; None (ignored later) when it is not valid JSON."""
    try:
        return json.loads(raw)
    except ValueError:
        logger.debug("skipping unparsable JSON-LD block")
        return None


def job_postings(payload: Any) -> list[dict[str, Any]]:
    """Collect every ``JobPosting`` object from HTML pages, JSON-LD dicts or lists of both."""
    if isinstance(payload, str):
        return job_postings([_loads(raw) for raw in _JSONLD_RE.findall(payload)])
    if isinstance(payload, list):
        return [p for item in payload for p in job_postings(item)]
    if isinstance(payload, dict):
        if "@graph" in payload:
            return job_postings(payload["@graph"])
        kind = payload.get("@type")
        if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
            return [payload]
    return []


def text(value: Any) -> str:
    """A string from a schema.org value that may be a string or a ``{"name": ...}`` object."""
    if isinstance(value, dict):
        value = value.get("name")
    return value.strip() if isinstance(value, str) else ""


def obj(value: Any) -> dict[str, Any]:
    """The value if it is a JSON object, else an empty dict."""
    return value if isinstance(value, dict) else {}


def first(value: Any) -> Any:
    """First element of a list, else the value itself."""
    return value[0] if isinstance(value, list) and value else value
