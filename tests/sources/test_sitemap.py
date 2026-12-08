"""Sitemap helpers: bounded gzip decompression, entries, slug matching."""

from __future__ import annotations

import gzip

import httpx
import pytest

from job_scout.interfaces import SourceError
from job_scout.sources._http import HttpClient
from job_scout.sources._sitemap import gunzip_limited, sitemap_entries, slug_matches


def test_plain_bytes_pass_through() -> None:
    assert gunzip_limited(b"<urlset/>", "s") == b"<urlset/>"


def test_gzip_is_unpacked() -> None:
    assert gunzip_limited(gzip.compress(b"hello"), "s") == b"hello"


def test_gzip_bomb_is_refused() -> None:
    bomb = gzip.compress(b"0" * 5_000_000)
    assert len(bomb) < 20_000  # small on the wire, large when unpacked
    with pytest.raises(SourceError, match="larger than"):
        gunzip_limited(bomb, "wttj", limit=1_000_000)


def test_broken_gzip_is_a_source_error() -> None:
    with pytest.raises(SourceError, match="not valid gzip"):
        gunzip_limited(b"\x1f\x8b-not-really-gzip", "wttj")


def test_entries_read_loc_and_lastmod() -> None:
    xml = "<urlset><url><loc>https://x/a</loc><lastmod>2026-01-02</lastmod></url>"
    xml += "<url><loc>https://x/b</loc></url></urlset>"
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, content=gzip.compress(xml.encode()))
    )
    with HttpClient("wttj", respect_robots=False, transport=transport) as http:
        assert sitemap_entries(http, "wttj", "https://x/s.xml.gz") == [
            ("https://x/a", "2026-01-02"),
            ("https://x/b", ""),
        ]


def test_slug_matches() -> None:
    assert slug_matches("https://x/jobs/senior-data_engineer", ["data engineer"])
    assert slug_matches("https://x/jobs/anything", [])
    assert not slug_matches("https://x/jobs/chef", ["data"])
