"""answers.yaml: the model, loading errors, the example, and the private-file guards."""

from __future__ import annotations

from pathlib import Path

import pytest

from job_scout.apply.answers import Answers, is_example_answers, load_answers
from job_scout.interfaces import ApplyError

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = REPO_ROOT / "profiles" / "_example" / "answers.yaml"


def test_example_answers_load_and_are_fictional(example_answers: Answers) -> None:
    assert example_answers.email.endswith("@example.com")
    assert example_answers.phone == ""  # no real phone number in the repository
    assert example_answers.given_name == "Samira" and example_answers.family_name == "El Idrissi"
    assert set(example_answers.work_authorisation) == {"MA", "FR"}
    assert example_answers.needs_visa_sponsorship is True


def test_explicit_names_win_over_the_split() -> None:
    answers = Answers(full_name="A B C", email="a@example.com", first_name="Zed", last_name="Q")
    assert (answers.given_name, answers.family_name) == ("Zed", "Q")
    assert Answers(full_name="Mono", email="a@example.com").family_name == ""


def test_work_authorisation_keys_are_upper_cased(tmp_path: Path) -> None:
    path = tmp_path / "answers.yaml"
    path.write_text(
        "full_name: A B\nemail: a@example.com\nwork_authorisation:\n  fr: {authorised: true}\n"
    )
    assert "FR" in load_answers(path).work_authorisation


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("full_name: A\nemail: a@example.com\nsurprise: 1\n", "surprise"),
        ("email: a@example.com\n", "full_name"),
        ("just a string\n", "settings"),
        ("full_name: [unclosed\n", "not valid YAML"),
        ("full_name: A\nemail: a@example.com\nneeds_visa_sponsorship: maybe\n", "needs_visa"),
    ],
)
def test_bad_files_give_a_clear_error(tmp_path: Path, text: str, needle: str) -> None:
    path = tmp_path / "answers.yaml"
    path.write_text(text)
    with pytest.raises(ApplyError, match=needle) as caught:
        load_answers(path)
    assert caught.value.hint is not None and "answers.yaml" in caught.value.hint


def test_missing_file_points_to_the_example(tmp_path: Path) -> None:
    with pytest.raises(ApplyError, match="not found") as caught:
        load_answers(tmp_path / "answers.yaml")
    assert caught.value.hint is not None and "_example" in caught.value.hint


def test_is_example_answers(tmp_path: Path) -> None:
    copy = tmp_path / "answers.yaml"
    copy.write_text(EXAMPLE.read_text(encoding="utf-8").replace("# ---", "#  ---"))
    assert is_example_answers(copy, EXAMPLE)  # comments do not count
    copy.write_text(EXAMPLE.read_text(encoding="utf-8").replace("Samira", "Pat"))
    assert not is_example_answers(copy, EXAMPLE)
    assert not is_example_answers(tmp_path / "missing.yaml", EXAMPLE)
    assert not is_example_answers(EXAMPLE, EXAMPLE)
