"""Tests for email and Telegram delivery (WP9b). No network access."""

from __future__ import annotations

import json
import logging
import smtplib
from collections.abc import Callable
from email.message import EmailMessage
from typing import Any, ClassVar

import httpx
import pytest
from pydantic import SecretStr

from job_scout.interfaces import (
    Job,
    NotifyConfig,
    NotifyError,
    Profile,
    ScoredJob,
    ScoreResult,
    Settings,
)
from job_scout.notify import send_notifications
from job_scout.notify import telegram as telegram_mod
from job_scout.notify.email_smtp import send_email
from job_scout.notify.telegram import format_telegram_messages, send_telegram

TOKEN = "123456:SECRET-TOKEN"


@pytest.fixture
def scored(make_job: Callable[..., Job]) -> Callable[..., ScoredJob]:
    def _scored(score: int, **overrides: Any) -> ScoredJob:
        return ScoredJob(
            job=make_job(**overrides),
            result=ScoreResult(score=score, fit_summary="Fits well. Mind the level."),
            model="m",
            profile_hash="h",
            prompt_version="v1",
        )

    return _scored


def _settings(**kw: Any) -> Settings:
    base: dict[str, Any] = {
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "smtp_user": "user",
        "smtp_password": SecretStr("pw-secret"),
        "smtp_from": "scout@example.com",
        "smtp_to": "a@example.com, b@example.com",
        "telegram_bot_token": SecretStr(TOKEN),
        "telegram_chat_id": "42",
    }
    base.update(kw)
    return Settings(**base)


class FakeSMTP:
    """Records what the code does with ``smtplib``."""

    instances: ClassVar[list[FakeSMTP]] = []
    fail_on: str | None = None

    def __init__(self, host: str, port: int, timeout: float = 0, **kw: Any) -> None:
        self.host, self.port, self.timeout, self.kw = host, port, timeout, kw
        self.calls: list[str] = []
        self.message: EmailMessage | None = None
        FakeSMTP.instances.append(self)

    def __enter__(self) -> FakeSMTP:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def starttls(self, **kw: Any) -> None:
        self.calls.append("starttls")
        if FakeSMTP.fail_on == "starttls":
            raise smtplib.SMTPException("tls boom")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login:{user}:{password}")

    def send_message(self, message: EmailMessage) -> None:
        self.calls.append("send")
        self.message = message


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSMTP]:
    FakeSMTP.instances = []
    FakeSMTP.fail_on = None

    class FakeSSL(FakeSMTP):
        pass

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSSL)
    return FakeSMTP


def test_send_email_starttls(fake_smtp: type[FakeSMTP]) -> None:
    send_email(_settings(), "Subject  here", "<p>hi</p>", "hi")
    (client,) = fake_smtp.instances
    assert type(client) is FakeSMTP and client.port == 587 and client.timeout == 30
    assert client.calls == ["starttls", "login:user:pw-secret", "send"]
    msg = client.message
    assert msg is not None
    assert msg["Subject"] == "Subject here"
    assert msg["To"] == "a@example.com, b@example.com"
    assert msg.is_multipart()
    assert msg.get_body(("plain",)).get_content().strip() == "hi"  # type: ignore[union-attr]
    assert "<p>hi</p>" in msg.get_body(("html",)).get_content()  # type: ignore[union-attr]


def test_send_email_ssl_on_465(fake_smtp: type[FakeSMTP]) -> None:
    send_email(_settings(smtp_port=465), "s", "<p>x</p>", "x")
    (client,) = fake_smtp.instances
    assert type(client).__name__ == "FakeSSL"
    assert "starttls" not in client.calls


def test_send_email_no_starttls_no_login(fake_smtp: type[FakeSMTP]) -> None:
    send_email(_settings(smtp_starttls=False, smtp_user=None), "s", "h", "t")
    assert fake_smtp.instances[0].calls == ["send"]


def test_send_email_failure_hides_secrets(fake_smtp: type[FakeSMTP]) -> None:
    fake_smtp.fail_on = "starttls"
    with pytest.raises(NotifyError) as info:
        send_email(_settings(), "s", "h", "t")
    assert "pw-secret" not in str(info.value)
    assert "SMTPException" in str(info.value)


def test_send_email_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: Any, **k: Any) -> None:
        raise ConnectionRefusedError("nope")

    monkeypatch.setattr(smtplib, "SMTP", boom)
    with pytest.raises(NotifyError, match="ConnectionRefusedError"):
        send_email(_settings(), "s", "h", "t")


def test_send_email_not_configured() -> None:
    with pytest.raises(NotifyError):
        send_email(Settings(), "s", "h", "t")
    with pytest.raises(NotifyError):
        send_email(_settings(smtp_to=" , "), "s", "h", "t")


# --- Telegram ---------------------------------------------------------------


def test_format_orders_limits_and_escapes(scored: Callable[..., ScoredJob]) -> None:
    entries = [
        scored(55, title="Low <b>"),
        scored(90, title="Best & <i>one</i>", company="A&B"),
        scored(70, title="Mid"),
        scored(10, title="Hidden"),
    ]
    (text,) = format_telegram_messages(entries, top_n=2)
    assert text.index("Best &amp; &lt;i&gt;one&lt;/i&gt;") < text.index("Mid")
    assert "Low" not in text and "Hidden" not in text
    assert "A&amp;B" in text
    assert "<i>one</i>" not in text


def test_format_empty() -> None:
    (text,) = format_telegram_messages([], top_n=5)
    assert "no new matching jobs" in text


