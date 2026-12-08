"""One apply run for one job: plan the form, optionally fill it in a browser, stop."""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from job_scout.apply.answers import Answers
from job_scout.apply.detect import HiringSystem, detect_system
from job_scout.apply.drafts import Drafter
from job_scout.apply.driver import FormDriver
from job_scout.apply.fill import PlanContext, plan_application
from job_scout.apply.forms import expected_fields
from job_scout.apply.models import ApplicationPlan, FormField
from job_scout.apply.plan_text import plan_markdown, terminal_lines
from job_scout.apply.session import SessionIO, run_session
from job_scout.interfaces import ApplyError, Job, LLMProvider, LLMResponse, LoadedProfile
from job_scout.tailor import TailoredFiles, is_placeholder_letter
from job_scout.tailor_guard import GuardFinding, check_tailored_cv

logger = logging.getLogger("job_scout.apply.flow")

DriverFactory = Callable[[Path, bool], FormDriver]
HEADLESS_ENV = "JOB_SCOUT_APPLY_HEADLESS"  # testing aid: run without a visible window
SCREENSHOT_ENV = "JOB_SCOUT_APPLY_SCREENSHOT"  # testing aid: save a picture of the filled form
PLAN_FILE = "application_plan.md"
PREVIEW_DRAFT = "(an AI draft is written when the real form is read)"


@dataclass
class ApplyOutcome:
    """What ``run_apply`` did."""

    plan: ApplicationPlan
    plan_path: Path
    opened_browser: bool
    findings: list[GuardFinding] = field(default_factory=list)
    responses: list[LLMResponse] = field(default_factory=list)


def ensure_extra() -> None:
    """Raise a clean error when the optional ``apply`` extra is missing."""
    from job_scout.apply.browser import INSTALL_HINT, playwright_available

    if not playwright_available():
        raise ApplyError("The apply assistant needs the optional 'apply' extra.", hint=INSTALL_HINT)


def default_driver_factory(user_data_dir: Path, headless: bool) -> FormDriver:
    """Open the real Chromium window (needs the ``apply`` extra)."""
    from job_scout.apply.browser import PlaywrightDriver

    return PlaywrightDriver(user_data_dir, headless=headless)


def _context(
    job: Job, files: TailoredFiles, loaded: LoadedProfile, draft: Callable[[FormField], str | None]
) -> PlanContext:
    letter = files.letter_md.read_text(encoding="utf-8") if files.letter_md.is_file() else ""
    real_letter = bool(letter.strip()) and not is_placeholder_letter(letter)
    return PlanContext(
        cv_pdf=files.cv_pdf,
        cover_letter_pdf=files.letter_pdf if real_letter else None,
        cover_letter_text=letter.strip() if real_letter else "",
        job_country=job.country,
        draft=draft,
    )


def _preview_plan(
    job: Job, url: str, answers: Answers, ctx: PlanContext, system: HiringSystem
) -> ApplicationPlan:
    preview_ctx = PlanContext(
        cv_pdf=ctx.cv_pdf,
        cover_letter_pdf=ctx.cover_letter_pdf,
        cover_letter_text=ctx.cover_letter_text,
        job_country=job.country,
        draft=lambda _field: PREVIEW_DRAFT,
    )
    return plan_application(
        system, url, expected_fields(system), answers, preview_ctx, preview_only=True
    )


def _write_plan(
    plan: ApplicationPlan, job: Job, files: TailoredFiles, findings: list[GuardFinding]
) -> Path:
    path = files.folder / PLAN_FILE
    path.write_text(plan_markdown(plan, job, findings), encoding="utf-8")
    return path


def run_apply(
    job: Job,
    loaded: LoadedProfile,
    files: TailoredFiles,
    provider: LLMProvider,
    answers: Answers,
    *,
    no_browser: bool,
    factory: DriverFactory,
    io: SessionIO,
) -> ApplyOutcome:
    """Plan the application; with a browser, also fill the form and wait for the human."""
    url = job.apply_url or job.url
    cv_text = files.cv_md.read_text(encoding="utf-8")
    findings = check_tailored_cv(loaded.cv_text, cv_text)
    drafter = Drafter(job, loaded, provider)
    ctx = _context(job, files, loaded, drafter)
    if no_browser:
        plan = _preview_plan(job, url, answers, ctx, detect_system(url))
        plan.warnings += _finding_warnings(findings)
        io.show_plan(plan)
        return ApplyOutcome(plan, _write_plan(plan, job, files, findings), False, findings)

    def build(fields: list[FormField], system: HiringSystem) -> ApplicationPlan:
        plan = plan_application(system, url, fields, answers, ctx)
        plan.warnings += _finding_warnings(findings)
        return plan

    written: list[Path] = []

    def save(plan: ApplicationPlan) -> None:
        written[:] = [_write_plan(plan, job, files, findings)]

    plan = _run_in_browser(loaded, build, url, factory, io, save)
    return ApplyOutcome(plan, written[0], True, findings, drafter.responses)


def _run_in_browser(
    loaded: LoadedProfile,
    build: Callable[[list[FormField], HiringSystem], ApplicationPlan],
    url: str,
    factory: DriverFactory,
    io: SessionIO,
    save: Callable[[ApplicationPlan], None],
) -> ApplicationPlan:
    headless = bool(os.environ.get(HEADLESS_ENV))
    shot = os.environ.get(SCREENSHOT_ENV)
    driver = factory(loaded.paths.browser_dir, headless)
    try:
        plan = run_session(driver, url, build, io, screenshot=Path(shot) if shot else None)
        save(plan)  # written before the wait, so it survives an interrupted session
        io.say(
            "The form is filled as far as possible. Review it, then press the final button "
            "yourself. Close the window or press Enter here when you are done."
        )
        driver.wait_until_closed()
        return plan
    finally:
        driver.close()


def _finding_warnings(findings: list[GuardFinding]) -> list[str]:
    if not findings:
        return []
    return [
        f"{len(findings)} item(s) in the tailored CV were not found in your CV: "
        "check 'Check: not found in your CV' in notes.md before you send it."
    ]


def plan_lines(plan: ApplicationPlan) -> list[str]:
    """Terminal lines for a plan (re-exported for the CLI)."""
    return terminal_lines(plan)
