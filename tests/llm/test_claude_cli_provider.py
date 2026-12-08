"""Tests for the Claude CLI provider. No real CLI and no network: ``subprocess.run`` is faked."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from job_scout.interfaces import LLMError, ProviderName, Settings
from job_scout.llm import get_provider
from job_scout.llm.claude_cli_provider import ClaudeCliProvider, build_env
from job_scout.llm.cost import UsageTracker

SECRET_USER = "CV: Jane Doe, jane@example.com, secret-project-xyz"
SECRET_SYSTEM = "You are a scorer. Hidden-rubric-token."


class FakeRun:
    """Stand-in for ``subprocess.run`` that records the call."""

    def __init__(self, stdout: str = "", returncode: int = 0, raises: Exception | None = None):
        self.stdout = stdout
        self.returncode = returncode
        self.raises = raises
        self.args: list[str] = []
        self.kwargs: dict[str, Any] = {}
        self.cwd_was_empty_dir = False

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.args = list(args)
        self.kwargs = kwargs
        cwd = Path(kwargs["cwd"])
        self.cwd_was_empty_dir = cwd.is_dir() and not any(cwd.iterdir())
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, "")


def _ok_payload(result: str = '{"ok": true}') -> str:
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": result,
            "total_cost_usd": 0.0123,
            "usage": {
                "input_tokens": 10,
                "cache_creation_input_tokens": 5,
                "cache_read_input_tokens": 100,
                "output_tokens": 7,
            },
        }
    )


def _error_payload(result: str, status: int | None = None) -> str:
    return json.dumps(
        {"type": "result", "is_error": True, "api_error_status": status, "result": result}
    )


@pytest.fixture
def settings() -> Settings:
    return Settings(provider=ProviderName.CLAUDE_CLI, model="claude-cli/haiku")


@pytest.fixture(autouse=True)
def _binary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "job_scout.llm.claude_cli_provider.shutil.which", lambda name: f"/fake/bin/{name}"
    )


def _run(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, fake: FakeRun, json_mode: bool = False
) -> Any:
    monkeypatch.setattr(subprocess, "run", fake)
    return ClaudeCliProvider(settings).complete(SECRET_SYSTEM, SECRET_USER, json_mode=json_mode)


def test_success_is_parsed(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    reply = _run(monkeypatch, settings, FakeRun(_ok_payload()))
    assert reply.text == '{"ok": true}'
    assert reply.model == "claude-cli/haiku"
    assert reply.cost_usd == 0.0
    assert reply.usage.prompt_tokens == 115
    assert reply.usage.completion_tokens == 7


def test_factory_returns_provider(settings: Settings) -> None:
    provider = get_provider(settings)
    assert provider.name == "claude-cli"
    assert provider.model == "claude-cli/haiku"


def test_model_without_prefix_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRun(_ok_payload())
    reply = _run(monkeypatch, Settings(provider=ProviderName.CLAUDE_CLI, model="sonnet"), fake)
    assert reply.model == "claude-cli/sonnet"
    assert fake.args[fake.args.index("--model") + 1] == "sonnet"


def test_json_mode_adds_json_instruction(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    plain, json_run = FakeRun(_ok_payload()), FakeRun(_ok_payload())
    _run(monkeypatch, settings, plain)
    _run(monkeypatch, settings, json_run, json_mode=True)
    plain_system = plain.args[plain.args.index("--system-prompt") + 1]
    json_system = json_run.args[json_run.args.index("--system-prompt") + 1]
    assert plain_system == SECRET_SYSTEM
    assert json_system.startswith(SECRET_SYSTEM)
    assert "JSON" in json_system


def test_prompt_goes_through_stdin_not_argv(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    fake = FakeRun(_ok_payload())
    _run(monkeypatch, settings, fake)
    assert fake.kwargs["input"] == SECRET_USER
    assert not any(SECRET_USER in arg or "Jane Doe" in arg for arg in fake.args)
    assert fake.args[fake.args.index("--system-prompt") + 1] == SECRET_SYSTEM
    assert fake.kwargs.get("shell") is not True


def test_tools_and_context_are_disabled(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    fake = FakeRun(_ok_payload())
    _run(monkeypatch, settings, fake)
    args = fake.args
    assert args[0] == "/fake/bin/claude"
    assert "-p" in args
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in args
    assert json.loads(args[args.index("--mcp-config") + 1]) == {"mcpServers": {}}
    assert args[args.index("--setting-sources") + 1] == ""
    assert "--disable-slash-commands" in args
    assert "--no-session-persistence" in args
    assert not any("skip-permissions" in a or "bypass" in a.lower() for a in args)


def test_runs_in_empty_temp_dir_that_is_cleaned_up(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    fake = FakeRun(_ok_payload())
    _run(monkeypatch, settings, fake)
    cwd = Path(fake.kwargs["cwd"])
    assert fake.cwd_was_empty_dir
    assert cwd != Path.cwd()
    assert not cwd.exists()
    assert fake.kwargs["timeout"] == 180.0


def test_environment_is_minimal(monkeypatch: pytest.MonkeyPatch) -> None:
    env = build_env(
        {
            "PATH": "/bin",
            "HOME": "/home/x",
            "LC_ALL": "C",
            "ANTHROPIC_API_KEY": "sk-secret",
            "OPENAI_API_KEY": "sk-other",
            "SMTP_PASSWORD": "pw",
        }
    )
    assert env == {"PATH": "/bin", "HOME": "/home/x", "LC_ALL": "C"}


def test_missing_binary_is_fatal(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr("job_scout.llm.claude_cli_provider.shutil.which", lambda name: None)
    with pytest.raises(LLMError) as info:
        ClaudeCliProvider(settings).complete("s", "u")
    assert info.value.fatal
    assert info.value.hint is not None
    assert "claude" in info.value.hint


def test_binary_vanishing_at_launch_is_fatal(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    with pytest.raises(LLMError) as info:
        _run(monkeypatch, settings, FakeRun(raises=FileNotFoundError("claude")))
    assert info.value.fatal


def test_cli_path_setting_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def which(name: str) -> str:
        seen.append(name)
        return name

    monkeypatch.setattr("job_scout.llm.claude_cli_provider.shutil.which", which)
    custom = Settings(provider=ProviderName.CLAUDE_CLI, claude_cli_path="/opt/claude")
    fake = FakeRun(_ok_payload())
    _run(monkeypatch, custom, fake)
    assert seen == ["/opt/claude"]
    assert fake.args[0] == "/opt/claude"


def test_timeout_is_an_llm_error(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    fake = FakeRun(raises=subprocess.TimeoutExpired(cmd=["claude", SECRET_USER], timeout=180))
    with pytest.raises(LLMError) as info:
        _run(monkeypatch, settings, fake)
    assert not info.value.fatal
    assert "180" in info.value.message


@pytest.mark.parametrize(
    "stdout",
    [
        _error_payload("Not logged in · Please run /login"),
        _error_payload("Failed to authenticate: OAuth session expired", status=None),
        _error_payload("something", status=401),
    ],
)
def test_auth_failure_is_fatal(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, stdout: str
) -> None:
    with pytest.raises(LLMError) as info:
        _run(monkeypatch, settings, FakeRun(stdout, returncode=1))
    assert info.value.fatal
    assert "log" in info.value.message.lower()


def test_plan_limit_is_not_fatal(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    with pytest.raises(LLMError) as info:
        _run(monkeypatch, settings, FakeRun(_error_payload("Usage limit reached", 429), 1))
    assert not info.value.fatal


def test_nonzero_exit_without_json_is_an_error(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    with pytest.raises(LLMError, match="exit code 2"):
        _run(monkeypatch, settings, FakeRun("boom", returncode=2))


@pytest.mark.parametrize("stdout", ["not json at all", "", "[]", '"text"', '{"result": ""}'])
def test_garbage_output_is_an_error(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, stdout: str
) -> None:
    with pytest.raises(LLMError):
        _run(monkeypatch, settings, FakeRun(stdout))


def test_error_messages_never_contain_prompt_text(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    cases = [
        FakeRun(raises=subprocess.TimeoutExpired(cmd=["claude", SECRET_USER], timeout=1)),
        FakeRun(_error_payload(f"echo {SECRET_USER}"), returncode=1),
        FakeRun(_error_payload(f"Not logged in {SECRET_USER}"), returncode=1),
        FakeRun(f"garbage {SECRET_USER}", returncode=1),
        FakeRun(f"garbage {SECRET_USER}"),
    ]
    for fake in cases:
        with pytest.raises(LLMError) as info:
            _run(monkeypatch, settings, fake)
        text = f"{info.value.message} {info.value.hint}"
        assert "Jane" not in text
        assert "secret-project" not in text
        assert "Hidden-rubric" not in text


def test_usage_summary_says_plan_usage() -> None:
    tracker = UsageTracker()
    line = tracker.summary_line("claude-cli/haiku")
    assert "plan usage via Claude CLI (no API charge)" in line
    assert "$" not in line
