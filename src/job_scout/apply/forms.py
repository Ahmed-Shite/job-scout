"""Typical fields of each hiring system, used for a preview when no browser is opened."""

from __future__ import annotations

from job_scout.apply.detect import HiringSystem
from job_scout.apply.models import FieldKind, FormField


def _f(label: str, kind: FieldKind = FieldKind.TEXT, *, required: bool = False) -> FormField:
    return FormField(key=f"preview:{label}", label=label, kind=kind, required=required)


_YESNO = ("Yes", "No")


def _choice(label: str) -> FormField:
    return FormField(
        key=f"preview:{label}",
        label=label,
        kind=FieldKind.SELECT,
        options=_YESNO,
        required=True,
    )


_COMMON = [
    _f("Email", FieldKind.EMAIL, required=True),
    _f("Phone", FieldKind.TEL),
    _f("Resume/CV", FieldKind.FILE, required=True),
]
_PREVIEW: dict[HiringSystem, list[FormField]] = {
    HiringSystem.GREENHOUSE: [
        _f("First Name", required=True),
        _f("Last Name", required=True),
        *_COMMON,
        _f("Cover Letter", FieldKind.FILE),
        _f("LinkedIn Profile", FieldKind.URL),
        _f("Website", FieldKind.URL),
        _choice("Are you legally authorized to work in the country of this job?"),
        _choice("Will you now or in the future require sponsorship?"),
        _f("Why do you want to work here?", FieldKind.TEXTAREA),
    ],
    HiringSystem.LEVER: [
        _f("Full name", required=True),
        *_COMMON,
        _f("Current location"),
        _f("LinkedIn URL", FieldKind.URL),
        _f("GitHub URL", FieldKind.URL),
        _f("Portfolio URL", FieldKind.URL),
        _f("Additional information", FieldKind.TEXTAREA),
    ],
    HiringSystem.ASHBY: [
        _f("Name", required=True),
        *_COMMON,
        _f("LinkedIn", FieldKind.URL),
        _f("Why do you want to work here?", FieldKind.TEXTAREA),
    ],
    HiringSystem.WORKABLE: [
        _f("First name", required=True),
        _f("Last name", required=True),
        *_COMMON,
        _f("City"),
        _f("Cover letter", FieldKind.TEXTAREA),
        _f("Why do you want to work here?", FieldKind.TEXTAREA),
    ],
    HiringSystem.GENERIC: [_f("Full name", required=True), *_COMMON],
}


def expected_fields(system: HiringSystem) -> list[FormField]:
    """Fields such a form usually has (the real form may differ)."""
    return list(_PREVIEW[system])
