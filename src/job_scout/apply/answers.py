"""``profiles/<name>/answers.yaml``: the private facts used to fill application forms.

The file stays on this computer (it is never committed and never sent to the AI as a
whole). Legal and sensitive answers come only from here; the assistant never guesses.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from job_scout.interfaces import ApplyError

EXAMPLE_HINT = "Copy profiles/_example/answers.yaml to your profile folder and fill it in."


class WorkAuthorisation(BaseModel):
    """Whether you may work in one country or region, and an optional sentence about it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    authorised: bool
    note: str = ""


class QAPair(BaseModel):
    """A question that comes up often and the answer you want to give."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=3)
    answer: str


class Answers(BaseModel):
    """Everything the assistant may type into a form on your behalf."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str = Field(min_length=1)
    email: str = Field(min_length=3)
    first_name: str = ""  # optional; derived from full_name when empty
    last_name: str = ""
    phone: str = ""
    city: str = ""
    country: str = ""  # country name as a form lists it, for example "Morocco"
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    work_authorisation: dict[str, WorkAuthorisation] = Field(default_factory=dict)
    needs_visa_sponsorship: bool | None = None  # None = not answered: never guessed
    notice_period: str = ""
    salary_expectation: str = ""  # empty = never answered by the assistant
    pronouns: str = ""
    extra_qa: list[QAPair] = Field(default_factory=list)

    @field_validator("work_authorisation")
    @classmethod
    def _upper_keys(cls, value: dict[str, WorkAuthorisation]) -> dict[str, WorkAuthorisation]:
        return {key.strip().upper(): item for key, item in value.items()}

    @property
    def given_name(self) -> str:
        """First name: the explicit one, else the first word of ``full_name``."""
        return self.first_name or self.full_name.split(maxsplit=1)[0]

    @property
    def family_name(self) -> str:
        """Last name: the explicit one, else everything after the first word."""
        if self.last_name:
            return self.last_name
        parts = self.full_name.split(maxsplit=1)
        return parts[1] if len(parts) > 1 else ""


def _read_mapping(path: Path) -> dict[str, object]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ApplyError(f"{path.name} is not valid YAML: {exc}", hint=EXAMPLE_HINT) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ApplyError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ApplyError(f"{path.name} must contain settings (key: value).", hint=EXAMPLE_HINT)
    return data


def load_answers(path: Path) -> Answers:
    """Read and validate ``answers.yaml``; errors name the file and the bad field."""
    if not path.is_file():
        raise ApplyError(f"answers.yaml not found at {path}.", hint=EXAMPLE_HINT)
    try:
        return Answers.model_validate(_read_mapping(path))
    except ValidationError as exc:
        fields = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '(file)'}: {e['msg']}" for e in exc.errors()
        )
        raise ApplyError(f"{path.name} has problems: {fields}", hint=EXAMPLE_HINT) from exc


def is_example_answers(path: Path, example_path: Path) -> bool:
    """True when ``path`` holds exactly the example's values (comments do not count)."""
    if not path.is_file() or not example_path.is_file() or path.resolve() == example_path.resolve():
        return False
    try:
        return _read_mapping(path) == _read_mapping(example_path)
    except ApplyError:
        return False
