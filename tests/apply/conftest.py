"""Shared fixtures for the apply tests."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from job_scout.apply.answers import Answers, load_answers
from job_scout.apply.models import FieldKind, FormField

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "apply"


@pytest.fixture
def example_answers() -> Answers:
    return load_answers(REPO_ROOT / "profiles" / "_example" / "answers.yaml")


@pytest.fixture
def bare_answers() -> Answers:
    """Only the two required facts: nothing legal or sensitive is known."""
    return Answers(full_name="Pat Example", email="pat@example.com")


@pytest.fixture
def recorded_fields() -> Callable[[str], list[FormField]]:
    """The field list recorded from ``tests/fixtures/apply/<name>.html``."""

    def load(name: str) -> list[FormField]:
        raw = json.loads((FIXTURES / f"{name}.fields.json").read_text(encoding="utf-8"))
        return [
            FormField(
                key=item["key"],
                label=item["label"],
                kind=FieldKind(item["kind"]),
                name=item["name"],
                options=tuple(item["options"]),
                required=item["required"],
                placeholder=item["placeholder"],
            )
            for item in raw
        ]

    return load
