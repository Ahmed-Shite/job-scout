"""Text versions of an application plan: terminal lines and ``application_plan.md``."""

from __future__ import annotations

from job_scout.apply.models import ApplicationPlan, FieldPlan, Origin
from job_scout.interfaces import Job
from job_scout.tailor_guard import GuardFinding

_PREVIEW_CHARS = 60
_REVIEW_MARK = "AI draft - review"


def _short(text: str, limit: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _value_text(plan: FieldPlan, limit: int | None) -> str:
    if plan.file is not None:
        return f"upload {plan.file.name}"
    text = plan.value if limit is None else _short(plan.value, limit)
    return f"{text}  [{_REVIEW_MARK}]" if plan.origin is Origin.AI_DRAFT else text


def _label(plan: FieldPlan) -> str:
    label = _short((plan.field.label or plan.field.name or "(no label)").rstrip(" *"), 55)
    return f"{label}{' *' if plan.field.required else ''}"


def terminal_lines(plan: ApplicationPlan) -> list[str]:
    """The plan as short terminal lines (long values are truncated)."""
    source = (
        "typical fields (the real form is read in the browser)"
        if plan.preview_only
        else ("fields read from the form")
    )
    lines = [f"Hiring system: {plan.system.value}. Plan from {source}.", ""]
    lines.append(f"Will fill ({len(plan.to_fill)}):")
    lines += [f"  {_label(p)}  ->  {_value_text(p, _PREVIEW_CHARS)}" for p in plan.to_fill]
    lines.append(f"Left for you ({len(plan.for_human)}):")
    lines += [f"  {_label(p)}  ({p.reason})" for p in plan.for_human]
    lines += [f"Warning: {w}" for w in plan.warnings]
    return lines


def plan_markdown(plan: ApplicationPlan, job: Job, findings: list[GuardFinding]) -> str:
    """``application_plan.md``: the full plan, with complete values."""
    lines = [
        f"# Application plan: {job.title} at {job.company}",
        "",
        f"- Application page: {plan.apply_url}",
        f"- Hiring system: {plan.system.value}",
        "- The assistant fills the form; you review it and press the final button yourself.",
    ]
    if plan.preview_only:
        lines.append(
            "- This is a preview from typical fields. The real form is read in the browser."
        )
    lines += ["", "## Will fill", ""]
    lines += [f"- **{_label(p)}**: {_value_text(p, None)}" for p in plan.to_fill] or ["- nothing"]
    lines += ["", "## Left for you", ""]
    lines += [f"- **{_label(p)}**: {p.reason}" for p in plan.for_human] or ["- nothing"]
    lines += ["", "## Warnings", ""]
    warnings = [*plan.warnings]
    if findings:
        warnings.append(
            f"{len(findings)} item(s) in the tailored CV were not found in your CV (see notes.md)."
        )
    lines += [f"- {w}" for w in warnings] or ["- none"]
    return "\n".join(lines) + "\n"
