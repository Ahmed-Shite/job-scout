"""Plain data shared by the apply modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from job_scout.apply.detect import HiringSystem


class FieldKind(StrEnum):
    """What kind of control a form field is."""

    TEXT = "text"
    EMAIL = "email"
    TEL = "tel"
    URL = "url"
    NUMBER = "number"
    TEXTAREA = "textarea"
    SELECT = "select"
    CHECKBOX = "checkbox"
    RADIO = "radio"
    FILE = "file"
    COMBOBOX = "combobox"  # a custom dropdown the assistant cannot drive: left to the human


class Action(StrEnum):
    """What the assistant does with a field."""

    FILL = "fill"
    SELECT = "select"
    CHECK = "check"
    UPLOAD = "upload"
    LEAVE = "leave"  # the human does this one


class Origin(StrEnum):
    """Where a planned value comes from."""

    ANSWERS = "answers.yaml"
    FILE = "tailored file"
    AI_DRAFT = "AI draft"


@dataclass(frozen=True)
class FormField:
    """One described form control. ``key`` lets the browser layer find it again."""

    key: str
    label: str
    kind: FieldKind
    name: str = ""
    options: tuple[str, ...] = ()
    required: bool = False
    placeholder: str = ""


@dataclass(frozen=True)
class FieldPlan:
    """What to do with one field."""

    field: FormField
    action: Action
    value: str = ""
    file: Path | None = None
    origin: Origin | None = None
    reason: str = ""  # why a field is left to the human

    @property
    def ai_draft(self) -> bool:
        """True when the value was written by the AI and needs the human's review."""
        return self.origin is Origin.AI_DRAFT


@dataclass
class ApplicationPlan:
    """Everything the assistant intends to do on one form."""

    system: HiringSystem
    apply_url: str
    fields: list[FieldPlan] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    preview_only: bool = False  # built from a typical field list, not from the real form

    @property
    def to_fill(self) -> list[FieldPlan]:
        """Plans the assistant carries out."""
        return [p for p in self.fields if p.action is not Action.LEAVE]

    @property
    def for_human(self) -> list[FieldPlan]:
        """Plans left to the human."""
        return [p for p in self.fields if p.action is Action.LEAVE]
