"""Decide what goes into each form field (pure logic, no browser).

Labels are matched in English and French. Legal and sensitive questions (work
authorisation, visa sponsorship, salary, gender, disability, ...) are answered only from
``answers.yaml``; when it has no answer the field is left empty for the human. Free-text
questions get an AI draft (marked for review) through an injected callback.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from job_scout.apply.answers import Answers
from job_scout.apply.detect import HiringSystem
from job_scout.apply.models import (
    Action,
    ApplicationPlan,
    FieldKind,
    FieldPlan,
    FormField,
    Origin,
)
from job_scout.normalize import infer_country

DraftFn = Callable[[FormField], str | None]

_YES = ("yes", "oui", "true")
_NO = ("no", "non", "false")
_QA_MATCH_RATIO = 0.8
_MIN_CONTAINED_CHARS = 12
_MIN_QUESTION_WORDS = 3


@dataclass(frozen=True)
class PlanContext:
    """Files and helpers the planner may use."""

    cv_pdf: Path | None = None
    cover_letter_pdf: Path | None = None
    cover_letter_text: str = ""
    job_country: str | None = None  # ISO code of the job's country, if known
    draft: DraftFn | None = None


def normalise(text: str) -> str:
    """Lower-case, accent-free text with punctuation turned into single spaces."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain.casefold()).split())


def _rx(*words: str) -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b")


_SENSITIVE = _rx(
    r"gender",
    r"sex",
    r"race",
    r"racial",
    r"ethnic\w*",
    r"origine ethnique",
    r"hispanic",
    r"latino",
    r"disabilit\w*",
    r"disabled",
    r"handicap\w*",
    r"veteran\w*",
    r"military",
    r"criminal",
    r"conviction\w*",
    r"felony",
    r"casier judiciaire",
    r"sexual orientation",
    r"orientation sexuelle",
    r"lgbt\w*",
    r"religio\w*",
    r"date of birth",
    r"birth\w*",
    r"naissance",
    r"marital",
    r"etat civil",
    r"nationalit\w*",
    r"citizenship",
    r"citoyennete",
    r"social security",
    r"securite sociale",
    r"passport",
    r"passeport",
    r"national id",
    r"identity (?:card|number)",
    r"ssn",
    r"age",
)
_CONSENT = _rx(
    r"i agree",
    r"i accept",
    r"i consent",
    r"consent",
    r"privacy",
    r"gdpr",
    r"rgpd",
    r"terms",
    r"conditions",
    r"j accepte",
    r"j ai lu",
    r"consentement",
    r"confidentialite",
    r"data processing",
    r"talent pool",
)
_NEGATED_SPONSOR = _rx(r"without", r"sans", r"not", r"no need", r"pas besoin", r"n a pas")
_AMBIGUOUS_AUTH = _rx(
    r"require\w*", r"need\w*", r"without", r"sans", r"not", r"besoin", r"necessit\w*"
)
_PRONOUNS = _rx(r"pronouns?", r"pronoms?")
_SPONSORSHIP = _rx(r"sponsor\w*", r"visa", r"parrainage")
_WORK_AUTH = re.compile(
    r"\b(?:authori[sz]ed to work|authori[sz]ation to work|work authori[sz]ation|"
    r"legally (?:entitled|allowed|eligible|authori[sz]ed)|right to work|eligible to work|"
    r"work permit|permis de travail|autori[sz]e a travailler|droit de travailler|"
    r"autorisation de travail|autorise a travailler)\b"
)
_SALARY = _rx(
    r"salary",
    r"salaries",
    r"compensation",
    r"remuneration",
    r"pay expectations?",
    r"expected pay",
    r"pretentions?",
    r"salaire",
    r"expected earnings",
)
_NOTICE = _rx(
    r"notice period",
    r"preavis",
    r"available to start",
    r"start date",
    r"availability",
    r"disponibilite",
    r"date de disponibilite",
    r"earliest start",
)
_FIRST = _rx(r"first name", r"given name", r"prenom", r"preferred name", r"forename")
_LAST = re.compile(r"\b(?:last name|family name|surname|nom de famille)\b|^nom$")
_FULL = re.compile(
    r"\b(?:full name|your name|legal name|nom complet|nom et prenom|nom prenom)\b"
    r"|^(?:candidate |applicant )?name$"
)
_EMAIL = _rx(r"e ?mail", r"courriel", r"adresse mail")
_PHONE = _rx(r"phone", r"mobile", r"telephone", r"tel", r"portable", r"numero de tel\w*", r"gsm")
_COUNTRY = _rx(r"country", r"pays")
_CITY = _rx(r"city", r"ville", r"town")
_LOCATION = _rx(
    r"location",
    r"based",
    r"where do you live",
    r"residence",
    r"localisation",
    r"lieu de residence",
    r"adresse",
    r"address",
)
_LINKEDIN = _rx(r"linkedin")
_GITHUB = _rx(r"github")
_PORTFOLIO = _rx(
    r"portfolio",
    r"website",
    r"web site",
    r"site web",
    r"personal (?:site|page)",
    r"site personnel",
    r"blog",
    r"other links?",
)
_RESUME = _rx(r"resume", r"cv", r"curriculum(?: vitae)?")
_COVER = _rx(r"cover letter", r"lettre de motivation", r"motivation letter")
_NOT_A_CV_QUESTION = _rx(
    r"hear about",
    r"heard about",
    r"find out about",
    r"referr?ed",
    r"referral",
    r"connu l offre",
    r"comment avez vous connu",
)
_QUESTION_START = re.compile(
    r"^(?:why|what|how|describe|tell|explain|share|please|pourquoi|comment|decrivez|parlez|"
    r"expliquez|qu|quel|quelle|racontez)\b"
)

