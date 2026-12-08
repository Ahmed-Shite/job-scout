"""``job-scout apply``: plan-only mode, browser flow with a fake driver, status updates."""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from job_scout.apply import flow as apply_flow
from job_scout.apply.driver import FormDriver
from job_scout.apply.models import FormField
from job_scout.cli import app
from job_scout.interfaces import JobQuery, JobStatus
from job_scout.sources.registry import discover_sources
from job_scout.storage import SQLiteStorage
from tests.apply.conftest import REPO_ROOT
from tests.apply.fakes import FakeDriver

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("JOB_SCOUT_PROVIDER", "JOB_SCOUT_MODEL", "JOB_SCOUT_PROFILES_DIR"):
        monkeypatch.delenv(name, raising=False)
    from job_scout import cli

    monkeypatch.setattr(cli, "default_pdf_renderer", lambda: None)
    discover_sources.cache_clear()
    root_logger = logging.getLogger()
    handlers, level = list(root_logger.handlers), root_logger.level
    yield
    root_logger.handlers[:] = handlers
    root_logger.setLevel(level)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    target = tmp_path / "profiles"
    (target / "_example").mkdir(parents=True)
    for name in ("cv.md", "profile.yaml", ".env.example", "answers.yaml"):
        shutil.copyfile(REPO_ROOT / "profiles" / "_example" / name, target / "_example" / name)
    assert invoke(target, "run", "--profile", "_example").exit_code == 0
    return target


def invoke(root: Path, *args: str, input: str | None = None) -> Any:
    return runner.invoke(app, ["--profiles-dir", str(root), *args], input=input)


def job_ids(root: Path) -> list[str]:
    with SQLiteStorage(root / "_example" / "data" / "jobs.db") as storage:
        return [r.job.job_id for r in storage.list_jobs(JobQuery(scored_only=True, limit=10))]


def status_of(root: Path, job_id: str) -> tuple[JobStatus, str | None]:
    with SQLiteStorage(root / "_example" / "data" / "jobs.db") as storage:
        record = next(
            r
            for r in storage.list_jobs(JobQuery(scored_only=False, limit=50))
            if r.job.job_id == job_id
        )
        return record.status, record.status_note


def tailored(root: Path, job_id: str) -> list[Path]:
    return list((root / "_example" / "reports" / "tailored").glob(f"{job_id}-*"))


@pytest.fixture
def fake_browser(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[FormField]], FakeDriver]:
    """Install a fake browser; returns a function that sets the form it will show."""
    monkeypatch.setattr(apply_flow, "ensure_extra", lambda: None)
    holder: dict[str, FakeDriver] = {}

    def factory(user_data_dir: Path, headless: bool) -> FormDriver:
        return holder["driver"]

    monkeypatch.setattr(apply_flow, "default_driver_factory", factory)

    def install(fields: list[FormField]) -> FakeDriver:
        holder["driver"] = FakeDriver([fields])
        return holder["driver"]

    return install


# ------------------------------------------------------------------ plan only


