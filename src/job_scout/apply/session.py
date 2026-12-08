"""Run one assisted session: open the page, read the form, plan, fill, highlight, stop.

The session never submits anything: ``FormDriver`` has no such method. The human reviews
the form and presses the final button.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from job_scout.apply.detect import HiringSystem, detect_system
from job_scout.apply.driver import FormDriver, Mark, Obstacle
from job_scout.apply.models import Action, ApplicationPlan, FieldPlan, FormField
from job_scout.interfaces import ApplyError

logger = logging.getLogger("job_scout.apply.session")

PlanBuilder = Callable[[list[FormField], HiringSystem], ApplicationPlan]
MIN_FORM_FIELDS = 3  # fewer than this and the page is probably a listing, not the form
_MAX_PAUSES = 3
BANNER_TEXT = (
    "job-scout filled what it could. Check every field, then press the final button "
    "yourself. It will never press it for you."
)
_OBSTACLE_TEXT = {
    Obstacle.LOGIN: "This page asks you to log in. Log in yourself in the window.",
    Obstacle.CAPTCHA: "This page shows a CAPTCHA. Solve it yourself in the window.",
}


@dataclass(frozen=True)
class SessionIO:
    """How the session talks to the person."""

    say: Callable[[str], None]
    pause: Callable[[str], None]  # show a message, wait for Enter
    show_plan: Callable[[ApplicationPlan], None]


def _read_form(driver: FormDriver, io: SessionIO) -> list[FormField]:
    followed, pauses = False, 0
    while True:
        fields = driver.extract_fields()
        obstacle = driver.obstacle()
        if len(fields) < MIN_FORM_FIELDS and not followed:
            followed = True
            if driver.follow_external_apply_link():
                io.say("Followed the listing's Apply link to the employer's page (once).")
                continue
        if obstacle is not None and len(fields) < MIN_FORM_FIELDS and pauses < _MAX_PAUSES:
            pauses += 1
            io.pause(f"{_OBSTACLE_TEXT[obstacle]} Then press Enter here to continue.")
            continue
        if obstacle is Obstacle.CAPTCHA:
            io.say(_OBSTACLE_TEXT[Obstacle.CAPTCHA] + " Do it before you submit.")
        return fields


def _carry_out(driver: FormDriver, item: FieldPlan) -> None:
    if item.action is Action.FILL:
        driver.fill_text(item.field, item.value)
    elif item.action is Action.SELECT:
        driver.choose(item.field, item.value)
    elif item.action is Action.CHECK:
        driver.tick(item.field)
    elif item.action is Action.UPLOAD and item.file is not None:
        driver.upload(item.field, item.file)


def apply_plan(driver: FormDriver, plan: ApplicationPlan) -> None:
    """Fill what the plan says and highlight every field. A failing field never stops the rest."""
    for item in plan.fields:
        if item.action is Action.LEAVE:
            driver.mark(item.field, Mark.ATTENTION)
            continue
        try:
            _carry_out(driver, item)
        except ApplyError as exc:
            plan.warnings.append(f"Could not fill '{item.field.label}': {exc.message}")
            driver.mark(item.field, Mark.ATTENTION)
            continue
        driver.mark(item.field, Mark.ATTENTION if item.ai_draft else Mark.FILLED)


def run_session(
    driver: FormDriver,
    url: str,
    build_plan: PlanBuilder,
    io: SessionIO,
    *,
    screenshot: Path | None = None,
) -> ApplicationPlan:
    """Open ``url``, plan and fill the form, then stop (the caller waits for the human)."""
    driver.open(url)
    fields = _read_form(driver, io)
    plan = build_plan(fields, detect_system(driver.current_url()))
    if not fields:
        plan.warnings.append("No form fields were found on the page. Fill the form yourself.")
    io.show_plan(plan)
    apply_plan(driver, plan)
    driver.banner(BANNER_TEXT)
    if screenshot is not None:
        driver.screenshot(screenshot)
    logger.info("apply session filled=%d left=%d", len(plan.to_fill), len(plan.for_human))
    return plan
