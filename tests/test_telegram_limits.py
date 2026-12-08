"""Telegram messages stay under the limit after HTML escaping, and are never empty."""

from __future__ import annotations

import re
from collections.abc import Callable

from job_scout.interfaces import Job, ScoredJob, ScoreResult
from job_scout.notify.telegram import MAX_MESSAGE_CHARS, _chunk, format_telegram_messages

LIMIT = 4096


def _entry(make_job: Callable[..., Job], **overrides: str) -> ScoredJob:
    summary = overrides.pop("summary", "Fits well. Mind the level.")
    return ScoredJob(
        job=make_job(**overrides),
        result=ScoreResult(score=80, fit_summary=summary),
        model="m",
        profile_hash="h",
        prompt_version="v",
    )


def _no_broken_entities(text: str) -> bool:
    return not re.search(r"&[a-z#0-9]*$", text) and text.count("<") == text.count(">")


def test_escaping_heavy_text_cannot_overflow(make_job: Callable[..., Job]) -> None:
    nasty = "&<>" * 200  # every character grows when escaped
    entry = _entry(
        make_job,
        title=nasty,
        company=nasty,
        location=nasty,
        url="https://example.com/?" + "&" * 900,
        summary=("A & B < C. " * 60)[:600],
    )
    messages = format_telegram_messages([entry], top_n=1)
    assert messages
    for message in messages:
        assert 0 < len(message) <= LIMIT
        assert len(message) <= MAX_MESSAGE_CHARS
        assert _no_broken_entities(message)


def test_clipping_never_cuts_an_entity(make_job: Callable[..., Job]) -> None:
    entry = _entry(make_job, summary="&" * 600)
    (message,) = format_telegram_messages([entry], top_n=1)
    assert "&amp;" in message
    assert not re.search(r"&(?!amp;|lt;|gt;|quot;)", message)


def test_chunk_never_emits_an_empty_message() -> None:
    assert _chunk(["", "   "], 100) == []
    huge = "x" * 150
    messages = _chunk([huge, "short"], 100)
    assert messages == [huge, "short"]
    assert all(m.strip() for m in messages)
