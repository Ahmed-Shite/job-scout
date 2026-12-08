"""Score JSON schema and response parser (WP3).

``parse_score_response`` turns a raw model answer into a validated
``ScoreResult``. Rules (ARCHITECTURE.md section 8):

* Markdown code fences, leading prose and trailing text are tolerated: the
  first complete top-level JSON object in the answer is used.
* ``score`` must be an integer 0-100 (digit strings and whole floats are
  coerced; booleans, fractions and out-of-range values are errors).
* ``score`` and ``fit_summary`` are required; the lists default to ``[]`` and
  ``seniority_match`` to ``"unclear"``. Unknown extra keys are ignored.
* List items must be strings; blank items and duplicates are dropped.

Errors raise ``ScoreParseError`` with a short reason that never echoes the
model output.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from job_scout.interfaces import ScoreParseError, ScoreResult, SeniorityMatch

SCORE_JSON_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "JobFitScore",
    "type": "object",
    "properties": {
        "score": {"type": "integer", "minimum": 0, "maximum": 100},
        "fit_summary": {"type": "string", "minLength": 1, "maxLength": 600},
        "matched_skills": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "missing_skills": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
        "red_flags": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
        "seniority_match": {"type": "string", "enum": [m.value for m in SeniorityMatch]},
    },
    "required": [
        "score",
        "fit_summary",
        "matched_skills",
        "missing_skills",
        "red_flags",
        "seniority_match",
    ],
    "additionalProperties": False,
}

_LIST_FIELDS = ("matched_skills", "missing_skills", "red_flags")
_FENCE = re.compile(r"```[A-Za-z0-9_-]*[ \t]*\n?|```")
_MAX_REASON_CHARS = 300


def extract_json(text: str) -> str:
    """Strip Markdown fences and return the outermost ``{...}`` object text.

    The first ``{`` that starts a complete, decodable JSON object wins, so
    leading prose and trailing text (even text containing braces) are
    ignored. When nothing decodes, the span from the first ``{`` to the last
    ``}`` is returned so the caller reports the real JSON error. Raises
    ``ScoreParseError`` when the text contains no ``{`` at all.
    """
    cleaned = _FENCE.sub("\n", text)
    start = cleaned.find("{")
    if start < 0:
        raise ScoreParseError("AI answer contains no JSON object")
    decoder = json.JSONDecoder()
    pos = start
    while pos >= 0:
        try:
            # Decoding from a "{" can only succeed with an object.
            _, end = decoder.raw_decode(cleaned, pos)
        except json.JSONDecodeError:
            pos = cleaned.find("{", pos + 1)
            continue
        return cleaned[pos:end]
    last = cleaned.rfind("}")
    return cleaned[start : last + 1] if last > start else cleaned[start:]


def _load_object(text: str) -> dict[str, Any]:
    raw = extract_json(text)
    try:
        value: dict[str, Any] = json.loads(raw)  # extract_json returns "{...}" text
    except json.JSONDecodeError as exc:
        reason = f"invalid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        raise ScoreParseError(reason) from None
    return value


def _check_score(value: Any) -> None:
    """Reject booleans and fractional floats, which pydantic would otherwise accept."""
    if isinstance(value, bool):
        raise ScoreParseError("field 'score': must be an integer, got a boolean")
    if isinstance(value, float) and not value.is_integer():
        raise ScoreParseError("field 'score': must be a whole number")


def _clean_list(name: str, value: Any) -> Any:
    """Strip items, drop blanks and duplicates (case-insensitive), keep order."""
    if not isinstance(value, list):
        return value
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            raise ScoreParseError(f"field '{name}': every item must be a string")
        cleaned = " ".join(item.split())
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            out.append(cleaned)
    return out


def _normalise(data: dict[str, Any]) -> dict[str, Any]:
    data = dict(data)
    if "score" in data:
        _check_score(data["score"])
        if isinstance(data["score"], str):
            data["score"] = data["score"].strip()
    for name in _LIST_FIELDS:
        if name in data:
            data[name] = _clean_list(name, data[name])
    match = data.get("seniority_match")
    if isinstance(match, str):
        data["seniority_match"] = match.strip().lower()
    return data


def _short_reason(exc: ValidationError) -> str:
    """Summarise pydantic errors as ``field: message`` without echoing input values."""
    parts = []
    for err in exc.errors(include_url=False, include_input=False)[:3]:
        loc = ".".join(str(p) for p in err["loc"]) or "object"
        msg = "field required" if err["type"] == "missing" else err["msg"]
        parts.append(f"field '{loc}': {msg}")
    return "; ".join(parts)[:_MAX_REASON_CHARS]


def parse_score_response(text: str) -> ScoreResult:
    """Parse and validate an AI answer; raises ``ScoreParseError``."""
    data = _normalise(_load_object(text))
    try:
        return ScoreResult.model_validate(data)
    except ValidationError as exc:
        raise ScoreParseError(_short_reason(exc)) from None
