"""Tests for ``job_scout.config.load_settings``."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from job_scout.config import load_settings
from job_scout.interfaces import DEFAULT_MODELS, ConfigError, ProviderName


def _write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_unset_provider_defaults_to_mock() -> None:
    settings = load_settings(None, {})
    assert settings.provider is ProviderName.MOCK
    assert settings.model == DEFAULT_MODELS[ProviderName.MOCK]
    assert settings.api_key is None


def test_reads_env_file_without_touching_os_environ(tmp_path: Path) -> None:
    env = _write_env(tmp_path, "JOB_SCOUT_PROVIDER=openai\nOPENAI_API_KEY=sk-file-secret-123\n")
    before = dict(os.environ)
    settings = load_settings(env, {})
    assert settings.provider is ProviderName.OPENAI
    assert settings.model == DEFAULT_MODELS[ProviderName.OPENAI]
    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "sk-file-secret-123"
    assert dict(os.environ) == before
    assert "sk-file-secret-123" not in repr(settings)


def test_process_environment_wins_over_file(tmp_path: Path) -> None:
    env = _write_env(tmp_path, "JOB_SCOUT_PROVIDER=openai\nOPENAI_API_KEY=from-file\n")
    settings = load_settings(env, {"OPENAI_API_KEY": "from-process", "JOB_SCOUT_MODEL": "m"})
    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "from-process"
    assert settings.model == "m"


def test_missing_file_is_ignored(tmp_path: Path) -> None:
    assert load_settings(tmp_path / "nope.env", {}).provider is ProviderName.MOCK


def test_uses_os_environ_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOB_SCOUT_PROVIDER", "ollama")
    assert load_settings().provider is ProviderName.OLLAMA


def test_missing_key_raises_config_error_with_hint(tmp_path: Path) -> None:
    env = _write_env(tmp_path, "JOB_SCOUT_PROVIDER=anthropic\n")
    with pytest.raises(ConfigError) as info:
        load_settings(env, {})
    assert "ANTHROPIC_API_KEY" in str(info.value)
    assert info.value.hint is not None
    assert str(env) in info.value.hint


def test_missing_key_hint_without_file() -> None:
    with pytest.raises(ConfigError) as info:
        load_settings(None, {"JOB_SCOUT_PROVIDER": "gemini"})
    assert "GEMINI_API_KEY" in str(info.value)


def test_blank_key_counts_as_missing() -> None:
    with pytest.raises(ConfigError):
        load_settings(None, {"JOB_SCOUT_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "  "})


def test_ollama_needs_no_key_and_has_default_base() -> None:
    settings = load_settings(None, {"JOB_SCOUT_PROVIDER": "ollama"})
    assert settings.api_key is None
    assert settings.api_base == "http://localhost:11434"
    custom = load_settings(
        None, {"JOB_SCOUT_PROVIDER": "ollama", "OLLAMA_API_BASE": "http://box:1234"}
    )
    assert custom.api_base == "http://box:1234"


def test_unknown_provider_lists_valid_names() -> None:
    with pytest.raises(ConfigError) as info:
        load_settings(None, {"JOB_SCOUT_PROVIDER": "skynet"})
    assert "anthropic" in str(info.value)


def test_provider_name_is_case_insensitive() -> None:
    assert load_settings(None, {"JOB_SCOUT_PROVIDER": "MOCK"}).provider is ProviderName.MOCK


def test_max_cost_parsing() -> None:
    assert load_settings(None, {"JOB_SCOUT_MAX_COST_USD": "1.5"}).max_cost_usd_per_run == 1.5
    for bad in ("abc", "-1"):
        with pytest.raises(ConfigError):
            load_settings(None, {"JOB_SCOUT_MAX_COST_USD": bad})


def test_smtp_and_telegram_settings() -> None:
    settings = load_settings(
        None,
        {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "465",
            "SMTP_FROM": "a@example.com",
            "SMTP_TO": "b@example.com, c@example.com",
            "SMTP_PASSWORD": "pw",
            "SMTP_STARTTLS": "no",
            "TELEGRAM_BOT_TOKEN": "tok",
            "TELEGRAM_CHAT_ID": "42",
        },
    )
    assert settings.smtp_port == 465
    assert settings.smtp_starttls is False
    assert settings.email_configured
    assert settings.telegram_configured
    assert settings.smtp_password is not None
    assert "pw" not in repr(settings)


def test_bad_port_and_bool_raise() -> None:
    with pytest.raises(ConfigError):
        load_settings(None, {"SMTP_PORT": "x"})
    with pytest.raises(ConfigError):
        load_settings(None, {"SMTP_STARTTLS": "maybe"})
    assert load_settings(None, {"SMTP_STARTTLS": "TRUE"}).smtp_starttls is True
