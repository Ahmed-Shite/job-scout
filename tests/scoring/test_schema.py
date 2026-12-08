"""Tests for the score JSON schema and parser."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest

from job_scout.interfaces import ScoreParseError, SeniorityMatch, Tier
from job_scout.scoring.schema import SCORE_JSON_SCHEMA, extract_json, parse_score_response

Loader = Callable[[str, str], str]

VALID: dict[str, Any] = {
    "score": 70,
    "fit_summary": "Good match on Python. Missing Kubernetes.",
    "matched_skills": ["Python"],
    "missing_skills": ["Kubernetes"],
    "red_flags": [],
    "seniority_match": "match",
}
_DROP = object()  # marker: remove this key from VALID


def _with(**changes: Any) -> str:
    data = {**VALID, **changes}
    return json.dumps({k: v for k, v in data.items() if v is not _DROP})


def test_schema_matches_section_8() -> None:
    props = SCORE_JSON_SCHEMA["properties"]
    assert set(props) == set(SCORE_JSON_SCHEMA["required"])
    assert props["score"] == {"type": "integer", "minimum": 0, "maximum": 100}
    assert props["matched_skills"]["maxItems"] == 20
    assert props["red_flags"]["maxItems"] == 10
    assert props["seniority_match"]["enum"] == ["match", "under", "over", "unclear"]


def test_valid_fixture(load_fixture: Loader) -> None:
    result = parse_score_response(load_fixture("llm", "score_valid.json"))
    assert result.score == 78
    assert result.tier is Tier.GOOD
    assert result.matched_skills == ["Python", "Airflow", "PostgreSQL"]
    assert result.missing_skills == ["Kubernetes"]
    assert result.red_flags == ["Unpaid trial period mentioned"]
    assert result.seniority_match is SeniorityMatch.OVER


def test_fenced_fixture_with_prose_and_extra_key(load_fixture: Loader) -> None:
    result = parse_score_response(load_fixture("llm", "score_fenced.txt"))
    assert result.score == 64
    assert result.missing_skills == ["Spark", "Scala"]
    assert result.seniority_match is SeniorityMatch.MATCH


def test_invalid_fixture(load_fixture: Loader) -> None:
    with pytest.raises(ScoreParseError, match="invalid JSON"):
        parse_score_response(load_fixture("llm", "score_invalid.txt"))


@pytest.mark.parametrize(
    "text",
    [
        f"Sure, here it is: {json.dumps(VALID)}",
        f"{json.dumps(VALID)}\nHope this helps! {{not json}}",
        f"```\n{json.dumps(VALID)}\n```",
        f"```JSON\n{json.dumps(VALID, indent=2)}\n```\nDone.",
        f"Thinking {{about it}}... {json.dumps(VALID)}",
        f"[1, 2] then {json.dumps(VALID)}",
    ],
)
def test_wrapped_answers_parse(text: str) -> None:
    assert parse_score_response(text).score == 70


def test_extract_json_returns_outermost_object() -> None:
    text = 'x {"a": {"b": 1}, "c": "}"} trailing }'
    assert json.loads(extract_json(text)) == {"a": {"b": 1}, "c": "}"}


def test_extract_json_without_object() -> None:
    with pytest.raises(ScoreParseError, match="no JSON object"):
        extract_json("I cannot score this job.")


def test_extract_json_falls_back_to_brace_span() -> None:
    assert extract_json("pre {bad json} post") == "{bad json}"
    assert extract_json("pre {unterminated") == "{unterminated"


def test_top_level_must_be_object() -> None:
    with pytest.raises(ScoreParseError):
        parse_score_response('["score", 70]')


def test_string_digits_and_whole_floats_are_coerced() -> None:
    assert parse_score_response(_with(score=" 81 ")).score == 81
    assert parse_score_response(_with(score=55.0)).score == 55


@pytest.mark.parametrize("score", [101, -1, 250])
def test_out_of_range_score(score: int) -> None:
    with pytest.raises(ScoreParseError, match="score"):
        parse_score_response(_with(score=score))


@pytest.mark.parametrize("score", [True, 72.5, "high", None, [70]])
def test_wrongly_typed_score(score: Any) -> None:
    with pytest.raises(ScoreParseError, match="score"):
        parse_score_response(_with(score=score))


@pytest.mark.parametrize("field", ["score", "fit_summary"])
def test_missing_required_field(field: str) -> None:
    with pytest.raises(ScoreParseError, match=f"'{field}': field required"):
        parse_score_response(_with(**{field: _DROP}))


def test_optional_fields_default() -> None:
    text = json.dumps({"score": 40, "fit_summary": "Weak fit. Different field."})
    result = parse_score_response(text)
    assert result.matched_skills == []
    assert result.red_flags == []
    assert result.seniority_match is SeniorityMatch.UNCLEAR


def test_unknown_keys_are_ignored() -> None:
    result = parse_score_response(_with(confidence=0.9, notes="x"))
    assert not hasattr(result, "confidence")


def test_list_cleanup() -> None:
    result = parse_score_response(_with(matched_skills=[" Python ", "python", "", "SQL\n  Server"]))
    assert result.matched_skills == ["Python", "SQL Server"]


def test_list_items_must_be_strings() -> None:
    with pytest.raises(ScoreParseError, match="matched_skills"):
        parse_score_response(_with(matched_skills=["Python", 3]))


def test_list_field_must_be_a_list() -> None:
    with pytest.raises(ScoreParseError, match="red_flags"):
        parse_score_response(_with(red_flags="none"))


def test_list_size_limits() -> None:
    with pytest.raises(ScoreParseError, match="matched_skills"):
        parse_score_response(_with(matched_skills=[f"skill{i}" for i in range(21)]))
    with pytest.raises(ScoreParseError, match="red_flags"):
        parse_score_response(_with(red_flags=[f"flag{i}" for i in range(11)]))


def test_seniority_match_is_normalised_and_validated() -> None:
    assert parse_score_response(_with(seniority_match=" Under ")).seniority_match is (
        SeniorityMatch.UNDER
    )
    with pytest.raises(ScoreParseError, match="seniority_match"):
        parse_score_response(_with(seniority_match="perfect"))


def test_fit_summary_limits() -> None:
    with pytest.raises(ScoreParseError, match="fit_summary"):
        parse_score_response(_with(fit_summary="   "))
    with pytest.raises(ScoreParseError, match="fit_summary"):
        parse_score_response(_with(fit_summary="x" * 601))


def test_error_message_is_short_and_does_not_echo_output() -> None:
    secret_cv_line = "SENSITIVE-CV-CONTENT " * 200
    with pytest.raises(ScoreParseError) as info:
        parse_score_response(_with(score=500, fit_summary=secret_cv_line))
    message = str(info.value)
    assert "SENSITIVE-CV-CONTENT" not in message
    assert len(message) <= 300

    with pytest.raises(ScoreParseError) as info2:
        parse_score_response("{" + secret_cv_line)
    assert "SENSITIVE-CV-CONTENT" not in str(info2.value)