def test_format_unsafe_url_not_linked(scored: Callable[..., ScoredJob]) -> None:
    entry = scored(80, title="X")
    entry = entry.model_copy(update={"job": entry.job.model_copy(update={"url": "javascript:1"})})
    (text,) = format_telegram_messages([entry], top_n=5)
    assert "<a href" not in text


def test_format_chunks_under_limit(scored: Callable[..., ScoredJob]) -> None:
    entries = [scored(80, title="T" * 190, company="C" * 150) for _ in range(40)]
    messages = format_telegram_messages(entries, top_n=40)
    assert len(messages) > 1
    assert all(len(m) <= 4000 for m in messages)
    assert sum(m.count("<b>") for m in messages) == 41  # header + 40 scores


def test_format_clips_huge_title_and_url(scored: Callable[..., ScoredJob]) -> None:
    long_url = "https://example.com/" + "a" * 2000
    entry = scored(80, title="T" * 5000, url=long_url)
    messages = format_telegram_messages([entry], top_n=1)
    assert all(len(m) <= 4000 for m in messages)
    assert "<a href" not in messages[0]


def test_send_telegram_posts_each_chunk(scored: Callable[..., ScoredJob]) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    entries = [scored(80, title="T" * 190, company="C" * 150) for _ in range(40)]
    send_telegram(_settings(), entries, 40, transport=httpx.MockTransport(handler))
    assert len(seen) > 1
    assert seen[0].url.path == f"/bot{TOKEN}/sendMessage"
    body = json.loads(seen[0].content)
    assert body["chat_id"] == "42" and body["parse_mode"] == "HTML"


def test_send_telegram_api_error(scored: Callable[..., ScoredJob]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(NotifyError, match=r"HTTP 401.*Unauthorized") as info:
        send_telegram(_settings(), [scored(80)], 5, transport=httpx.MockTransport(handler))
    assert TOKEN not in str(info.value)


def test_send_telegram_non_json_error(scored: Callable[..., ScoredJob]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="bad gateway")

    with pytest.raises(NotifyError, match="no details"):
        send_telegram(_settings(), [scored(80)], 5, transport=httpx.MockTransport(handler))


def test_send_telegram_transport_error_hides_token(scored: Callable[..., ScoredJob]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    with pytest.raises(NotifyError) as info:
        send_telegram(_settings(), [scored(80)], 5, transport=httpx.MockTransport(handler))
    assert TOKEN not in str(info.value) and "ConnectError" in str(info.value)


def test_send_telegram_not_configured() -> None:
    with pytest.raises(NotifyError):
        send_telegram(Settings(), [], 5)


# --- Fan-out ----------------------------------------------------------------


def _profile(sample_profile: Profile, **notify: Any) -> Profile:
    return sample_profile.model_copy(update={"notify": NotifyConfig(**notify)})


def test_nothing_enabled_sends_nothing(
    sample_profile: Profile, fake_smtp: type[FakeSMTP], scored: Callable[..., ScoredJob]
) -> None:
    assert send_notifications(sample_profile, _settings(), [scored(80)], "h", "m") == []
    assert fake_smtp.instances == []


def test_enabled_but_unconfigured_is_skipped(
    sample_profile: Profile, caplog: pytest.LogCaptureFixture
) -> None:
    profile = _profile(sample_profile, email=True, telegram=True)
    with caplog.at_level(logging.WARNING, logger="job_scout.notify"):
        assert send_notifications(profile, Settings(), [], "h", "m") == []
    assert "channel=email" in caplog.text and "channel=telegram" in caplog.text


def test_email_delivered_with_subject(
    sample_profile: Profile, fake_smtp: type[FakeSMTP], scored: Callable[..., ScoredJob]
) -> None:
    profile = _profile(sample_profile, email=True)
    entries = [scored(80), scored(60), scored(5)]
    assert send_notifications(profile, _settings(), entries, "<p>h</p>", "m") == ["email"]
    message = fake_smtp.instances[0].message
    assert message is not None
    assert message["Subject"] == "job-scout: 2 new matches for sample"


def test_email_sends_the_email_variant_when_given(
    sample_profile: Profile, fake_smtp: type[FakeSMTP], scored: Callable[..., ScoredJob]
) -> None:
    profile = _profile(sample_profile, email=True)
    delivered = send_notifications(
        profile, _settings(), [scored(80)], "<p>browser</p>", "m", email_html="<p>inline</p>"
    )
    assert delivered == ["email"]
    message = fake_smtp.instances[0].message
    assert message is not None
    html_part = message.get_body(preferencelist=("html",))
    assert html_part is not None
    body = html_part.get_content()
    assert "inline" in body and "browser" not in body


def test_errors_are_swallowed(
    sample_profile: Profile,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    scored: Callable[..., ScoredJob],
) -> None:
    def explode(*a: Any, **k: Any) -> None:
        raise NotifyError("down")

    monkeypatch.setattr("job_scout.notify.send_email", explode)
    monkeypatch.setattr("job_scout.notify.send_telegram", lambda *a, **k: None)
    profile = _profile(sample_profile, email=True, telegram=True)
    with caplog.at_level(logging.WARNING, logger="job_scout.notify"):
        result = send_notifications(profile, _settings(), [scored(80)], "h", "m")
    assert result == ["telegram"]
    assert "channel=email" in caplog.text
    assert "pw-secret" not in caplog.text


def test_unexpected_exception_also_swallowed(
    sample_profile: Profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*a: Any, **k: Any) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr("job_scout.notify.send_telegram", explode)
    profile = _profile(sample_profile, telegram=True)
    assert send_notifications(profile, _settings(), [], "h", "m") == []


def test_module_constants() -> None:
    assert telegram_mod.MAX_MESSAGE_CHARS < 4096
