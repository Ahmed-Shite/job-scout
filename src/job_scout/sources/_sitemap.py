"""Sitemap helpers for sources that read job URLs from XML sitemaps."""

from __future__ import annotations

import re
import zlib

from job_scout.interfaces import SourceError
from job_scout.sources._http import HttpClient

#: Largest sitemap we accept after decompression (a gzip bomb must not fill memory).
MAX_SITEMAP_BYTES = 20 * 1024 * 1024
_GZIP_MAGIC = b"\x1f\x8b"
_LOC_RE = re.compile(r"<loc>([^<]+)</loc>(?:\s*<lastmod>([^<]+)</lastmod>)?")


def gunzip_limited(body: bytes, source: str, limit: int = MAX_SITEMAP_BYTES) -> bytes:
    """Decompress gzip ``body`` (plain bytes pass through); at most ``limit`` bytes come out."""
    if body[:2] != _GZIP_MAGIC:
        return body
    try:
        out = zlib.decompressobj(wbits=31).decompress(body, limit + 1)
    except zlib.error as exc:
        raise SourceError(source, "sitemap is not valid gzip data") from exc
    if len(out) > limit:
        raise SourceError(source, f"sitemap is larger than {limit // (1024 * 1024)} MB unpacked")
    return out


def sitemap_entries(http: HttpClient, source: str, url: str) -> list[tuple[str, str]]:
    """``(loc, lastmod)`` pairs of a (possibly gzipped) sitemap."""
    body = gunzip_limited(http.get(url).content, source)
    return [(m.group(1), m.group(2) or "") for m in _LOC_RE.finditer(body.decode("utf-8"))]


def slug_matches(url: str, terms: list[str]) -> bool:
    """Whether the job slug (last path part) contains any search term (no terms: all match)."""
    slug = url.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").casefold()
    return not terms or any(t in slug for t in terms)