@pytest.mark.parametrize("flag", ["--no-browser", "--dry-run"])
def test_plan_only_writes_the_plan_and_opens_nothing(
    root: Path, flag: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def must_not_open(*args: object) -> FormDriver:
        raise AssertionError("a browser was opened")

    monkeypatch.setattr(apply_flow, "default_driver_factory", must_not_open)
    job_id = job_ids(root)[0]
    result = invoke(root, "apply", job_id[:6], "-p", "_example", flag)
    assert result.exit_code == 0, result.output
    folder = tailored(root, job_id)
    assert len(folder) == 1
    plan = (folder[0] / "application_plan.md").read_text(encoding="utf-8")
    assert "## Will fill" in plan and "## Left for you" in plan and "Samira" in plan
    assert "Will fill (" in result.output and "Left for you (" in result.output
    assert "Nothing was opened and nothing was sent." in result.output
    assert "Did you submit" not in result.output
    assert status_of(root, job_id)[0] is JobStatus.NEW


def test_plan_only_reuses_an_existing_tailored_folder(root: Path) -> None:
    job_id = job_ids(root)[0]
    assert invoke(root, "tailor", job_id[:6], "-p", "_example").exit_code == 0
    result = invoke(root, "apply", job_id[:6], "-p", "_example", "--no-browser")
    assert result.exit_code == 0, result.output
    assert len(tailored(root, job_id)) == 1
    assert "Using the tailored files already in" in result.output
    assert invoke(root, "apply", job_id[:6], "-p", "_example", "--no-browser").exit_code == 0
    assert len(tailored(root, job_id)) == 1


def test_plan_only_runs_the_tailor_step_when_there_is_no_folder(root: Path) -> None:
    job_id = job_ids(root)[0]
    assert tailored(root, job_id) == []
    result = invoke(root, "apply", job_id[:6], "-p", "_example", "--no-browser")
    assert "Tailored files saved in" in result.output and len(tailored(root, job_id)) == 1


# ------------------------------------------------------------------ browser flow


def test_submitted_yes_marks_the_job_applied_with_the_date(
    root: Path, fake_browser: Callable[[list[FormField]], FakeDriver]
) -> None:
    from tests.apply.test_session import make_fields

    driver = fake_browser(make_fields())
    job_id = job_ids(root)[0]
    result = invoke(root, "apply", job_id[:6], "-p", "_example", input="y\n")
    assert result.exit_code == 0, result.output
    assert "Did you submit it?" in result.output
    status, note = status_of(root, job_id)
    assert status is JobStatus.APPLIED and note is not None and note.startswith("applied 20")
    assert driver.waited and driver.closed
    assert any(c[0] == "fill_text" for c in driver.calls)
    assert driver.methods() <= {
        "open", "extract_fields", "follow_external_apply_link", "fill_text", "choose", "tick",
        "upload", "mark", "banner", "screenshot", "wait_until_closed", "close",
    }  # fmt: skip


@pytest.mark.parametrize("answer", ["n\n", "\n"])
def test_submitted_no_leaves_the_status_alone(
    root: Path, fake_browser: Callable[[list[FormField]], FakeDriver], answer: str
) -> None:
    from tests.apply.test_session import make_fields

    fake_browser(make_fields())
    job_id = job_ids(root)[0]
    result = invoke(root, "apply", job_id[:6], "-p", "_example", input=answer)
    assert result.exit_code == 0, result.output
    assert "Status left unchanged." in result.output
    assert status_of(root, job_id)[0] is JobStatus.NEW


def test_browser_is_closed_even_when_the_session_fails(
    root: Path,
    fake_browser: Callable[[list[FormField]], FakeDriver],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Broken(FakeDriver):
        def extract_fields(self) -> list[FormField]:
            raise RuntimeError("boom")

    holder = Broken([[]])
    monkeypatch.setattr(apply_flow, "default_driver_factory", lambda _dir, _headless: holder)
    result = invoke(root, "apply", job_ids(root)[0][:6], "-p", "_example", input="y\n")
    assert result.exit_code == 1 and "Unexpected error" in result.output
    assert holder.closed


# ------------------------------------------------------------------ errors


def test_missing_extra_gives_a_clean_error(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from job_scout.apply import browser

    monkeypatch.setattr(browser, "playwright_available", lambda: False)
    result = invoke(root, "apply", job_ids(root)[0][:6], "-p", "_example")
    assert result.exit_code == 1 and "Traceback" not in result.output
    assert "optional 'apply' extra" in result.output
    assert "uv sync --extra apply && uv run playwright install chromium" in result.output
    assert tailored(root, job_ids(root)[0]) == []  # it failed before any AI call


def test_plan_only_does_not_need_the_extra(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from job_scout.apply import browser

    monkeypatch.setattr(browser, "playwright_available", lambda: False)
    result = invoke(root, "apply", job_ids(root)[0][:6], "-p", "_example", "--no-browser")
    assert result.exit_code == 0, result.output


def test_missing_answers_yaml(root: Path) -> None:
    (root / "_example" / "answers.yaml").unlink()
    result = invoke(root, "apply", job_ids(root)[0][:6], "-p", "_example", "--no-browser")
    assert result.exit_code == 1 and "answers.yaml not found" in result.output
    assert "Hint:" in result.output and "Traceback" not in result.output


def test_job_id_or_shortlisted_is_required(root: Path) -> None:
    neither = invoke(root, "apply", "-p", "_example", "--no-browser")
    assert neither.exit_code == 1 and "either a job id or --shortlisted" in neither.output
    both = invoke(root, "apply", "abcd1234", "-p", "_example", "--shortlisted", "--no-browser")
    assert both.exit_code == 1 and "either a job id or --shortlisted" in both.output


def test_unknown_job(root: Path) -> None:
    result = invoke(root, "apply", "zzzzzz", "-p", "_example", "--no-browser")
    assert result.exit_code == 1 and "No job matches" in result.output


# ------------------------------------------------------------------ shortlisted


def test_shortlisted_walks_through_each_job_with_a_confirmation(
    root: Path,
    fake_browser: Callable[[list[FormField]], FakeDriver],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tests.apply.test_session import make_fields

    first, second, third = job_ids(root)[:3]
    for job_id in (first, second, third):
        assert invoke(root, "mark", job_id[:6], "shortlisted", "-p", "_example").exit_code == 0
    drivers: list[FakeDriver] = []

    def make(user_data_dir: Path, headless: bool) -> FormDriver:
        drivers.append(FakeDriver([make_fields()]))
        return drivers[-1]

    monkeypatch.setattr(apply_flow, "default_driver_factory", make)
    # job 1: open, submitted yes. job 2: skip. job 3: open, submitted no.
    answers = "y\ny\nn\ny\nn\n"
    result = invoke(root, "apply", "-p", "_example", "--shortlisted", input=answers)
    assert result.exit_code == 0, result.output
    assert result.output.count("Open the application for") == 3
    assert "Skipped." in result.output and len(drivers) == 2
    statuses = {job_id: status_of(root, job_id)[0] for job_id in (first, second, third)}
    applied = [j for j, st in statuses.items() if st is JobStatus.APPLIED]
    assert len(applied) == 1 and list(statuses.values()).count(JobStatus.SHORTLISTED) == 2


def test_shortlisted_with_none_says_so(root: Path) -> None:
    result = invoke(root, "apply", "-p", "_example", "--shortlisted", "--no-browser")
    assert result.exit_code == 0 and "No shortlisted jobs" in result.output
