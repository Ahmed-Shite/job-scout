"""Fan-out of the digest to the enabled notification channels (WP9b)."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from job_scout.interfaces import Profile, ScoredJob, Settings, Tier
from job_scout.notify.email_smtp import send_email
from job_scout.notify.telegram import send_telegram

logger = logging.getLogger("job_scout.notify")

__all__ = ["send_notifications"]


def _attempt(channel: str, deliver: Callable[[], None]) -> bool:
    """Run one delivery; log a warning instead of raising."""
    try:
        deliver()
    except Exception as exc:  # isolation boundary: one channel must not break the run
        logger.warning("notify failed channel=%s error=%s: %s", channel, type(exc).__name__, exc)
        return False
    return True


def send_notifications(
    profile: Profile,
    settings: Settings,
    entries: Sequence[ScoredJob],
    html: str,
    markdown: str,
    email_html: str | None = None,
) -> list[str]:
    """Deliver to every enabled channel; returns channels delivered, never raises.

    ``email_html`` is the email-safe variant (literal colours, inline styles); when it is
    None the email falls back to ``html``.
    """
    delivered: list[str] = []
    count = sum(1 for e in entries if e.tier is not Tier.LOW)
    if profile.notify.email:
        if not settings.email_configured:
            logger.warning("notify skipped channel=email reason=SMTP settings incomplete")
        else:
            subject = f"job-scout: {count} new matches for {profile.name}"
            if _attempt(
                "email", lambda: send_email(settings, subject, email_html or html, markdown)
            ):
                delivered.append("email")
    if profile.notify.telegram:
        if not settings.telegram_configured:
            logger.warning("notify skipped channel=telegram reason=Telegram settings incomplete")
        else:
            top_n = profile.notify.telegram_top_n
            if _attempt(
                "telegram",
                lambda: send_telegram(settings, entries, top_n, remote_from=profile.remote_from),
            ):
                delivered.append("telegram")
    return delivered