_INVERTIBLE = "Legal question worded in a way that is easy to invert: answer it yourself."
_EU_ALIASES = {"eu", "european union", "europe", "eea", "union europeenne"}
_UK_ALIASES = {"uk", "united kingdom", "great britain"}


def _text_of(field: FormField) -> str:
    return normalise(field.label) or normalise(field.name) or normalise(field.placeholder)


# --------------------------------------------------------------------------- choices


def _pick_option(options: tuple[str, ...], wanted: tuple[str, ...]) -> str | None:
    """The option matching any wanted text: exact first, then starts-with, then contains."""
    cleaned = [(option, normalise(option)) for option in options]
    for test in (
        lambda o, w: o == w,
        lambda o, w: o.startswith(w),
        lambda o, w: w.startswith(o + " "),  # the answer "Yes, to France" picks the option "Yes"
        lambda o, w: w in o,
    ):
        for want in (normalise(w) for w in wanted if w):
            for option, norm in cleaned:
                if norm and test(norm, want):
                    return option
    return None


def _for_field(
    field: FormField, text: str, origin: Origin = Origin.ANSWERS, *, wanted: tuple[str, ...] = ()
) -> FieldPlan:
    """A plan that puts ``text`` into ``field`` (picking an option for choice fields)."""
    if field.kind is FieldKind.COMBOBOX:
        return _leave(field, "Custom dropdown: choose it yourself.")
    if field.kind in (FieldKind.SELECT, FieldKind.RADIO):
        choice = _pick_option(field.options, wanted or (text,))
        if choice is None:
            return _leave(field, f"No option in the list matches '{text}'.")
        return FieldPlan(field, Action.SELECT, choice, origin=origin)
    if field.kind is FieldKind.CHECKBOX:
        if normalise(text) in _YES:
            return FieldPlan(field, Action.CHECK, "yes", origin=origin)
        return _leave(field, "Checkbox: tick it yourself if it applies.")
    return FieldPlan(field, Action.FILL, text, origin=origin)


