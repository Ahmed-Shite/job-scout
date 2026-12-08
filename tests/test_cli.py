"""CLI tests with ``typer.testing.CliRunner`` (offline, demo source, mock AI)."""

from __future__ import annotations

import hashlib
import logging
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from job_scout import cli
from job_scout.cli import app
from job_scout.interfaces import (
    HealthStatus,
    Job,
    JobScoutError,
    Profile,
    Settings,
    SourceHealth,
)
from job_scout.sources.registry import discover_sources
from job_scout.storage import SQLiteStorage

REPO_ROOT = Path(__file__).resolve().parent.parent
runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("JOB_SCOUT_PROVIDER", "JOB_SCOUT_MODEL", "JOB_SCOUT_PROFILES_DIR"):
        monkeypatch.delenv(name, raising=False)
    discover_sources.cache_clear()
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    scout_level = logging.getLogger("job_scout").level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    logging.getLogger("job_scout").setLevel(scout_level)


@pytest.fixture(autouse=True)
def _no_real_browser_pdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI tests never start Chromium, even when the optional extra is installed."""
    monkeypatch.setattr(cli, "default_pdf_renderer", lambda: None)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A profiles root holding a clean copy of ``_example``."""
    target = tmp_path / "profiles"
    target.mkdir()
    for name in ("cv.md", "profile.yaml", ".env.example", "answers.yaml"):
        (target / "_example").mkdir(exist_ok=True)
        shutil.copyfile(REPO_ROOT / "profiles" / "_example" / name, target / "_example" / name)
    return target


def invoke(root: Path, *args: str) -> Any:
    return runner.invoke(app, ["--profiles-dir", str(root), *args])


def assert_clean_failure(result: Any, *needles: str) -> None:
    assert result.exit_code != 0
    assert "Traceback" not in result.output
    for needle in needles:
        assert needle in result.output, result.output


@pytest.fixture
def ran(root: Path) -> Path:
    """A profiles root where ``_example`` has been run once."""
    result = invoke(root, "run", "--profile", "_example")
    assert result.exit_code == 0, result.output
    return root


def first_job_id(root: Path) -> str:
    with SQLiteStorage(root / "_example" / "data" / "jobs.db") as storage:
        from job_scout.interfaces import JobQuery

        return storage.list_jobs(JobQuery())[0].job.job_id


# --------------------------------------------------------------------------- basics


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == "job-scout 0.1.0"


def test_help_lists_every_command() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("init", "run", "report", "list", "mark", "tailor", "sources", "doctor"):
        assert command in result.output


def test_missing_profile_option_is_a_usage_error(root: Path) -> None:
    result = invoke(root, "run")
    assert result.exit_code == 2
    assert "Traceback" not in result.output


# --------------------------------------------------------------------------- init


def test_init_creates_profile_and_prints_next_steps(root: Path) -> None:
    result = invoke(root, "init", "friend")
    assert result.exit_code == 0, result.output
    assert (root / "friend" / "cv.md").is_file()
    assert (root / "friend" / ".env").is_file()
    assert "Next steps" in result.output
    assert "doctor --profile friend" in result.output
    assert "remote_from" in result.output
    assert "countries" in result.output
    scaffolded = yaml.safe_load((root / "friend" / "profile.yaml").read_text())
    assert scaffolded["remote_from"] == "MA"  # copied from the example as is
    sources = scaffolded["sources"]
    assert sources["demo"]["enabled"] is False
    assert sources["remotive"]["enabled"] is True


def test_init_copies_the_example_answers(root: Path) -> None:
    result = invoke(root, "init", "friend")
    assert result.exit_code == 0, result.output
    answers = root / "friend" / "answers.yaml"
    assert answers.read_bytes() == (root / "_example" / "answers.yaml").read_bytes()
    assert "answers.yaml" in result.output


def test_init_refuses_existing_profile(root: Path) -> None:
    assert invoke(root, "init", "friend").exit_code == 0
    assert_clean_failure(invoke(root, "init", "friend"), "Error:", "already exists", "Hint:")


