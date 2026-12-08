"""Logging configuration and secret redaction (WP9a).

Logs go to stderr, are quiet by default (WARNING) and never contain secrets:
every record passes through ``SecretRedactingFilter``. CV text, prompts and raw
model answers must never be logged by callers (ARCHITECTURE.md section 5.1).
"""

from __future__ import annotations

import logging
import re
import sys
from typing import TextIO

from job_scout.interfaces import Settings

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_MASK = "***"
_MIN_SECRET_CHARS = 4
_KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]{8,}")
_NOISY_LOGGERS = ("httpx", "httpcore", "LiteLLM", "litellm", "urllib3")
_SECRETS: set[str] = set()


def register_secret(value: str) -> None:
    """Register a secret value to be replaced with ``***`` in log output."""
    if len(value) >= _MIN_SECRET_CHARS:
        _SECRETS.add(value)


def register_settings_secrets(settings: Settings) -> None:
    """Register the API key, SMTP password and Telegram token of ``settings``."""
    for secret in (settings.api_key, settings.smtp_password, settings.telegram_bot_token):
        if secret is not None:
            register_secret(secret.get_secret_value())


def redact(text: str) -> str:
    """Return ``text`` with registered secrets and ``sk-...`` style keys masked."""
    for secret in sorted(_SECRETS, key=len, reverse=True):
        text = text.replace(secret, _MASK)
    return _KEY_PATTERN.sub(_MASK, text)


class SecretRedactingFilter(logging.Filter):
    """Logging filter that masks registered secrets and ``sk-...`` style keys."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Redact secrets in ``record`` and always keep it."""
        try:
            message = record.getMessage()
        except Exception:  # a malformed log call must not crash the program
            message = str(record.msg)
        redacted = redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = None
        if record.exc_info and not record.exc_text:
            formatted = logging.Formatter().formatException(record.exc_info)
            record.exc_text = redact(formatted)
        return True


class _StderrHandler(logging.StreamHandler[TextIO]):
    """Stream handler that always writes to the *current* ``sys.stderr``."""

    def __init__(self) -> None:
        super().__init__(sys.stderr)

    @property
    def stream(self) -> TextIO:
        """The live ``sys.stderr`` (it can be swapped by test runners)."""
        return sys.stderr

    @stream.setter
    def stream(self, value: TextIO) -> None:
        """Ignore assignments: the stream is always ``sys.stderr``."""


def suppress_litellm_noise() -> None:
    """Silence LiteLLM's own debug output when the library is already imported."""
    litellm = sys.modules.get("litellm")
    if litellm is not None:
        vars(litellm)["suppress_debug_info"] = True


def setup_logging(verbose: bool = False) -> None:
    """Configure stderr logging for ``job_scout`` (WARNING, or DEBUG when verbose)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler, _StderrHandler):
            root.removeHandler(handler)
    handler = _StderrHandler()
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    handler.addFilter(SecretRedactingFilter())
    root.addHandler(handler)
    root.setLevel(logging.WARNING)
    logging.getLogger("job_scout").setLevel(logging.DEBUG if verbose else logging.WARNING)
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    suppress_litellm_noise()
