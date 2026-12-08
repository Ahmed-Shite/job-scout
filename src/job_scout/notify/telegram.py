"""Telegram Bot API delivery (WP9b)."""

from __future__ import annotations

import html
import logging
from collections.abc import Sequence

import httpx

from job_scout.interfaces import NotifyError, ScoredJob, Settings
from job_scout.report.digest import SHORT_ID_LEN, needs_relocation, safe_url, select_entries

logger = logging.getLogger("job_scout.notify.telegram")

MAX_MESSAGE_CHARS = 4000  # Telegram's hard limit is 4096; keep a margin
API_ROOT = "https://api.telegram.org"
TIMEOUT_S = 20.0


_MAX_URL_CHARS = 1000
_SUMMARY_LIMITS: tuple[int | None, ...] = (None, 400, 200, 100, 0)


RELOCATION_LINE = "Needs relocation or local work rights"


def _render_entry(
    index: int,
    entry: ScoredJob,
    summary_limit: int | None,
    *,
    link: bool,
    relocation: bool = False,
) -> str:
    """One job block. Untrusted text is clipped BEFORE escaping, so entities stay whole."""
    job, result = entry.job, entry.result
    title = html.escape(_clip(job.title, 200), quote=False)
    url = safe_url(job.url) if link else None
    if url is not None and len(url) > _MAX_URL_CHARS:
        url = None
    heading = f'<a href="{html.escape(url, quote=True)}">{title}</a>' if url else title
    where = _clip(", ".join(p for p in (job.company, job.location) if p), 200)
    summary = result.fit_summary
    if summary_limit is not None:
        summary = _clip(summary, summary_limit) if summary_limit else ""
    lines = [
        f"{index}. <b>{result.score}</b> {heading}",
        html.escape(where, quote=False),
        f"<i>{RELOCATION_LINE}</i>" if relocation else "",
        html.escape(summary, quote=False),
        f"id <code>{html.escape(job.job_id[:SHORT_ID_LEN])}</code>",
    ]
    return "\n".join(line for line in lines if line)


def _format_entry(index: int, entry: ScoredJob, *, relocation: bool = False) -> str:
    """One job block that never exceeds ``MAX_MESSAGE_CHARS`` once escaped."""
    for link in (True, False):
        for limit in _SUMMARY_LIMITS:
            block = _render_entry(index, entry, limit, link=link, relocation=relocation)
            if len(block) <= MAX_MESSAGE_CHARS:
                return block
    return _render_entry(
        index, entry, 0, link=False, relocation=relocation
    )  # always short: title and place are clipped


def _clip(text: str, limit: int) -> str:
    """Shorten untrusted text so one entry can never exceed a message."""
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def _chunk(blocks: Sequence[str], limit: int) -> list[str]:
    messages: list[str] = []
    current = ""
    for block in blocks:
        if not block.strip():
            continue
        joined = f"{current}\n\n{block}" if current else block
        if len(joined) <= limit:
            current = joined
        else:
            if current:
                messages.append(current)
            current = block
    if current:
        messages.append(current)
    return messages


def format_telegram_messages(
    entries: Sequence[ScoredJob], top_n: int, remote_from: str | None = None
) -> list[str]:
    """Format the top ``top_n`` jobs as HTML messages of at most 4000 characters.

    With ``remote_from`` set, jobs that need relocation or local work rights come last and
    carry a one-line note, like the digest.
    """
    shown = select_entries(entries, top_n, remote_from)
    if not shown:
        return ["job-scout: no new matching jobs this run."]
    header = f"<b>job-scout: {len(shown)} new matches</b>"
    blocks = [header] + [
        _format_entry(i, e, relocation=needs_relocation(e.job, remote_from))
        for i, e in enumerate(shown, start=1)
    ]
    return _chunk(blocks, MAX_MESSAGE_CHARS)


def _post_message(client: httpx.Client, url: str, chat_id: str, text: str) -> None:
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        response = client.post(url, json=payload)
    except httpx.HTTPError as exc:
        # The request URL contains the bot token, so never include it in the message.
        raise NotifyError(f"Telegram request failed ({type(exc).__name__})") from None
    if response.status_code != 200:
        raise NotifyError(
            f"Telegram API error (HTTP {response.status_code}): {_api_description(response)}",
            hint="check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env",
        )


def _api_description(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return "no details"
    description = data.get("description") if isinstance(data, dict) else None
    return str(description)[:200] if description else "no details"


def send_telegram(
    settings: Settings,
    entries: Sequence[ScoredJob],
    top_n: int,
    *,
    remote_from: str | None = None,
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Send the top jobs through the Bot API; raises ``NotifyError``."""
    if settings.telegram_bot_token is None or not settings.telegram_chat_id:
        raise NotifyError(
            "Telegram is not configured", hint="set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID"
        )
    token = settings.telegram_bot_token.get_secret_value()
    url = f"{API_ROOT}/bot{token}/sendMessage"
    messages = format_telegram_messages(entries, top_n, remote_from)
    with httpx.Client(transport=transport, timeout=TIMEOUT_S) as client:
        for text in messages:
            _post_message(client, url, settings.telegram_chat_id, text)
    logger.info("telegram sent messages=%d", len(messages))
