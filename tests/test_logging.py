"""Tests for logging setup and secret redaction."""

from __future__ import annotations

import io
import logging
import sys
import types
from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from job_scout import logging_setup
from job_scout.interfaces import Settings
from job_scout.logging_setup import (
    SecretRedactingFilter,
    redact,
    register_secret,
    register_settings_secrets,
    setup_logging,
)


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    scout_level = logging.getLogger("job_scout").level
    secrets = set(logging_setup._SECRETS)
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    logging.getLogger("job_scout").setLevel(scout_level)
    logging_setup._SECRETS.clear()
    logging_setup._SECRETS.update(secrets)


def _record(msg: str, *args: object) -> logging.LogRecord:
    return logging.LogRecord("job_scout.test", logging.WARNING, __file__, 1, msg, args, None)


def test_registered_secret_is_masked_in_message_and_args() -> None:
    register_secret("hunter2-secret")
    record = _record("key=%s done", "hunter2-secret")
    assert SecretRedactingFilter().filter(record) is True
    assert record.getMessage() == "key=*** done"


def test_sk_style_keys_are_masked_without_registration() -> None:
    assert redact("token sk-abcDEF123_456-xyz here") == "token *** here"


def test_short_or_empty_secrets_are_ignored() -> None:
    register_secret("")
    register_secret("ab")
    assert redact("abab") == "abab"


def test_longer_secret_wins_over_its_prefix() -> None:
    register_secret("tokenvalue")
    register_secret("tokenvalue-extra")
    assert redact("x tokenvalue-extra y") == "x *** y"


def test_exception_text_is_redacted() -> None:
    register_secret("supersecret")
    try:
        raise ValueError("bad supersecret")
    except ValueError:
        record = logging.LogRecord(
            "job_scout.test", logging.ERROR, __file__, 1, "boom", (), sys.exc_info()
        )
    SecretRedactingFilter().filter(record)
    assert record.exc_text is not None
    assert "supersecret" not in record.exc_text
    assert "***" in record.exc_text


def test_malformed_log_call_does_not_crash_the_filter() -> None:
    record = _record("needs %s and %s", "one")
    assert SecretRedactingFilter().filter(record) is True


def test_register_settings_secrets_covers_all_three() -> None:
    settings = Settings(
        api_key=SecretStr("api-key-value"),
        smtp_password=SecretStr("smtp-pass-value"),
        telegram_bot_token=SecretStr("bot-token-value"),
    )
    register_settings_secrets(settings)
    assert redact("api-key-value smtp-pass-value bot-token-value") == "*** *** ***"


def test_default_is_quiet_and_verbose_enables_debug(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging(verbose=False)
    log = logging.getLogger("job_scout.sample")
    log.info("hidden")
    log.warning("shown")
    assert "hidden" not in capsys.readouterr().err
    setup_logging(verbose=True)
    log.debug("now visible")
    assert "now visible" in capsys.readouterr().err


def test_setup_is_idempotent_and_redacts_on_output(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging()
    setup_logging()
    handlers = logging.getLogger().handlers
    assert len([h for h in handlers if isinstance(h, logging_setup._StderrHandler)]) == 1
    register_secret("topsecretvalue")
    logging.getLogger("job_scout.sample").warning("leak topsecretvalue")
    err = capsys.readouterr().err
    assert "topsecretvalue" not in err
    assert "WARNING job_scout.sample: leak ***" in err


def test_third_party_loggers_stay_at_warning() -> None:
    setup_logging(verbose=True)
    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("litellm").level == logging.WARNING


def test_handler_follows_the_current_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    setup_logging()
    buffer = io.StringIO()
    monkeypatch.setattr(sys, "stderr", buffer)
    logging.getLogger("job_scout.sample").warning("to buffer")
    assert "to buffer" in buffer.getvalue()


def test_suppress_litellm_noise_sets_flag_when_imported(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = types.ModuleType("litellm")
    monkeypatch.setitem(sys.modules, "litellm", fake)
    logging_setup.suppress_litellm_noise()
    assert vars(fake)["suppress_debug_info"] is True
