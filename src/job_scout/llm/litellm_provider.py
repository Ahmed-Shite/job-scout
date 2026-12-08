"""Real AI providers through LiteLLM (WP2)."""

from __future__ import annotations

import logging
import os
from typing import Any

from job_scout.interfaces import (
    API_KEY_ENV_VARS,
    LLMError,
    LLMResponse,
    ProviderName,
    Settings,
    TokenUsage,
)
from job_scout.llm.cost import LITELLM_OFFLINE_ENV, estimate_cost_usd

logger = logging.getLogger(__name__)

_MAX_DETAIL_CHARS = 200


class LiteLLMProvider:
    """``LLMProvider`` backed by ``litellm.completion``."""

    def __init__(
        self, settings: Settings, *, timeout_s: float = 60.0, num_retries: int = 2
    ) -> None:
        """Remember settings; no network access."""
        self._settings = settings
        self._timeout_s = timeout_s
        self._num_retries = num_retries

    @property
    def name(self) -> str:
        """Provider name, e.g. ``"openai"``."""
        return self._settings.provider.value

    @property
    def model(self) -> str:
        """LiteLLM model string."""
        return self._settings.model

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        """Complete a prompt; raises ``LLMError`` on failure."""
        os.environ.setdefault(LITELLM_OFFLINE_ENV, "True")  # no cost-map download at import
        import litellm

        _quiet_litellm(litellm)
        kwargs = self._request_kwargs(system, user, json_mode)
        logger.debug(
            "llm call model=%s system_chars=%d user_chars=%d json=%s",
            self.model,
            len(system),
            len(user),
            json_mode,
        )
        try:
            raw = litellm.completion(**kwargs)
        except Exception as exc:  # third-party boundary: always re-raised as LLMError
            raise self._map_error(exc) from None
        return self._to_response(raw)

    def _request_kwargs(self, system: str, user: str, json_mode: bool) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "timeout": self._timeout_s,
            "num_retries": self._num_retries,
            "drop_params": True,  # skip options a given model does not support
        }
        if self._settings.api_key is not None:
            kwargs["api_key"] = self._settings.api_key.get_secret_value()
        if self._settings.api_base:
            kwargs["api_base"] = self._settings.api_base
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        return kwargs

    def _to_response(self, raw: Any) -> LLMResponse:
        try:
            text = raw.choices[0].message.content
        except (AttributeError, IndexError, TypeError):
            text = None
        if not isinstance(text, str) or not text.strip():
            raise LLMError(
                f"The AI model {self.model} returned an empty answer.",
                hint="Try again, or pick another model with JOB_SCOUT_MODEL.",
            )
        usage = _usage_from(getattr(raw, "usage", None))
        return LLMResponse(
            text=text,
            model=self.model,
            usage=usage,
            cost_usd=estimate_cost_usd(self.model, usage),
        )

    def _map_error(self, exc: Exception) -> LLMError:
        """Turn a LiteLLM/network exception into an ``LLMError`` without leaking the key."""
        from litellm import exceptions

        label = type(exc).__name__
        if isinstance(exc, exceptions.AuthenticationError | exceptions.PermissionDeniedError):
            return LLMError(
                f"The AI provider {self.name!r} rejected the API key.",
                hint=self._key_hint(),
                fatal=True,
            )
        if isinstance(exc, exceptions.RateLimitError):
            return LLMError(
                f"The AI provider {self.name!r} is rate limiting requests (after retries).",
                hint="Wait a minute and retry, or lower the number of jobs scored per run.",
            )
        if isinstance(exc, exceptions.Timeout):
            return LLMError(
                f"The AI provider {self.name!r} did not answer within {self._timeout_s:g}s.",
                hint="Retry, or check your network connection.",
            )
        if isinstance(exc, exceptions.NotFoundError):
            return LLMError(
                f"The AI model {self.model!r} was not found at provider {self.name!r}.",
                hint="Check JOB_SCOUT_MODEL (for Ollama, run `ollama pull <model>`).",
                fatal=True,
            )
        if isinstance(exc, exceptions.APIConnectionError | exceptions.ServiceUnavailableError):
            return LLMError(
                f"Could not reach the AI provider {self.name!r}.",
                hint=self._connection_hint(),
            )
        return LLMError(f"The AI call failed ({label}): {self._clean(exc)}")

    def _key_hint(self) -> str:
        var = API_KEY_ENV_VARS.get(self._settings.provider)
        if var is None:
            return "Check the provider settings in your profile's .env file."
        return f"Check {var} in profiles/<name>/.env."

    def _connection_hint(self) -> str:
        if self._settings.provider is ProviderName.OLLAMA:
            return "Is Ollama running? Start it with `ollama serve`, or check OLLAMA_API_BASE."
        return "Check your network connection and try again."

    def _clean(self, exc: Exception) -> str:
        """Short single-line error text with the API key removed."""
        text = " ".join(str(exc).split())
        key = self._settings.api_key
        if key is not None:
            secret = key.get_secret_value()
            if secret:
                text = text.replace(secret, "***")
        return text[:_MAX_DETAIL_CHARS]


def _quiet_litellm(litellm: Any) -> None:
    """Hide LiteLLM's own banner lines and keep its loggers at WARNING unless ``-v``."""
    litellm.suppress_debug_info = True
    if not logging.getLogger("job_scout").isEnabledFor(logging.DEBUG):
        for name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy", "litellm"):
            logging.getLogger(name).setLevel(logging.WARNING)


def _usage_from(raw_usage: Any) -> TokenUsage:
    prompt = getattr(raw_usage, "prompt_tokens", 0)
    completion = getattr(raw_usage, "completion_tokens", 0)
    return TokenUsage(
        prompt_tokens=prompt if isinstance(prompt, int) else 0,
        completion_tokens=completion if isinstance(completion, int) else 0,
    )
