"""Session orchestration with a fake driver: fill, mark, stop; obstacles; apply link."""

from __future__ import annotations

from pathlib import Path

from job_scout.apply.answers import Answers
from job_scout.apply.detect import HiringSystem
from job_scout.apply.driver import Obstacle
from job_scout.apply.fill import PlanContext, plan_application
from job_scout.apply.models import ApplicationPlan, FieldKind, FormField
from job_scout.apply.session import BANNER_TEXT, SessionIO, run_session
from tests.apply.fakes import FakeDriver

ANSWERS = Answers(full_name="Pat Example", email="pat@example.com", phone="+000 0000")


def make_fields() -> list[FormField]:
    return [
        FormField(key="1", label="Full name", kind=FieldKind.TEXT),
        FormField(key="2", label="Email", kind=FieldKind.EMAIL),
        FormField(key="3", label="Phone", kind=FieldKind.TEL),
        FormField(key="4", label="Resume", kind=FieldKind.FILE),
        FormField(key="5", label="Gender", kind=FieldKind.TEXT),
    ]


class Recorder:
    def __init__(self) -> None:
        self.said: list[str] = []
        self.paused: list[str] = []
        self.shown: list[ApplicationPlan] = []

    def io(self) -> SessionIO:
        return SessionIO(
            say=self.said.append, pause=self.paused.append, show_plan=self.shown.append
        )


def builder(cv: Path | None) -> object:
    def build(fields: list[FormField], system: HiringSystem) -> ApplicationPlan:
        return plan_application(system, "u", fields, ANSWERS, PlanContext(cv_pdf=cv))

    return build


def run_fake_session(driver: FakeDriver, tmp_path: Path) -> FakeDriver:
    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF")
    run_session(driver, "https://careers.example.com/job/1", builder(cv), Recorder().io())  # type: ignore[arg-type]
    return driver


def test_fills_marks_and_stops(tmp_path: Path) -> None:
    recorder = Recorder()
    driver = FakeDriver([make_fields()])
    cv = tmp_path / "cv.pdf"
    plan = run_session(driver, "https://x.test/a", builder(cv), recorder.io())  # type: ignore[arg-type]
    assert ("fill_text", "Full name=Pat Example") in driver.calls
    assert ("fill_text", "Email=pat@example.com") in driver.calls
    assert ("upload", "Resume=cv.pdf") in driver.calls
    assert ("mark", "Gender:attention") in driver.calls  # sensitive: left for the human
    assert ("mark", "Full name:filled") in driver.calls
    assert ("banner", "") in driver.calls
    assert [c[0] for c in driver.calls][-1] == "banner"  # then it stops: nothing else follows
    assert recorder.shown == [plan] and BANNER_TEXT.startswith("job-scout filled")
    assert len(plan.for_human) == 1


def test_a_failing_field_is_reported_and_the_rest_continue(tmp_path: Path) -> None:
    from job_scout.interfaces import ApplyError

    class Flaky(FakeDriver):
        def fill_text(self, field: FormField, value: str) -> None:
            if field.label == "Full name":
                raise ApplyError("Typing failed.")
            super().fill_text(field, value)

    driver = Flaky([make_fields()])
    plan = run_session(driver, "u", builder(None), Recorder().io())  # type: ignore[arg-type]
    assert any("Could not fill 'Full name'" in w for w in plan.warnings)
    assert ("fill_text", "Email=pat@example.com") in driver.calls
    assert ("mark", "Full name:attention") in driver.calls


def test_a_listing_page_follows_the_external_apply_link_once() -> None:
    listing, form = [make_fields()[0]], make_fields()
    driver = FakeDriver([listing, form], apply_link=True)
    recorder = Recorder()
    plan = run_session(driver, "https://board.example/job", builder(None), recorder.io())  # type: ignore[arg-type]
    assert [c[0] for c in driver.calls].count("follow_external_apply_link") == 1
    assert len(plan.fields) == len(form)
    assert any("Apply link" in line for line in recorder.said)


def test_no_apply_link_means_no_follow_and_a_warning() -> None:
    driver = FakeDriver([[]], apply_link=False)
    plan = run_session(driver, "u", builder(None), Recorder().io())  # type: ignore[arg-type]
    assert [c[0] for c in driver.calls].count("follow_external_apply_link") == 1
    assert any("No form fields" in w for w in plan.warnings)


def test_login_wall_pauses_for_the_human_then_reads_again() -> None:
    driver = FakeDriver([[], make_fields()], obstacles=[Obstacle.LOGIN, None], apply_link=False)
    recorder = Recorder()
    plan = run_session(driver, "u", builder(None), recorder.io())  # type: ignore[arg-type]
    assert len(recorder.paused) == 1 and "log in yourself" in recorder.paused[0].lower()
    assert len(plan.fields) == len(make_fields())
    assert driver.methods().isdisjoint({"login", "click", "submit"})


def test_captcha_is_announced_never_touched() -> None:
    driver = FakeDriver([make_fields()], obstacles=[Obstacle.CAPTCHA])
    recorder = Recorder()
    run_session(driver, "u", builder(None), recorder.io())  # type: ignore[arg-type]
    assert recorder.paused == []  # the form is readable, so no pause: just a heads-up
    assert any("CAPTCHA" in line and "yourself" in line for line in recorder.said)


def test_a_blocking_captcha_waits_for_the_human_a_limited_number_of_times() -> None:
    driver = FakeDriver([[]], obstacles=[Obstacle.CAPTCHA] * 10)
    recorder = Recorder()
    run_session(driver, "u", builder(None), recorder.io())  # type: ignore[arg-type]
    assert 1 <= len(recorder.paused) <= 3