def _yes_no(field: FormField, flag: bool, note: str = "") -> FieldPlan:
    if field.kind in (FieldKind.SELECT, FieldKind.RADIO):
        return _for_field(field, "yes" if flag else "no", wanted=_YES if flag else _NO)
    return _for_field(field, note or ("Yes" if flag else "No"))


def _leave(field: FormField, reason: str) -> FieldPlan:
    return FieldPlan(field, Action.LEAVE, reason=reason)


# --------------------------------------------------------------------------- rules


def _plan_file(field: FormField, text: str, ctx: PlanContext) -> FieldPlan:
    if _COVER.search(text):
        if ctx.cover_letter_pdf is None:
            return _leave(field, "No cover letter PDF available (needs a real AI and a PDF).")
        return FieldPlan(field, Action.UPLOAD, file=ctx.cover_letter_pdf, origin=Origin.FILE)
    if _RESUME.search(text) or not text:
        if ctx.cv_pdf is None:
            return _leave(field, "No CV PDF available: print cv.html to PDF and attach it.")
        return FieldPlan(field, Action.UPLOAD, file=ctx.cv_pdf, origin=Origin.FILE)
    return _leave(field, "Other attachment: add it yourself if you need to.")


def _region_key(text: str, answers: Answers, ctx: PlanContext) -> str | None:
    """Which ``work_authorisation`` entry a question is about (named place, else the job's)."""
    if any(f" {alias} " in f" {text} " for alias in _EU_ALIASES):
        return "EU"
    if any(f" {alias} " in f" {text} " for alias in _UK_ALIASES):
        return "UK" if "UK" in answers.work_authorisation else "GB"
    return infer_country(text) or ctx.job_country


def _plan_work_auth(field: FormField, text: str, answers: Answers, ctx: PlanContext) -> FieldPlan:
    if _AMBIGUOUS_AUTH.search(text):
        return _leave(field, _INVERTIBLE)
    key = _region_key(text, answers, ctx)
    entry = answers.work_authorisation.get(key or "")
    if entry is None and key == "GB":
        entry = answers.work_authorisation.get("UK")
    if entry is None:
        where = f"for {key}" if key else "for this place (the question names none)"
        return _leave(field, f"Legal question: no work_authorisation {where} in answers.yaml.")
    return _yes_no(field, entry.authorised, entry.note if field.kind is FieldKind.TEXTAREA else "")


def _plan_legal(
    field: FormField, text: str, answers: Answers, ctx: PlanContext
) -> FieldPlan | None:
    """Sponsorship, work authorisation, salary and notice period; ``None`` if not one of them."""
    if _SPONSORSHIP.search(text) and _WORK_AUTH.search(text):
        return _leave(field, "Legal question that asks two things: answer it yourself.")
    if _SPONSORSHIP.search(text):
        if _NEGATED_SPONSOR.search(text):
            return _leave(field, _INVERTIBLE)
        if answers.needs_visa_sponsorship is None:
            return _leave(field, "Legal question: needs_visa_sponsorship is not set.")
        return _yes_no(field, answers.needs_visa_sponsorship)
    if _WORK_AUTH.search(text):
        return _plan_work_auth(field, text, answers, ctx)
    if _SALARY.search(text):
        if not answers.salary_expectation:
            return _leave(field, "Salary: salary_expectation is not set in answers.yaml.")
        return _for_field(field, answers.salary_expectation)
    if _NOTICE.search(text):
        if not answers.notice_period:
            return _leave(field, "notice_period is not set in answers.yaml.")
        return _for_field(field, answers.notice_period)
    return None


