"""Logging configuration and secret redaction (WP9a)."""

from __future__ import annotations

import logging


def setup_logging(verbose: bool = False) -> None:
    """Configure stderr logging for ``job_scout`` (WARNING, or DEBUG when verbose)."""
    raise NotImplementedError


def register_secret(value: str) -> None:
    """Register a secret value to be replaced with ``***`` in log output."""
    raise NotImplementedError


class SecretRedactingFilter(logging.Filter):
    """Logging filter that masks registered secrets and ``sk-...`` style keys."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Redact secrets in ``record`` and always keep it."""
        raise NotImplementedError
