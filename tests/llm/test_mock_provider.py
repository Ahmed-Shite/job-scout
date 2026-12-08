"""Tests for ``MockProvider`` and the provider factory."""

from __future__ import annotations

import json

from job_scout.interfaces import ProviderName, ScoreResult, Settings
from job_scout.llm import get_provider
from job_scout.llm.litellm_provider import LiteLLMProvider
from job_scout.llm.mock_provider import MockProvider


def _prompt(must: str, nice: str, posting: str) -> str:
    return (
        "<candidate_cv>\nSenior engineer.\n</candidate_cv>\n"
        "<preferences>\nTarget titles: Data Engineer\n"
        f"Must-have skills: {must}\nNice-to-have skills: {nice}\n</preferences>\n"
        f"<job_posting>\nTitle: Data Engineer\n{posting}\n</job_posting>"
    )


def _score(provider: MockProvider, user: str) -> ScoreResult:
    return ScoreResult.model_validate_json(provider.complete("sys", user, json_mode=True).text)


def test_basic_properties_and_call_counter() -> None:
    provider = MockProvider()
    assert provider.name == "mock"
    assert provider.model == "mock/deterministic"
    assert provider.calls == 0
    resp = provider.complete("s", "u", json_mode=True)
    provider.complete("s", "u")
    assert provider.calls == 2
    assert resp.cost_usd == 0.0
    assert resp.model == "mock/deterministic"


def test_deterministic() -> None:
    user = _prompt("Python, SQL", "Airflow", "We use Python and SQL daily.")
    a = MockProvider().complete("sys", user, json_mode=True)
    b = MockProvider().complete("sys", user, json_mode=True)
    assert a.text == b.text
    assert a.usage == b.usage


def test_scoring_json_is_schema_valid_and_matches_skills() -> None:
    user = _prompt("Python, SQL, Kubernetes", "Airflow", "Python and sql, plus airflow.")
    result = _score(MockProvider(), user)
    assert result.matched_skills == ["Python", "SQL", "Airflow"]
    assert result.missing_skills == ["Kubernetes"]
    assert result.red_flags == []
    assert result.seniority_match.value == "unclear"
    assert 0 <= result.score <= 100


def test_better_overlap_scores_higher() -> None:
    must = "Python, SQL, Spark, Kafka"
    good = _score(MockProvider(), _prompt(must, "Airflow", "Python SQL Spark Kafka Airflow"))
    poor = _score(MockProvider(), _prompt(must, "Airflow", "Cooking and gardening role."))
    assert good.score > poor.score + 30
    assert good.score <= 100


def test_whole_word_matching() -> None:
    result = _score(MockProvider(), _prompt("Java, C++", "", "We need JavaScript and C++ skills."))
    assert result.matched_skills == ["C++"]
    assert result.missing_skills == ["Java"]


def test_empty_skill_lists_are_neutral() -> None:
    result = _score(MockProvider(), _prompt("none", "", "Anything."))
    assert result.matched_skills == []
    assert result.missing_skills == []
    assert 30 + 25 + 7 <= result.score <= 30 + 25 + 7 + 5


def test_non_scoring_prompt_with_json_mode() -> None:
    resp = MockProvider().complete("sys", "just some text", json_mode=True)
    data = json.loads(resp.text)
    assert 35 <= data["score"] <= 95
    assert ScoreResult.model_validate(data).matched_skills == []


def test_tailor_markdown() -> None:
    resp = MockProvider().complete("sys", "Write a cover letter")
    assert "Mock draft" in resp.text
    assert resp.text.startswith("#")


def test_usage_is_length_based() -> None:
    resp = MockProvider().complete("a" * 40, "b" * 40, json_mode=True)
    assert resp.usage.prompt_tokens == 20
    assert resp.usage.completion_tokens == len(resp.text) // 4


def test_many_skills_are_capped_at_schema_limit() -> None:
    skills = ", ".join(f"skill{i}" for i in range(30))
    result = _score(MockProvider(), _prompt(skills, "", "nothing relevant"))
    assert len(result.missing_skills) == 20


def test_get_provider_selects_implementation() -> None:
    assert isinstance(get_provider(Settings()), MockProvider)
    real = Settings(provider=ProviderName.OLLAMA, model="ollama/llama3.1")
    provider = get_provider(real)
    assert isinstance(provider, LiteLLMProvider)
    assert provider.name == "ollama"
    assert provider.model == "ollama/llama3.1"


def test_on_call_posting_gets_a_red_flag() -> None:
    user = (
        "<preferences>\nMust-have skills: Python\nNice-to-have skills: none\n</preferences>\n"
        "<candidate_cv>cv</candidate_cv>\n"
        "<job_posting>Python role with a weekly on-call rotation.</job_posting>"
    )
    result = json.loads(MockProvider().complete("s", user, json_mode=True).text)
    assert result["red_flags"] and "on-call" in result["red_flags"][0]