def _plan_identity(field: FormField, text: str, answers: Answers) -> FieldPlan | None:
    """Name, email, phone, place and links; ``None`` if the label is not one of them."""
    values: tuple[tuple[re.Pattern[str], str], ...] = (
        (_FIRST, answers.given_name),
        (_LAST, answers.family_name),
        (_FULL, answers.full_name),
        (_EMAIL, answers.email),
        (_PHONE, answers.phone),
        (_LINKEDIN, answers.linkedin_url),
        (_GITHUB, answers.github_url),
        (_PORTFOLIO, answers.portfolio_url),
        (_COUNTRY, answers.country),
        (_CITY, answers.city),
        (_LOCATION, ", ".join(p for p in (answers.city, answers.country) if p)),
    )
    for pattern, value in values:
        if pattern.search(text):
            if not value:
                return _leave(field, "Not set in answers.yaml.")
            return _for_field(field, value, wanted=(value,))
    return None


def _norm_question(text: str) -> str:
    return normalise(text).removeprefix("please ").strip()


def _extra_answer(text: str, answers: Answers) -> str | None:
    """The answer of the ``extra_qa`` pair whose question is (nearly) this label."""
    asked = _norm_question(text)
    for pair in answers.extra_qa:
        known = _norm_question(pair.question)
        close = SequenceMatcher(None, asked, known).ratio() >= _QA_MATCH_RATIO
        inside = min(len(asked), len(known)) >= _MIN_CONTAINED_CHARS and (
            asked in known or known in asked
        )
        if close or inside:
            return pair.answer
    return None


def _is_question(field: FormField, text: str) -> bool:
    """True for a free-text question worth an AI draft (not a short label like a city)."""
    if _NOT_A_CV_QUESTION.search(text):
        return False
    long_enough = len(text.split()) >= _MIN_QUESTION_WORDS
    asks = bool(_QUESTION_START.match(text) or field.label.strip().endswith("?"))
    if field.kind is FieldKind.TEXTAREA:
        return asks or long_enough
    return field.kind is FieldKind.TEXT and long_enough and asks


def _plan_free_text(field: FormField, ctx: PlanContext) -> FieldPlan:
    if ctx.draft is None:
        return _leave(field, "Free-text question: no AI is set up to draft an answer.")
    draft = ctx.draft(field)
    if not draft:
        return _leave(field, "Free-text question: write this one yourself.")
    return FieldPlan(field, Action.FILL, draft.strip(), origin=Origin.AI_DRAFT)


def plan_field(field: FormField, answers: Answers, ctx: PlanContext) -> FieldPlan:
    """The plan for one field. Order matters: files, consent, sensitive, legal, identity."""
    text = _text_of(field)
    if field.kind is FieldKind.FILE:
        return _plan_file(field, text, ctx)
    if _COVER.search(text) and field.kind is FieldKind.TEXTAREA and ctx.cover_letter_text:
        return FieldPlan(field, Action.FILL, ctx.cover_letter_text, origin=Origin.AI_DRAFT)
    if _CONSENT.search(text) and field.kind is FieldKind.CHECKBOX:
        return _leave(field, "Legal consent: tick it yourself if you agree.")
    if _PRONOUNS.search(text):
        if not answers.pronouns:
            return _leave(field, "pronouns is not set in answers.yaml.")
        return _for_field(field, answers.pronouns)
    if _SENSITIVE.search(text):
        saved = _extra_answer(text, answers)
        if saved is None:
            return _leave(field, "Sensitive question: only filled from answers.yaml (extra_qa).")
        return _for_field(field, saved)
    for step in (_plan_legal(field, text, answers, ctx), _plan_identity(field, text, answers)):
        if step is not None:
            return step
    saved = _extra_answer(text, answers)
    if saved is not None:
        return _for_field(field, saved)
    if _is_question(field, text):
        return _plan_free_text(field, ctx)
    return _leave(field, "No matching answer in answers.yaml.")


def plan_application(
    system: HiringSystem,
    apply_url: str,
    fields: list[FormField],
    answers: Answers,
    ctx: PlanContext,
    *,
    preview_only: bool = False,
) -> ApplicationPlan:
    """Plan every field of a form."""
    plan = ApplicationPlan(system, apply_url, preview_only=preview_only)
    plan.fields = [plan_field(field, answers, ctx) for field in fields]
    return plan