def test_init_rejects_path_traversal(root: Path) -> None:
    assert_clean_failure(invoke(root, "init", "../evil"), "Invalid profile name")
    assert not (root.parent / "evil").exists()


# --------------------------------------------------------------------------- run


def test_run_prints_summary_and_writes_digest(root: Path) -> None:
    result = invoke(root, "run", "--profile", "_example")
    assert result.exit_code == 0, result.output
    assert "fetched" in result.output
    assert "Top results:" in result.output
    assert "Digest:" in result.output
    assert "AI usage" in result.output
    assert "$0.0000" in result.output
    assert (root / "_example" / "reports" / "latest.html").is_file()
    assert (root / "_example" / "reports" / "latest.md").is_file()


def test_second_run_says_nothing_new_and_makes_no_ai_calls(ran: Path) -> None:
    result = invoke(ran, "run", "-p", "_example")
    assert result.exit_code == 0, result.output
    assert "new 0" in result.output
    assert "0 AI calls" in result.output
    assert "0 calls" in result.output
    latest = ran / "_example" / "reports" / "latest.html"
    assert f"No new jobs since the last run; latest digest unchanged: {latest}" in result.output
    assert "Top results" not in result.output


def test_run_dry_run_saves_nothing(root: Path) -> None:
    result = invoke(root, "run", "--profile", "_example", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "dry run" in result.output
    assert not (root / "_example" / "data").exists()
    assert (root / "_example" / "reports" / "dry-run" / "latest.html").is_file()


def test_run_sources_and_limit(root: Path) -> None:
    result = invoke(root, "run", "-p", "_example", "--sources", "demo", "--limit", "3", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "fetched 3" in result.output


def test_run_sources_accepts_comma_and_repeat(root: Path) -> None:
    result = invoke(
        root, "run", "-p", "_example", "--sources", "demo,demo", "--sources", "demo", "--dry-run"
    )
    assert result.exit_code == 0, result.output
    assert result.output.count("source demo") == 1


def test_run_unknown_source(root: Path) -> None:
    result = invoke(root, "run", "-p", "_example", "--sources", "nope", "--dry-run")
    assert_clean_failure(result, "Unknown source", "Hint:")


def test_run_unknown_profile(root: Path) -> None:
    result = invoke(root, "run", "--profile", "ghost")
    assert_clean_failure(result, "Error:", "not found", "job-scout init ghost")


def test_run_invalid_profile_name(root: Path) -> None:
    assert_clean_failure(invoke(root, "run", "--profile", "../x"), "Invalid profile name")


def test_run_reports_invalid_profile_yaml_with_field_names(root: Path) -> None:
    (root / "_example" / "profile.yaml").write_text("target_titles: []\nbogus: 1\n")
    result = invoke(root, "run", "-p", "_example")
    assert_clean_failure(result, "target_titles", "bogus")


def test_run_with_real_provider_but_no_key_explains_the_fix(root: Path) -> None:
    (root / "_example" / ".env").write_text("JOB_SCOUT_PROVIDER=anthropic\n")
    result = invoke(root, "run", "-p", "_example")
    assert_clean_failure(result, "ANTHROPIC_API_KEY", "Hint:")
    assert not (root / "_example" / "data" / "jobs.db").exists()


def test_dry_run_ignores_broken_settings_with_a_note(root: Path) -> None:
    (root / "_example" / ".env").write_text("JOB_SCOUT_PROVIDER=anthropic\n")
    result = invoke(root, "run", "-p", "_example", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "settings ignored in dry run" in result.output


def test_run_with_no_enabled_sources(root: Path) -> None:
    path = root / "_example" / "profile.yaml"
    path.write_text(path.read_text().replace("enabled: true", "enabled: false", 1))
    assert_clean_failure(invoke(root, "run", "-p", "_example"), "No job sources are enabled")


def test_secrets_from_env_file_never_reach_logs(root: Path) -> None:
    (root / "_example" / ".env").write_text("JOB_SCOUT_PROVIDER=mock\nSMTP_PASSWORD=pw-12345678\n")
    result = invoke(root, "-v", "run", "-p", "_example", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "pw-12345678" not in result.output


def test_verbose_shows_debug_logs(root: Path) -> None:
    result = invoke(root, "-v", "run", "-p", "_example", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "DEBUG job_scout" in result.output


# --------------------------------------------------------------------------- error boundary


def test_unexpected_error_is_short_and_suggests_verbose(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "run_pipeline_detailed", boom)
    result = invoke(root, "run", "-p", "_example")
    assert_clean_failure(result, "Unexpected error: RuntimeError: boom", "-v")


def test_unexpected_error_with_verbose_shows_traceback(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(cli, "run_pipeline_detailed", boom)
    result = invoke(root, "-v", "run", "-p", "_example")
    assert result.exit_code == 1
    assert "Traceback" in result.output


def test_job_scout_error_with_hint(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: object, **kwargs: object) -> None:
        raise JobScoutError("it broke", hint="try again")

    monkeypatch.setattr(cli, "run_pipeline_detailed", fail)
    result = invoke(root, "run", "-p", "_example")
    assert_clean_failure(result, "Error: it broke", "Hint: try again")
    assert result.exit_code == 1


def test_keyboard_interrupt_exits_130(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "run_pipeline_detailed", interrupt)
    result = invoke(root, "run", "-p", "_example")
    assert result.exit_code == 130
    assert "Interrupted" in result.output


# --------------------------------------------------------------------------- report


def test_report_without_digest(root: Path) -> None:
    assert_clean_failure(invoke(root, "report", "-p", "_example"), "No digest yet", "job-scout run")


def test_report_unknown_profile(root: Path) -> None:
    assert_clean_failure(invoke(root, "report", "-p", "ghost"), "not found")


def test_report_no_open_prints_path(ran: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url) or True)
    result = invoke(ran, "report", "-p", "_example", "--no-open")
    assert result.exit_code == 0
    assert "latest.html" in result.output
    assert opened == []


def test_report_opens_the_browser(ran: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url) or True)
    result = invoke(ran, "report", "-p", "_example")
    assert result.exit_code == 0
    assert len(opened) == 1
    assert opened[0].startswith("file://")
    assert opened[0].endswith("latest.html")


def test_report_tells_when_no_browser_can_open(ran: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: False)
    result = invoke(ran, "report", "-p", "_example")
    assert result.exit_code == 0
    assert "Could not open a browser" in result.output


def test_report_markdown(ran: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: pytest.fail("must not open"))
    result = invoke(ran, "report", "-p", "_example", "--markdown")
    assert result.exit_code == 0
    assert "Job digest for" in result.output


def test_report_markdown_missing_file(ran: Path) -> None:
    (ran / "_example" / "reports" / "latest.md").unlink()
    assert_clean_failure(invoke(ran, "report", "-p", "_example", "--markdown"), "is missing")


# --------------------------------------------------------------------------- list


def test_list_without_database(root: Path) -> None:
    assert_clean_failure(invoke(root, "list", "-p", "_example"), "No stored jobs", "job-scout run")


def test_list_shows_table_sorted_by_score(ran: Path) -> None:
    result = invoke(ran, "list", "-p", "_example")
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split()[:3] == ["ID", "SCORE", "TIER"]
    scores = [int(line.split()[1]) for line in lines[1:-1]]
    assert scores == sorted(scores, reverse=True)
    assert "job(s)" in lines[-1]


def test_list_min_score_and_limit(ran: Path) -> None:
    result = invoke(ran, "list", "-p", "_example", "--min-score", "80", "--limit", "2")
    assert result.exit_code == 0
    rows = result.output.splitlines()[1:-1]
    assert 1 <= len(rows) <= 2
    assert all(int(row.split()[1]) >= 80 for row in rows)


def test_list_nothing_matches(ran: Path) -> None:
    result = invoke(ran, "list", "-p", "_example", "--min-score", "100")
    assert result.exit_code == 0
    assert "No matching jobs" in result.output


def test_list_status_filter_and_bad_status(ran: Path) -> None:
    job_id = first_job_id(ran)
    assert invoke(ran, "mark", job_id[:6], "shortlisted", "-p", "_example").exit_code == 0
    result = invoke(ran, "list", "-p", "_example", "--status", "shortlisted")
    assert result.exit_code == 0
    assert job_id[:8] in result.output
    assert result.output.strip().endswith("1 job(s)")
    assert_clean_failure(
        invoke(ran, "list", "-p", "_example", "--status", "bogus"), "Unknown status", "shortlisted"
    )


def test_list_all_includes_unscored(ran: Path) -> None:
    scored = invoke(ran, "list", "-p", "_example").output.splitlines()[-1]
    everything = invoke(ran, "list", "-p", "_example", "--all").output.splitlines()[-1]
    assert int(everything.split()[0]) > int(scored.split()[0])


def test_list_min_score_out_of_range_is_usage_error(ran: Path) -> None:
    assert invoke(ran, "list", "-p", "_example", "--min-score", "101").exit_code == 2


# --------------------------------------------------------------------------- mark


def test_mark_with_prefix_and_note(ran: Path) -> None:
    job_id = first_job_id(ran)
    result = invoke(ran, "mark", job_id[:5], "Applied", "-p", "_example", "--note", "sent CV")
    assert result.exit_code == 0, result.output
    assert f"Marked {job_id[:8]}" in result.output
    assert "as applied" in result.output
    with SQLiteStorage(ran / "_example" / "data" / "jobs.db") as storage:
        assert storage.get_status(job_id).value == "applied"


def test_mark_bad_status(ran: Path) -> None:
    job_id = first_job_id(ran)
    assert_clean_failure(
        invoke(ran, "mark", job_id[:6], "done", "-p", "_example"), "Unknown status", "Hint:"
    )


def test_mark_unknown_and_too_short_ids(ran: Path) -> None:
    assert_clean_failure(
        invoke(ran, "mark", "zzzzzz", "applied", "-p", "_example"), "No job matches"
    )
    assert_clean_failure(invoke(ran, "mark", "ab", "applied", "-p", "_example"), "too short")


def test_mark_ambiguous_prefix(root: Path) -> None:
    seen: dict[str, str] = {}
    first = second = None
    for n in range(100_000):
        url = f"https://example.com/jobs/{n}"
        prefix = hashlib.sha256(url.encode()).hexdigest()[:4]
        if prefix in seen:
            first, second = seen[prefix], url
            break
        seen[prefix] = url
    assert first is not None and second is not None
    jobs = [
        Job(title=f"Dev {i}", company="Acme", url=url, source="demo", description=f"d{i}")
        for i, url in enumerate((first, second))
    ]
    with SQLiteStorage(root / "_example" / "data" / "jobs.db") as storage:
        storage.upsert_jobs(jobs)
    shared = jobs[0].job_id[:4]
    assert jobs[1].job_id[:4] == shared  # job ids are the SHA-256 of the canonical URL
    result = invoke(root, "mark", shared, "applied", "-p", "_example")
    assert_clean_failure(result, "more than one job", "longer prefix")


def test_mark_without_database(root: Path) -> None:
    assert_clean_failure(
        invoke(root, "mark", "abcd", "applied", "-p", "_example"), "No stored jobs"
    )


# --------------------------------------------------------------------------- tailor


def _tailored_folders(root: Path, job_id: str) -> list[Path]:
    return list((root / "_example" / "reports" / "tailored").glob(f"{job_id}-*"))


def test_tailor_writes_the_folder(ran: Path) -> None:
    job_id = first_job_id(ran)
    result = invoke(ran, "tailor", job_id[:6], "-p", "_example")
    assert result.exit_code == 0, result.output
    folders = _tailored_folders(ran, job_id)
    assert len(folders) == 1
    for name in ("cv.md", "cv.html", "cover_letter.md", "notes.md"):
        assert (folders[0] / name).is_file() and str(folders[0] / name) in result.output
    assert "No AI rewrite happened" in result.output  # the mock provider
    assert "print to PDF" in result.output  # no PDF renderer: the fallback hint
    assert "AI usage" in result.output


def test_tailor_writes_pdfs_with_an_injected_renderer(
    ran: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def renderer(html: str, path: Path) -> None:
        path.write_bytes(b"%PDF fake")

    monkeypatch.setattr(cli, "default_pdf_renderer", lambda: renderer)
    job_id = first_job_id(ran)
    result = invoke(ran, "tailor", job_id[:6], "-p", "_example")
    assert result.exit_code == 0, result.output
    folder = _tailored_folders(ran, job_id)[0]
    cv_pdf = folder / "Samira-El-Idrissi-CV.pdf"
    assert cv_pdf.is_file() and (folder / "Samira-El-Idrissi-Cover-Letter.pdf").is_file()
    assert str(cv_pdf) in result.output


def test_tailor_warns_when_the_cv_contains_unknown_facts(
    ran: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from job_scout.llm.mock_provider import MockProvider
    from job_scout.tailor import CV_SYSTEM_PROMPT, NOTES_MARKER

    class Inventing(MockProvider):
        @property
        def name(self) -> str:
            return "fake"

        def complete(self, system: str, user: str, *, json_mode: bool = False) -> Any:
            response = super().complete(system, user, json_mode=json_mode)
            text = f"# Samira\n\n**Engineer, Globex Corp** (2031)\n{NOTES_MARKER}\n## What\n- x"
            return response.model_copy(
                update={"text": text if system == CV_SYSTEM_PROMPT else "A letter."}
            )

    monkeypatch.setattr(cli, "get_provider", lambda settings: Inventing())
    result = invoke(ran, "tailor", first_job_id(ran)[:6], "-p", "_example")
    assert result.exit_code == 0, result.output
    assert "were not found in your CV" in result.output
    assert "Warning: 2 item(s)" in result.output


def test_tailor_unknown_job(ran: Path) -> None:
    assert_clean_failure(invoke(ran, "tailor", "zzzzzz", "-p", "_example"), "No job matches")


def test_tailor_without_database(root: Path) -> None:
    assert_clean_failure(invoke(root, "tailor", "abcd", "-p", "_example"), "No stored jobs")


def test_tailor_write_failure(ran: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(cli, "tailor_package", boom)
    job_id = first_job_id(ran)
    assert_clean_failure(invoke(ran, "tailor", job_id[:6], "-p", "_example"), "disk full")


# --------------------------------------------------------------------------- sources


class _FakeSource:
    def __init__(self, name: str, *, default: bool, reason: str | None = None) -> None:
        self.name = name
        self.description = f"fake {name}"
        self.enabled_by_default = default
        self.disabled_reason = reason

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        return []

    def health_check(self) -> SourceHealth:
        return SourceHealth(name=self.name, status=HealthStatus.OK, message="fine")


def test_sources_no_check_lists_real_plugins(root: Path) -> None:
    result = invoke(root, "sources", "--no-check")
    assert result.exit_code == 0, result.output
    assert "demo" in result.output
    assert "health:" not in result.output


def test_sources_with_health_and_profile_state(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = {
        "demo": _FakeSource("demo", default=False, reason="sample data"),
        "remotive": _FakeSource("remotive", default=True),
    }
    monkeypatch.setattr(cli, "discover_sources", lambda: fakes)
    result = invoke(root, "sources")
    assert result.exit_code == 0, result.output
    assert "health: ok: fine" in result.output  # remotive is on by default
    assert "health: off — sample data" in result.output  # demo is off: not contacted
    assert result.output.count("sample data") == 1  # the reason is printed once
    no_check = invoke(root, "sources", "--no-check")
    assert "off by default:" in no_check.output  # no health line, so the reason shows here
    per_profile = invoke(root, "sources", "-p", "_example", "--no-check")
    assert per_profile.exit_code == 0
    lines = {
        line.split()[0]: line for line in per_profile.output.splitlines() if line[:1].isalpha()
    }
    assert " on " in lines["demo"]  # the example profile enables demo
    assert " off " in lines["remotive"]  # ...and switches the live ones off


def test_sources_health_failing_and_unknown(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fakes = {"x": _FakeSource("x", default=True)}
    monkeypatch.setattr(cli, "discover_sources", lambda: fakes)
    monkeypatch.setattr(
        cli,
        "check_health",
        lambda sources, **_: [
            SourceHealth(name="x", status=HealthStatus.FAILING, message="HTTP 403")
        ],
    )
    assert "FAILING: HTTP 403" in invoke(root, "sources").output


def test_sources_unknown_profile(root: Path) -> None:
    assert_clean_failure(invoke(root, "sources", "-p", "ghost", "--no-check"), "not found")


# --------------------------------------------------------------------------- doctor


def test_doctor_passes_for_the_example_profile(root: Path) -> None:
    result = invoke(root, "doctor", "-p", "_example", "--no-network")
    assert result.exit_code == 0, result.output
    assert "warning" in result.output
    assert "0 failed" in result.output
    assert "demo mode" in result.output


def test_doctor_fails_with_nonzero_exit(root: Path) -> None:
    result = invoke(root, "doctor", "-p", "ghost", "--no-network")
    assert result.exit_code == 1
    assert "FAIL" in result.output
    assert "job-scout init ghost" in result.output
    assert "Traceback" not in result.output


def test_doctor_without_profile_and_with_llm_check(root: Path) -> None:
    assert invoke(root, "init", "friend").exit_code == 0
    result = invoke(root, "doctor", "--no-network", "--check-llm", "-p", "friend")
    assert result.exit_code == 0, result.output
    assert "AI ping" in result.output
    assert invoke(root, "doctor", "--no-network").exit_code == 0


def test_doctor_runs_the_network_check(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("job_scout.doctor._probe_network", lambda url, timeout_s: 200)
    result = invoke(root, "doctor")
    assert "internet reachable" in result.output


# ------------------------------------------------------------ AI failure handling


class _DeadProvider:
    """A provider whose key is always rejected."""

    name = "dead"
    model = "dead/model"
    calls = 0

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> Any:
        from job_scout.interfaces import LLMError

        type(self).calls += 1
        raise LLMError(
            "The AI provider rejected sk-live-ABCDEFGH12345678.", hint="Check key", fatal=True
        )


def test_run_exits_non_zero_when_the_ai_provider_fails(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _DeadProvider.calls = 0
    monkeypatch.setattr("job_scout.pipeline.get_provider", lambda settings: _DeadProvider())
    monkeypatch.setattr(cli, "_settings_for_run", lambda paths, *, dry_run: Settings())
    result = invoke(root, "run", "--profile", "_example")
    assert result.exit_code == 1, result.output
    assert _DeadProvider.calls == 1
    assert "could not be scored: The AI provider rejected ***. (Check key)" in result.output
    assert "sk-live" not in result.output
    assert "No new jobs" not in result.output
    assert "1 calls (1 failed)" in result.output


def test_unexpected_error_is_redacted(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("connection refused for key sk-live-ABCDEFGH12345678")

    monkeypatch.setattr(cli, "run_pipeline_detailed", boom)
    result = invoke(root, "-v", "run", "--profile", "_example")
    assert result.exit_code == 1
    assert "sk-live" not in result.output
    assert "***" in result.output


def test_run_exits_non_zero_when_every_source_fails(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from job_scout.interfaces import RunStats, SourceRunResult
    from job_scout.pipeline import PipelineResult

    stats = RunStats(
        profile="_example",
        sources=[SourceRunResult(name="demo", ok=False, error="down", job_count=0)],
    )
    monkeypatch.setattr(
        cli, "run_pipeline_detailed", lambda *a, **k: PipelineResult(stats, [], "AI usage")
    )
    result = invoke(root, "run", "--profile", "_example")
    assert result.exit_code == 1
    assert "every source failed" in result.output
    assert "No new jobs" not in result.output
