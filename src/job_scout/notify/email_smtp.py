"""SMTP delivery, named to avoid shadowing the stdlib ``email`` package (WP9b)."""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from job_scout.interfaces import NotifyError, Settings

logger = logging.getLogger("job_scout.notify.email_smtp")

SMTP_TIMEOUT_S = 30
SMTP_SSL_PORT = 465


def _recipients(raw: str | None) -> list[str]:
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


def build_message(settings: Settings, subject: str, html: str, text: str) -> EmailMessage:
    """Build the multipart text + HTML message."""
    recipients = _recipients(settings.smtp_to)
    if not settings.smtp_from or not recipients:
        raise NotifyError("Email is not configured", hint="set SMTP_FROM and SMTP_TO in .env")
    message = EmailMessage()
    message["Subject"] = " ".join(subject.split())
    message["From"] = settings.smtp_from
    message["To"] = ", ".join(recipients)
    message.set_content(text)
    message.add_alternative(html, subtype="html")
    return message


def _deliver(settings: Settings, message: EmailMessage) -> None:
    host = settings.smtp_host or ""
    port = settings.smtp_port
    context = ssl.create_default_context()
    if port == SMTP_SSL_PORT:
        client: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT_S, context=context)
    else:
        client = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT_S)
    with client:
        if port != SMTP_SSL_PORT and settings.smtp_starttls:
            client.starttls(context=context)
        if settings.smtp_user and settings.smtp_password:
            client.login(settings.smtp_user, settings.smtp_password.get_secret_value())
        client.send_message(message)


def send_email(settings: Settings, subject: str, html: str, text: str) -> None:
    """Send a multipart email; raises ``NotifyError``."""
    if not settings.smtp_host:
        raise NotifyError("Email is not configured", hint="set SMTP_HOST in .env")
    message = build_message(settings, subject, html, text)
    try:
        _deliver(settings, message)
    except (OSError, smtplib.SMTPException, ssl.SSLError, ValueError) as exc:
        # Only the exception type is reported: messages can echo server banners or addresses.
        raise NotifyError(
            f"Email delivery failed ({type(exc).__name__})",
            hint="check SMTP_HOST, SMTP_PORT, SMTP_USER and SMTP_PASSWORD in .env",
        ) from None
    logger.info("email sent recipients=%d", len(_recipients(settings.smtp_to)))
