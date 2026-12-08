"""Load ``.env`` plus the process environment into ``Settings`` (WP2)."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values
from pydantic import SecretStr

from job_scout.interfaces import (
    API_KEY_ENV_VARS,
    DEFAULT_MODELS,
    ConfigError,
    ProviderName,
    Settings,
)

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_BASE = "http://localhost:11434"
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def load_settings(
    env_file: Path | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    """Build ``Settings`` from an optional ``.env`` file; the process environment wins."""
    values = _merge_sources(env_file, environ)
    provider = _parse_provider(values.get("JOB_SCOUT_PROVIDER"))
    model = values.get("JOB_SCOUT_MODEL") or DEFAULT_MODELS[provider]
    return Settings(
        provider=provider,
        model=model,
        api_key=_api_key_for(provider, values, env_file),
        api_base=_api_base_for(provider, values),
        claude_cli_path=values.get("CLAUDE_CLI_PATH"),
        max_cost_usd_per_run=_parse_float(values, "JOB_SCOUT_MAX_COST_USD"),
        smtp_host=values.get("SMTP_HOST"),
        smtp_port=_parse_int(values, "SMTP_PORT", 587),
        smtp_user=values.get("SMTP_USER"),
        smtp_password=_secret(values.get("SMTP_PASSWORD")),
        smtp_from=values.get("SMTP_FROM"),
        smtp_to=values.get("SMTP_TO"),
        smtp_starttls=_parse_bool(values, "SMTP_STARTTLS", True),
        telegram_bot_token=_secret(values.get("TELEGRAM_BOT_TOKEN")),
        telegram_chat_id=values.get("TELEGRAM_CHAT_ID"),
    )


def _merge_sources(env_file: Path | None, environ: Mapping[str, str] | None) -> dict[str, str]:
    """File values overlaid with the process environment; blank values count as unset."""
    merged: dict[str, str] = {}
    if env_file is not None and env_file.is_file():
        for key, value in dotenv_values(env_file).items():
            if value is not None:
                merged[key] = value
    for key, value in (os.environ if environ is None else environ).items():
        merged[key] = value
    return {k: v.strip() for k, v in merged.items() if v.strip()}


def _parse_provider(raw: str | None) -> ProviderName:
    if raw is None:
        logger.info("provider not set, using mock event=provider_default")
        return ProviderName.MOCK
    try:
        return ProviderName(raw.lower())
    except ValueError:
        valid = ", ".join(p.value for p in ProviderName)
        raise ConfigError(
            f"Unknown JOB_SCOUT_PROVIDER {raw!r}.", hint=f"Use one of: {valid}."
        ) from None


def _api_key_for(
    provider: ProviderName, values: Mapping[str, str], env_file: Path | None
) -> SecretStr | None:
    var = API_KEY_ENV_VARS[provider]
    if var is None:
        return None
    key = values.get(var)
    if key is None:
        where = str(env_file) if env_file is not None else "your profile's .env file"
        raise ConfigError(
            f"Provider {provider.value!r} needs an API key but {var} is not set.",
            hint=f"Add {var}=... to {where} (or export it), or set JOB_SCOUT_PROVIDER=mock.",
        )
    return SecretStr(key)


def _api_base_for(provider: ProviderName, values: Mapping[str, str]) -> str | None:
    if provider is ProviderName.OLLAMA:
        return values.get("OLLAMA_API_BASE", DEFAULT_OLLAMA_BASE)
    return None


def _secret(value: str | None) -> SecretStr | None:
    return SecretStr(value) if value else None


def _parse_float(values: Mapping[str, str], name: str) -> float | None:
    raw = values.get(name)
    if raw is None:
        return None
    try:
        number = float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}.") from None
    if number < 0:
        raise ConfigError(f"{name} must not be negative, got {raw!r}.")
    return number


def _parse_int(values: Mapping[str, str], name: str, default: int) -> int:
    raw = values.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}.") from None


def _parse_bool(values: Mapping[str, str], name: str, default: bool) -> bool:
    raw = values.get(name)
    if raw is None:
        return default
    lowered = raw.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}.")
