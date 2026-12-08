"""Field planning (pure logic) against recorded field lists of fixture forms."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from job_scout.apply.answers import Answers, QAPair, WorkAuthorisation
from job_scout.apply.detect import HiringSystem
from job_scout.apply.fill import PlanContext, normalise, plan_application, plan_field
from job_scout.apply.models import (
    Action,
    ApplicationPlan,
    FieldKind,
    FieldPlan,
    FormField,
    Origin,
)

CV_PDF, LETTER_PDF = Path("/t/cv.pdf"), Path("/t/cover_letter.pdf")
Loader = Callable[[str], list[FormField]]


def _ctx(**changes: object) -> PlanContext:
    base: dict[str, object] = {
        "cv_pdf": CV_PDF,
        "cover_letter_pdf": LETTER_PDF,
        "cover_letter_text": "Dear team, ...",
        "job_country": "FR",
        "draft": lambda field: f"DRAFT for {field.label}",
    }
    return PlanContext(**{**base, **changes})  # type: ignore[arg-type]


def _plan(system: HiringSystem, load: Loader, answers: Answers, **ctx: object) -> ApplicationPlan:
    return plan_application(
        system, "https://x.test/apply", load(system.value), answers, _ctx(**ctx)
    )


def _by_label(plan: ApplicationPlan, start: str) -> FieldPlan:
    matches = [p for p in plan.fields if p.field.label.startswith(start)]
    assert len(matches) == 1, f"{start!r}: {[p.field.label for p in plan.fields]}"
    return matches[0]


def _field(label: str, kind: FieldKind = FieldKind.TEXT, *options: str) -> FormField:
    return FormField(key=label, label=label, kind=kind, options=tuple(options))


# ------------------------------------------------------------------ the five systems


def test_greenhouse(recorded_fields: Loader, example_answers: Answers) -> None:
    plan = _plan(HiringSystem.GREENHOUSE, recorded_fields, example_answers)
    assert (_by_label(plan, "First Name").value, _by_label(plan, "Last Name").value) == (
        "Samira",
        "El Idrissi",
    )
    assert _by_label(plan, "Email").value == "samira.elidrissi@example.com"
    assert _by_label(plan, "Resume/CV").file == CV_PDF
    assert _by_label(plan, "Cover Letter").file == LETTER_PDF
    assert _by_label(plan, "LinkedIn").value.endswith("example-samira")
    assert _by_label(plan, "Website").value == "https://example.com/samira"
    auth = _by_label(plan, "Are you legally authorized to work in France")
    assert (auth.action, auth.value) == (Action.SELECT, "No")  # from answers.yaml (FR: false)
    assert _by_label(plan, "Will you now or in the future require sponsorship").value == "Yes"
    why = _by_label(plan, "Why do you want to work")
    assert why.ai_draft and why.value.startswith("DRAFT for Why do you want")
    assert _by_label(plan, "Phone").action is Action.LEAVE  # the example has no phone number
    for sensitive in ("Gender", "Disability status"):
        assert _by_label(plan, sensitive).action is Action.LEAVE
    assert "agree" in _by_label(plan, "I agree").reason.lower()
    assert _by_label(plan, "How did you hear").action is Action.LEAVE


def test_lever(recorded_fields: Loader, example_answers: Answers) -> None:
    plan = _plan(HiringSystem.LEVER, recorded_fields, example_answers)
    assert _by_label(plan, "Full name").value == "Samira El Idrissi"
    assert _by_label(plan, "Current location").value == "Casablanca, Morocco"
    assert _by_label(plan, "GitHub").value.startswith("https://github.com/")
    assert _by_label(plan, "Portfolio").value == "https://example.com/samira"
    assert _by_label(plan, "Current company").action is Action.LEAVE
    assert _by_label(plan, "Pronouns").action is Action.LEAVE
    relocate = _by_label(plan, "Are you willing to relocate")
    assert (relocate.action, relocate.value) == (Action.SELECT, "Yes")  # from extra_qa


def test_ashby(recorded_fields: Loader, example_answers: Answers) -> None:
    plan = _plan(HiringSystem.ASHBY, recorded_fields, example_answers)
    assert _by_label(plan, "Name").value == "Samira El Idrissi"
    assert _by_label(plan, "Resume").file == CV_PDF
    salary = _by_label(plan, "What are your salary")
    assert salary.action is Action.LEAVE and "salary_expectation" in salary.reason
    assert _by_label(plan, "Are you open to working remotely").value == "Yes"
    assert _by_label(plan, "Why do you want to join").origin is Origin.AI_DRAFT


def test_workable(recorded_fields: Loader, example_answers: Answers) -> None:
    plan = _plan(HiringSystem.WORKABLE, recorded_fields, example_answers)
    assert _by_label(plan, "Address").value == "Casablanca, Morocco"
    assert _by_label(plan, "What is your notice period").value == "1 month"
    right = _by_label(plan, "Do you have the right to work in Morocco")
    assert (right.action, right.value) == (Action.SELECT, "Yes")
    letter = _by_label(plan, "Cover letter")
    assert letter.value == "Dear team, ..." and letter.ai_draft
    assert _by_label(plan, "Date of birth").action is Action.LEAVE


def test_generic_french_form(recorded_fields: Loader, example_answers: Answers) -> None:
    plan = _plan(HiringSystem.GENERIC, recorded_fields, example_answers)
    assert _by_label(plan, "Nom").value == "El Idrissi"
    assert _by_label(plan, "Prénom").value == "Samira"
    assert _by_label(plan, "Adresse e-mail").value == "samira.elidrissi@example.com"
    assert _by_label(plan, "Ville").value == "Casablanca"
    assert _by_label(plan, "Pays").value == "Morocco"
    assert _by_label(plan, "CV").file == CV_PDF
    assert _by_label(plan, "Lettre de motivation").file == LETTER_PDF
    assert _by_label(plan, "Préavis").value == "1 month"
    auth = _by_label(plan, "Etes-vous autorisé")
    assert (auth.action, auth.value) == (Action.SELECT, "Non")
    assert _by_label(plan, "Avez-vous un casier").action is Action.LEAVE
    assert _by_label(plan, "J'accepte").action is Action.LEAVE
    assert _by_label(plan, "Pourquoi souhaitez-vous").ai_draft


# ------------------------------------------------------------------ never guess


@pytest.mark.parametrize(
    "label",
    [
        "Gender",
        "What is your gender identity?",
        "Race/Ethnicity",
        "Do you have a disability?",
        "Veteran status",
        "Have you ever been convicted of a criminal offence?",
        "Sexual orientation",
        "Religion",
        "Date of birth",
        "Nationality",
        "Casier judiciaire",
        "Situation de handicap",
        "Orientation sexuelle",
        "Social security number",
    ],
)
def test_sensitive_questions_are_never_answered_without_answers_yaml(
    bare_answers: Answers, label: str
) -> None:
    for kind in (FieldKind.TEXT, FieldKind.TEXTAREA):
        plan = plan_field(_field(label, kind), bare_answers, _ctx())
        assert plan.action is Action.LEAVE and plan.value == ""
    choice = plan_field(_field(label, FieldKind.SELECT, "Yes", "No"), bare_answers, _ctx())
    assert choice.action is Action.LEAVE


@pytest.mark.parametrize(
    "label",
    [
        "Are you legally authorized to work in France?",
        "Do you have the right to work in the EU?",
        "Will you require visa sponsorship?",
        "What are your salary expectations?",
        "Autorisé à travailler en France ?",
        "Pretentions salariales",
    ],
)
def test_legal_questions_stay_empty_when_answers_yaml_is_silent(
    bare_answers: Answers, label: str
) -> None:
    plan = plan_field(_field(label, FieldKind.SELECT, "Yes", "No"), bare_answers, _ctx())
    assert plan.action is Action.LEAVE and plan.value == ""
    assert "answers.yaml" in plan.reason or "set" in plan.reason


def test_sensitive_question_is_answered_when_listed_in_extra_qa(bare_answers: Answers) -> None:
    answers = bare_answers.model_copy(
        update={"extra_qa": [QAPair(question="Veteran status", answer="I am not a veteran")]}
    )
    plan = plan_field(_field("Veteran status", FieldKind.TEXT), answers, _ctx())
    assert (plan.action, plan.value) == (Action.FILL, "I am not a veteran")


def test_work_authorisation_needs_the_named_place(example_answers: Answers) -> None:
    question = _field("Are you legally authorized to work in Japan?", FieldKind.SELECT, "Yes", "No")
    assert plan_field(question, example_answers, _ctx(job_country=None)).action is Action.LEAVE
    unnamed = _field(
        "Are you legally authorized to work in this country?", FieldKind.SELECT, "Yes", "No"
    )
    assert plan_field(unnamed, example_answers, _ctx(job_country=None)).action is Action.LEAVE
    assert plan_field(unnamed, example_answers, _ctx(job_country="MA")).value == "Yes"


@pytest.mark.parametrize(
    "label",
    [
        "Do you require a work permit to work in France?",
        "Are you able to work in France without sponsorship?",
        "Are you authorized to work in the US and do you require sponsorship?",
        "Will you NOT require sponsorship?",
    ],
)
def test_easily_inverted_legal_wording_is_left_to_the_human(
    example_answers: Answers, label: str
) -> None:
    plan = plan_field(_field(label, FieldKind.SELECT, "Yes", "No"), example_answers, _ctx())
    assert plan.action is Action.LEAVE


def test_salary_is_filled_only_when_set(bare_answers: Answers) -> None:
    question = _field("Salary expectations")
    assert plan_field(question, bare_answers, _ctx()).action is Action.LEAVE
    with_salary = bare_answers.model_copy(update={"salary_expectation": "EUR 55,000"})
    assert plan_field(question, with_salary, _ctx()).value == "EUR 55,000"


def test_sponsorship_true_and_false(bare_answers: Answers) -> None:
    question = _field("Will you require sponsorship?", FieldKind.RADIO, "Yes", "No")
    for flag, expected in ((True, "Yes"), (False, "No")):
        answers = bare_answers.model_copy(update={"needs_visa_sponsorship": flag})
        assert plan_field(question, answers, _ctx()).value == expected


def test_work_authorisation_note_goes_into_a_text_area(bare_answers: Answers) -> None:
    answers = bare_answers.model_copy(
        update={"work_authorisation": {"FR": WorkAuthorisation(authorised=True, note="Citizen")}}
    )
    plan = plan_field(
        _field("Are you authorised to work in France?", FieldKind.TEXTAREA), answers, _ctx()
    )
    assert plan.value == "Citizen"


# ------------------------------------------------------------------ other behaviour


def test_free_text_without_ai_or_with_a_declined_draft_is_left(bare_answers: Answers) -> None:
    question = _field("Why do you want to work here?", FieldKind.TEXTAREA)
    assert plan_field(question, bare_answers, _ctx(draft=None)).action is Action.LEAVE
    declined = plan_field(question, bare_answers, _ctx(draft=lambda _f: None))
    assert declined.action is Action.LEAVE


def test_missing_files_are_reported(example_answers: Answers) -> None:
    resume = _field("Resume", FieldKind.FILE)
    plan = plan_field(resume, example_answers, _ctx(cv_pdf=None))
    assert plan.action is Action.LEAVE and "cv.html" in plan.reason
    letter = _field("Cover letter", FieldKind.FILE)
    assert plan_field(letter, example_answers, _ctx(cover_letter_pdf=None)).action is Action.LEAVE
    other = _field("Portfolio PDF", FieldKind.FILE)
    assert plan_field(other, example_answers, _ctx()).action is Action.LEAVE


def test_custom_dropdowns_checkboxes_and_missing_options_are_left(example_answers: Answers) -> None:
    combo = FormField(key="k", label="Country", kind=FieldKind.COMBOBOX)
    assert plan_field(combo, example_answers, _ctx()).action is Action.LEAVE
    no_match = _field("Country", FieldKind.SELECT, "France", "Spain")
    assert "No option" in plan_field(no_match, example_answers, _ctx()).reason
    box = _field("Remote work", FieldKind.CHECKBOX)
    assert plan_field(box, example_answers, _ctx()).action is Action.LEAVE


def test_an_extra_qa_yes_ticks_a_checkbox(bare_answers: Answers) -> None:
    answers = bare_answers.model_copy(
        update={"extra_qa": [QAPair(question="Open to relocation", answer="Yes")]}
    )
    plan = plan_field(_field("Open to relocation", FieldKind.CHECKBOX), answers, _ctx())
    assert plan.action is Action.CHECK


def test_label_falls_back_to_name_and_placeholder(example_answers: Answers) -> None:
    unlabeled = FormField(key="k", label="", kind=FieldKind.EMAIL, name="applicant[email]")
    assert plan_field(unlabeled, example_answers, _ctx()).value.endswith("@example.com")


def test_a_company_name_field_does_not_get_your_name(example_answers: Answers) -> None:
    assert (
        plan_field(_field("Current company name"), example_answers, _ctx()).action is Action.LEAVE
    )
    assert plan_field(_field("Email address"), example_answers, _ctx()).value.startswith("samira")


def test_normalise() -> None:
    assert normalise("  Prénom * (obligatoire) ") == "prenom obligatoire"
