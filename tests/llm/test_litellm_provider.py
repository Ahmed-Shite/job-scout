"""Tests for ``LiteLLMProvider`` with ``litellm.completion`` monkeypatched."""

from __future__ import annotations

import logging
import os
from types import SimpleNamespace
from typing import Any

import litellm
import pytest

from job_scout.interfaces import LLMError, ProviderName, SecretStr, Settings
from job_scout.llm.litellm_provider import LiteLLMProvider

SECRET = "sk-test-super-secret-key-12345"


def _settings(
    provider: ProviderName = ProviderName.OPENAI, model: str = "openai/gpt-4o-mini"
) -> Settings:
    key = None if provider is ProviderName.OLLAMA else SecretStr(SECRET)
    base = "http://localhost:11434" if provider is ProviderName.OLLAMA else None
    return Settings(provider=provider, model=model, api_key=key, api_base=base)


def test_litellm_banner_and_loggers_are_silenced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(litellm, "suppress_debug_info", False)
    logging.getLogger("LiteLLM").setLevel(logging.DEBUG)
    _patch(monkeypatch, litellm.AuthenticationError("nope", llm_provider="openai", model="x"))
    with pytest.raises(LLMError):
        LiteLLMProvider(_settings()).complete("s", "u")
    assert litellm.suppress_debug_info is True
    assert logging.getLogger("LiteLLM").level == logging.WARNING


def _fake_response(
    content: str | None = '{"ok": true}', prompt: int = 12, completion: int = 5
) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion),
    )


def _patch(monkeypatch: pytest.MonkeyPatch, result: Any) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(litellm, "completion", fake)
    return calls


def test_success_returns_text_usage_and_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch(monkeypatch, _fake_response())
    provider = LiteLLMProvider(_settings(), timeout_s=7, num_retries=1)
    resp = provider.complete("be brief", "hello")
    assert provider.name == "openai"
    assert resp.text == '{"ok": true}'
    assert resp.model == "openai/gpt-4o-mini"
    assert (resp.usage.prompt_tokens, resp.usage.completion_tokens) == (12, 5)
    assert resp.cost_usd is not None
    assert resp.cost_usd > 0
    sent = calls[0]
    assert sent["api_key"] == SECRET
    assert sent["timeout"] == 7
    assert sent["num_retries"] == 1
    assert sent["messages"][0] == {"role": "system", "content": "be brief"}
    assert "response_format" not in sent


def test_json_mode_sets_response_format(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch(monkeypatch, _fake_response())
    LiteLLMProvider(_settings()).complete("s", "u", json_mode=True)
    assert calls[0]["response_format"] == {"type": "json_object"}


def test_ollama_passes_api_base_and_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _patch(monkeypatch, _fake_response())
    provider = LiteLLMProvider(_settings(ProviderName.OLLAMA, "ollama/llama3.1"))
    resp = provider.complete("s", "u")
    assert calls[0]["api_base"] == "http://localhost:11434"
    assert "api_key" not in calls[0]
    assert resp.cost_usd == 0.0


def test_does_not_touch_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    _patch(monkeypatch, _fake_response())
    LiteLLMProvider(_settings()).complete("s", "u")
    assert SECRET not in os.environ.values()


def test_missing_usage_and_unknown_price(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="hi"))])
    _patch(monkeypatch, raw)
    resp = LiteLLMProvider(_settings(model="nobody/unknown-model")).complete("s", "u")
    assert resp.usage.total_tokens == 0
    assert resp.cost_usd is None


@pytest.mark.parametrize("content", [None, "", "   "])
def test_empty_answer_is_an_error(monkeypatch: pytest.MonkeyPatch, content: str | None) -> None:
    _patch(monkeypatch, _fake_response(content))
    with pytest.raises(LLMError, match="empty answer"):
        LiteLLMProvider(_settings()).complete("s", "u")


def test_malformed_response_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, SimpleNamespace(choices=[]))
    with pytest.raises(LLMError):
        LiteLLMProvider(_settings()).complete("s", "u")


def _errors() -> list[tuple[Exception, str]]:
    kw: dict[str, Any] = {"llm_provider": "openai", "model": "gpt-4o-mini"}
    return [
        (litellm.AuthenticationError(f"bad key {SECRET}", **kw), "rejected the API key"),
        (litellm.RateLimitError(f"slow down {SECRET}", **kw), "rate limiting"),
        (litellm.Timeout(f"too slow {SECRET}", **kw), "did not answer"),
        (litellm.NotFoundError(f"no model {SECRET}", **kw), "was not found"),
        (litellm.APIConnectionError(f"down {SECRET}", **kw), "Could not reach"),
        (litellm.BadRequestError(f"weird {SECRET}", **kw), "AI call failed"),
        (RuntimeError(f"boom {SECRET}"), "AI call failed"),
    ]


@pytest.mark.parametrize(("exc", "expected"), _errors())
def test_errors_are_mapped_and_never_leak_the_key(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    exc: Exception,
    expected: str,
) -> None:
    _patch(monkeypatch, exc)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LLMError) as info:
        LiteLLMProvider(_settings()).complete("s", "u")
    text = str(info.value)
    assert expected in text
    assert SECRET not in text
    assert SECRET not in repr(info.value)
    assert SECRET not in caplog.text
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__


def test_auth_error_hint_names_the_key_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    exc = litellm.AuthenticationError("nope", llm_provider="anthropic", model="x")
    _patch(monkeypatch, exc)
    provider = LiteLLMProvider(_settings(ProviderName.ANTHROPIC, "anthropic/claude-haiku-4-5"))
    with pytest.raises(LLMError) as info:
        provider.complete("s", "u")
    assert info.value.hint is not None
    assert "ANTHROPIC_API_KEY" in info.value.hint


def test_ollama_connection_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    exc = litellm.APIConnectionError("refused", llm_provider="ollama", model="llama3.1")
    _patch(monkeypatch, exc)
    provider = LiteLLMProvider(_settings(ProviderName.OLLAMA, "ollama/llama3.1"))
    with pytest.raises(LLMError) as info:
        provider.complete("s", "u")
    assert info.value.hint is not None
    assert "ollama serve" in info.value.hint


def test_auth_hint_for_keyless_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    exc = litellm.AuthenticationError("nope", llm_provider="ollama", model="llama3.1")
    _patch(monkeypatch, exc)
    provider = LiteLLMProvider(_settings(ProviderName.OLLAMA, "ollama/llama3.1"))
    with pytest.raises(LLMError) as info:
        provider.complete("s", "u")
    assert info.value.hint is not None
    assert ".env" in info.value.hint


FATAL_LABELS = {"rejected the API key", "was not found"}


@pytest.mark.parametrize(
    ("exc", "fatal"), [(exc, label in FATAL_LABELS) for exc, label in _errors()]
)
def test_only_auth_and_model_errors_are_fatal(
    monkeypatch: pytest.MonkeyPatch, exc: Exception, fatal: bool
) -> None:
    _patch(monkeypatch, exc)
    with pytest.raises(LLMError) as info:
        LiteLLMProvider(_settings()).complete("s", "u")
    assert info.value.fatal is fatal


def test_litellm_is_told_not_to_download_its_cost_map(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LITELLM_LOCAL_MODEL_COST_MAP", raising=False)
    _patch(monkeypatch, _fake_response())
    LiteLLMProvider(_settings()).complete("s", "u")
    assert os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] == "True"
