"""Telegram Bot API delivery (WP9b)."""

from __future__ import annotations

from collections.abc import Sequence

import httpx

from job_scout.interfaces import ScoredJob, Settings


def format_telegram_messages(entries: Sequence[ScoredJob], top_n: int) -> list[str]:
    """Format the top ``top_n`` jobs as HTML messages of at most 4000 characters."""
    raise NotImplementedError


def send_telegram(
    settings: Settings,
    entries: Sequence[ScoredJob],
    top_n: int,
    *,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Send the top jobs through the Bot API; raises ``NotifyError``."""
    raise NotImplementedError
