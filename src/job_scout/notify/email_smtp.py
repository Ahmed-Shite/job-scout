"""SMTP delivery, named to avoid shadowing the stdlib ``email`` package (WP9b)."""

from __future__ import annotations

from job_scout.interfaces import Settings


def send_email(settings: Settings, subject: str, html: str, text: str) -> None:
    """Send a multipart email; raises ``NotifyError``."""
    raise NotImplementedError
