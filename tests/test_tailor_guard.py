"""The deterministic "nothing invented" check."""

from __future__ import annotations

from pathlib import Path

import pytest

from job_scout.tailor_guard import check_tailored_cv

CV = (Path(__file__).resolve().parent.parent / "profiles" / "_example" / "cv.md").read_text(
    encoding="utf-8"
)


def _kinds(tailored: str) -> set[tuple[str, str]]:
    return {(f.kind, f.text) for f in check_tailored_cv(CV, tailored)}


def test_the_original_cv_passes_unchanged() -> None:
    assert check_tailored_cv(CV, CV) == []


def test_a_reordered_and_reworded_cv_passes() -> None:
    reordered = (
        "# Samira El Idrissi\n\nBackend software engineer\n\n## Skills\n\n"
        "- **Backend:** FastAPI\n\n"
        "## Experience\n\n**Backend Engineer, Kasbah Payments (fictional), Casablanca** "
        "(2023 to today)\n\n- Own a FastAPI payouts service built with Python.\n"
    )
    assert _kinds(reordered) == set()


def test_an_invented_employer_is_caught() -> None:
    changed = CV.replace("Kasbah Payments", "Globex Corp")
    assert ("organisation", "Globex Corp") in _kinds(changed)


def test_an_invented_university_is_caught_by_its_suffix() -> None:
    changed = CV + "\nStudied at Harvard University.\n"
    assert ("organisation", "Harvard University") in _kinds(changed)


def test_an_invented_year_is_caught_but_a_known_year_is_not() -> None:
    changed = CV.replace("(2021 to 2023)", "(2018 to 2023)")
    found = _kinds(changed)
    assert ("year", "2018") in found
    assert ("year", "2023") not in found


@pytest.mark.parametrize(
    ("addition", "expected"),
    [
        ("mail me: samira@gmail.com", ("email", "samira@gmail.com")),
        ("call +33 6 12 34 56 78", ("phone", "+33 6 12 34 56 78")),
        ("https://linkedin.com/in/samira-x", ("url", "https://linkedin.com/in/samira-x")),
        ("see www.samira-portfolio.dev/work", ("url", "www.samira-portfolio.dev/work")),
    ],
)
def test_invented_contact_details_are_caught(addition: str, expected: tuple[str, str]) -> None:
    assert expected in _kinds(CV + f"\n{addition}\n")


def test_contact_details_from_the_cv_pass_in_other_spellings() -> None:
    assert _kinds("samira.elidrissi@example.com | https://example.com/samira/") == set()


def test_year_ranges_and_small_numbers_are_not_phone_numbers() -> None:
    assert not [
        f
        for f in check_tailored_cv(CV, CV + "\n2021 - 2023, 2 million calls\n")
        if f.kind == "phone"
    ]


def test_accents_and_case_do_not_matter() -> None:
    original = "**Ingénieur, Société Générale Banque**"
    assert check_tailored_cv(original, "**Ingenieur, SOCIETE GENERALE BANQUE**") == []
