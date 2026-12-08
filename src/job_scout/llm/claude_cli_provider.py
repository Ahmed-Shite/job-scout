"""AI provider that calls the local Claude Code CLI in headless mode.

Uses the user's own Claude subscription (``claude`` already logged in), so no API key is
needed. Job ads are untrusted text, so every call runs with all tools off, no project
settings, no MCP servers and an empty temporary working directory.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from typing import Any

from job_scout.interfaces import LLMError, LLMResponse, Settings, TokenUsage

logger = logging.getLogger(__name__)

PROVIDER_NAME = "claude-cli"
MODEL_PREFIX = "claude-cli/"
DEFAULT_TIMEOUT_S = 180.0
VERSION_TIMEOUT_S = 15.0

_JSON_ONLY = "\n\nReply with one JSON object only. No markdown fences, no text around it."
_INSTALL_HINT = (
    "Install Claude Code (https://claude.com/claude-code) and run `claude` once to log in. "
    "Or set CLAUDE_CLI_PATH to its location."
)
_LOGIN_HINT = "Run `claude` once in a terminal and log in (use /login), then try again."
_TEST_HINT = "Run `claude -p hi` in a terminal to see the error."

#: Environment variables passed to the CLI. API keys are deliberately not on this list.
_ENV_NAMES = frozenset(
    {
        "PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "TMP", "TEMP", "LANG", "TERM",
        "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME",
        "CLAUDE_CONFIG_DIR",
        "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "ALL_PROXY",
        "https_proxy", "http_proxy", "no_proxy", "all_proxy",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
        "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "COMSPEC",
    }
)  # fmt: skip
_AUTH_MARKERS = (
    "not logged in",
    "/login",
    "failed to authenticate",
    "oauth",
    "invalid api key",
    "authentication",
    "unauthorized",
)


def model_alias(model: str) -> str:
    """The name the CLI's ``--model`` flag expects (the ``claude-cli/`` prefix removed)."""
    return model.removeprefix(MODEL_PREFIX)


def find_claude_binary(configured: str | None = None) -> str | None:
    """Path of the ``claude`` executable (``CLAUDE_CLI_PATH`` first, then ``PATH``), or None."""
    return shutil.which(configured or "claude")


def build_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """A minimal environment for the CLI: enough to find its login, nothing else."""
    source = os.environ if environ is None else environ
    return {k: v for k, v in source.items() if k in _ENV_NAMES or k.startswith("LC_")}


def claude_cli_version(binary: str) -> str | None:
    """Output of ``claude --version``, or None when it cannot be run."""
    try:
        done = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=VERSION_TIMEOUT_S,
            env=build_env(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = " ".join(done.stdout.split())
    return out if done.returncode == 0 and out else None


class ClaudeCliProvider:
    """``LLMProvider`` that shells out to ``claude -p`` (Claude Code, headless)."""

    def __init__(self, settings: Settings, *, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        """Remember settings; nothing is run until ``complete``."""
        self._settings = settings
        self._timeout_s = timeout_s

    @property
    def name(self) -> str:
        """Always ``"claude-cli"``."""
        return PROVIDER_NAME

    @property
    def model(self) -> str:
        """Model string, e.g. ``claude-cli/haiku``."""
        model = self._settings.model
        return model if model.startswith(MODEL_PREFIX) else MODEL_PREFIX + model

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        """Run one headless CLI call; raises ``LLMError`` on any failure."""
        binary = find_claude_binary(self._settings.claude_cli_path)
        if binary is None:
            raise _not_installed()
        args = self._args(binary, system + _JSON_ONLY if json_mode else system)
        logger.debug(
            "llm call model=%s system_chars=%d user_chars=%d json=%s",
            self.model,
            len(system),
            len(user),
            json_mode,
        )
        with tempfile.TemporaryDirectory(prefix="job-scout-claude-") as workdir:
            done = self._run(args, user, workdir)
        return self._parse(done)

    def _args(self, binary: str, system: str) -> list[str]:
        return [
            binary,
            "-p",  # print (headless) mode: reads the prompt from stdin, prints, exits
            "--output-format", "json",  # one JSON object: result text, usage, cost
            "--model", model_alias(self.model),
            "--system-prompt", system,  # replaces Claude Code's default agent prompt
            "--tools", "",  # no built-in tools: no files, shell or web
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',  # no MCP servers
            "--setting-sources", "",  # no user/project/local settings, hooks or CLAUDE.md
            "--disable-slash-commands",  # no skills
            "--no-session-persistence",  # nothing saved to disk
            "--no-chrome",
        ]  # fmt: skip

    def _run(self, args: list[str], user: str, workdir: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                args,
                input=user,  # prompt goes through stdin, never argv
                capture_output=True,
                text=True,
                timeout=self._timeout_s,
                cwd=workdir,
                env=build_env(),
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise LLMError(
                f"The Claude CLI did not answer within {self._timeout_s:g}s.",
                hint="Retry. If it keeps happening, run `claude -p hi` to check the CLI works.",
            ) from None
        except FileNotFoundError:
            raise _not_installed() from None
        except OSError as exc:
            raise LLMError(
                f"The Claude CLI could not be started ({type(exc).__name__}).",
                hint="Check CLAUDE_CLI_PATH and that the file is executable.",
                fatal=True,
            ) from None

    def _parse(self, done: subprocess.CompletedProcess[str]) -> LLMResponse:
        payload = _load_json(done.stdout)
        if payload is None:
            if done.returncode != 0:
                raise LLMError(
                    f"The Claude CLI failed (exit code {done.returncode}).", hint=_TEST_HINT
                )
            raise LLMError(
                "The Claude CLI returned output that is not valid JSON.",
                hint="Update Claude Code (`claude update`) and try again.",
            )
        if payload.get("is_error") or done.returncode != 0:
            raise _error_from(payload, done.returncode)
        text = payload.get("result")
        if not isinstance(text, str) or not text.strip():
            raise LLMError(
                "The Claude CLI returned an empty answer.",
                hint="Try again, or pick another model with JOB_SCOUT_MODEL.",
            )
        return LLMResponse(
            text=text,
            model=self.model,
            usage=_usage_from(payload.get("usage")),
            cost_usd=0.0,  # plan usage, not API billing
        )


def _not_installed() -> LLMError:
    return LLMError("The Claude CLI (`claude`) was not found.", hint=_INSTALL_HINT, fatal=True)


def _load_json(stdout: str) -> dict[str, Any] | None:
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(data, list):  # some versions print an event list; the last result wins
        data = next((e for e in reversed(data) if isinstance(e, dict) and "result" in e), None)
    return data if isinstance(data, dict) else None


def _error_from(payload: dict[str, Any], returncode: int) -> LLMError:
    """Map a CLI error result to an ``LLMError`` using fixed texts only (nothing is echoed)."""
    status = payload.get("api_error_status")
    detail = payload.get("result")
    lowered = detail.lower() if isinstance(detail, str) else ""
    if status in (401, 403) or any(marker in lowered for marker in _AUTH_MARKERS):
        return LLMError(
            "The Claude CLI is not logged in (or its login expired).",
            hint=_LOGIN_HINT,
            fatal=True,
        )
    if status == 429 or "limit" in lowered:
        return LLMError(
            "Your Claude plan limit was reached, or the service is rate limiting.",
            hint="Wait for the limit to reset, or lower the number of jobs scored per run.",
        )
    return LLMError(f"The Claude CLI reported an error (exit code {returncode}).", hint=_TEST_HINT)


def _usage_from(raw: Any) -> TokenUsage:
    if not isinstance(raw, dict):
        return TokenUsage()

    def count(key: str) -> int:
        value = raw.get(key, 0)
        return value if isinstance(value, int) and value > 0 else 0

    prompt = (
        count("input_tokens")
        + count("cache_creation_input_tokens")
        + count("cache_read_input_tokens")
    )
    return TokenUsage(prompt_tokens=prompt, completion_tokens=count("output_tokens"))
