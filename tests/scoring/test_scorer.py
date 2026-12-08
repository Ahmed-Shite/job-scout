"""Tests for the scoring loop, with in-test fakes (no network, no real cache)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from job_scout.interfaces import (
    CacheKey,
    Job,
    LLMError,
    LLMResponse,
    LoadedProfile,
    PrerankedJob,
    Profile,
    ProfilePaths,
    ScoreParseError,
    ScoreResult,
    TokenUsage,
)
from job_scout.scoring import PROMPT_VERSION, Scorer, ScoringOutcome
from job_scout.scoring.prompt import SYSTEM_PROMPT
from job_scout.scoring.scorer import _BudgetExhaustedError

CV_TEXT = "Jane Doe, data engineer. PRIVATE-CV-MARKER. Python, SQL, Airflow."
SECRET = "sk-test-SECRETVALUE123456"


def _answer(score: int = 72) -> str:
    return json.dumps(
        {
            "score": score,
            "fit_summary": "Solid Python match. Lacks Kubernetes.",
            "matched_skills": ["Python"],
            "missing_skills": ["Kubernetes"],
            "red_flags": [],
            "seniority_match": "match",
        }
    )


class FakeProvider:
    """Returns queued answers (str) or raises queued exceptions; records prompts."""

    def __init__(self, *answers: str | Exception, cost: float | None = 0.01) -> None:
        self._answers = list(answers)
        self.cost = cost
        self.prompts: list[tuple[str, str, bool]] = []

    @property
    def name(self) -> str:
        return "fake"

    @property
    def model(self) -> str:
        return "fake/model-1"

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        self.prompts.append((system, user, json_mode))
        item = self._answers.pop(0) if self._answers else _answer()
        if isinstance(item, Exception):
            raise item
        return LLMResponse(
            text=item,
            model=self.model,
            usage=TokenUsage(prompt_tokens=100, completion_tokens=20),
            cost_usd=self.cost,
        )


class FakeCache:
    def __init__(self) -> None:
        self.data: dict[str, ScoreResult] = {}
        self.usage: dict[str, TokenUsage] = {}
        self.gets = 0

    def get(self, key: CacheKey) -> ScoreResult | None:
        self.gets += 1
        return self.data.get(key.digest())

    def put(self, key: CacheKey, result: ScoreResult, usage: TokenUsage) -> None:
        self.data[key.digest()] = result
        self.usage[key.digest()] = usage


class FakeTracker:
    def __init__(self, unknown_price: bool = False) -> None:
        self.calls = 0
        self.cache_hits = 0
        self.usage = TokenUsage()
        self._cost = 0.0
        self._unknown = unknown_price

    def record(self, response: LLMResponse) -> None:
        self.calls += 1
        self.usage = self.usage + response.usage
        if response.cost_usd is None:
            self._unknown = True
        else:
            self._cost += response.cost_usd

    def record_cache_hit(self) -> None:
        self.cache_hits += 1

    @property
    def cost_usd(self) -> float | None:
        return None if self._unknown else self._cost


@pytest.fixture
def loaded(tmp_path: Path, sample_profile: Profile) -> LoadedProfile:
    root = tmp_path / "sample"
    root.mkdir()
    (root / ".env").write_text(f"OPENAI_API_KEY={SECRET}\n", encoding="utf-8")
    return LoadedProfile(profile=sample_profile, cv_text=CV_TEXT, paths=ProfilePaths.for_root(root))


@pytest.fixture
def ranked(make_job: Callable[..., Job]) -> Callable[[], PrerankedJob]:
    """Each call returns a job with distinct content (so a distinct cache key)."""
    counter = iter(range(1, 1000))

    def _make() -> PrerankedJob:
        n = next(counter)
        job = make_job(description=f"Posting {n}: build data pipelines with Python and SQL.")
        return PrerankedJob(job=job, prerank_score=0.5)

    return _make


def _scorer(provider: FakeProvider, loaded: LoadedProfile, **kwargs: Any) -> Scorer:
    return Scorer(provider, loaded, **kwargs)


def test_success_first_try(loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]) -> None:
    provider = FakeProvider(_answer(85))
    tracker, cache = FakeTracker(), FakeCache()
    item = ranked()
    scored = _scorer(provider, loaded, cache=cache, tracker=tracker).score_job(item)

    assert scored.result.score == 85
    assert scored.cached is False
    assert scored.model == "fake/model-1"
    assert scored.prompt_version == PROMPT_VERSION
    assert scored.profile_hash == loaded.profile_hash
    assert scored.prerank_score == 0.5
    assert scored.job == item.job
    system, user, json_mode = provider.prompts[0]
    assert system == SYSTEM_PROMPT
    assert json_mode is True
    assert "<job_posting>" in user
    assert tracker.calls == 1
    # validated result written to the cache with the call's usage
    key = CacheKey(
        job_hash=item.job.content_hash(),
        profile_hash=loaded.profile_hash,
        model="fake/model-1",
        prompt_version=PROMPT_VERSION,
    )
    assert cache.data[key.digest()] == scored.result
    assert cache.usage[key.digest()].total_tokens == 120


def test_prompts_never_contain_env_secrets(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    provider = FakeProvider("garbage", _answer())
    _scorer(provider, loaded).score_job(ranked())
    for system, user, _ in provider.prompts:
        assert SECRET not in system
        assert SECRET not in user


def test_retry_then_success(loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]) -> None:
    provider = FakeProvider("Sorry, I cannot help.", _answer(66))
    cache, tracker = FakeCache(), FakeTracker()
    scored = _scorer(provider, loaded, cache=cache, tracker=tracker).score_job(ranked())

    assert scored.result.score == 66
    assert len(provider.prompts) == 2
    retry_user = provider.prompts[1][1]
    assert retry_user.startswith(provider.prompts[0][1])
    assert "no JSON object" in retry_user
    assert "Sorry, I cannot help." in retry_user
    assert tracker.calls == 2
    (usage,) = cache.usage.values()
    assert usage.total_tokens == 240  # both calls counted


def test_retry_then_fail(loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]) -> None:
    provider = FakeProvider("nope", '{"score": 500, "fit_summary": "x"}')
    cache = FakeCache()
    with pytest.raises(ScoreParseError, match="after one retry"):
        _scorer(provider, loaded, cache=cache).score_job(ranked())
    assert len(provider.prompts) == 2  # exactly one retry
    assert cache.data == {}  # nothing invalid is cached


def test_cache_hit_makes_zero_provider_calls(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    cache, tracker = FakeCache(), FakeTracker()
    item = ranked()
    _scorer(FakeProvider(_answer(77)), loaded, cache=cache).score_job(item)

    provider = FakeProvider()
    scored = _scorer(provider, loaded, cache=cache, tracker=tracker).score_job(item)
    assert provider.prompts == []
    assert scored.cached is True
    assert scored.result.score == 77
    assert tracker.cache_hits == 1
    assert tracker.calls == 0


def test_cache_hit_without_tracker(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    cache = FakeCache()
    item = ranked()
    _scorer(FakeProvider(), loaded, cache=cache).score_job(item)
    assert _scorer(FakeProvider(), loaded, cache=cache).score_job(item).cached is True


def test_provider_error_propagates_from_score_job(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    provider = FakeProvider(LLMError("rate limited"))
    with pytest.raises(LLMError, match="rate limited"):
        _scorer(provider, loaded).score_job(ranked())


def test_score_many_reports_failures_and_continues(
    loaded: LoadedProfile,
    ranked: Callable[[], PrerankedJob],
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeProvider(
        _answer(90),
        LLMError("connection reset", hint="check network"),
        "bad",
        "still {bad",
        RuntimeError("boom"),
        _answer(55),
    )
    items = [ranked() for _ in range(5)]
    with caplog.at_level(logging.DEBUG, logger="job_scout"):
        outcome = _scorer(provider, loaded).score_many(items)

    assert isinstance(outcome, ScoringOutcome)
    assert [s.result.score for s in outcome.scored] == [90, 55]
    assert [job.job_id for job, _ in outcome.failed] == [
        items[1].job.job_id,
        items[2].job.job_id,
        items[3].job.job_id,
    ]
    reasons = [reason for _, reason in outcome.failed]
    assert reasons[0].startswith("connection reset")
    assert "\n" not in reasons[0]
    assert "after one retry" in reasons[1]
    assert reasons[2] == "RuntimeError: boom"
    assert outcome.budget_exhausted is False
    # logs never contain the CV, prompts or raw answers
    assert "PRIVATE-CV-MARKER" not in caplog.text
    assert "still {bad" not in caplog.text
    assert "scoring failed" in caplog.text


def test_budget_exhaustion_stops_llm_calls(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    provider = FakeProvider(cost=0.03)
    tracker, cache = FakeTracker(), FakeCache()
    items = [ranked() for _ in range(5)]
    outcome = _scorer(provider, loaded, cache=cache, tracker=tracker, max_cost_usd=0.05).score_many(
        items
    )
    assert len(provider.prompts) == 2  # 0.00 -> 0.03 -> 0.06 >= 0.05: stop
    assert len(outcome.scored) == 2
    assert outcome.failed == []  # skipped jobs are not failures
    assert outcome.budget_exhausted is True


def test_budget_still_serves_cache_hits(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    cache = FakeCache()
    items = [ranked() for _ in range(3)]
    _scorer(FakeProvider(), loaded, cache=cache).score_job(items[2])

    provider = FakeProvider(cost=1.0)
    outcome = _scorer(provider, loaded, cache=cache, max_cost_usd=0.5).score_many(items)
    assert len(provider.prompts) == 1
    assert outcome.budget_exhausted is True
    assert [s.cached for s in outcome.scored] == [False, True]


def test_zero_budget_makes_no_calls(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    provider = FakeProvider()
    scorer = _scorer(provider, loaded, max_cost_usd=0.0)
    with pytest.raises(_BudgetExhaustedError):
        scorer.score_job(ranked())
    assert provider.prompts == []


def test_budget_uses_tracker_cost(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    tracker = FakeTracker()
    tracker._cost = 2.0  # spending recorded before this scorer existed
    provider = FakeProvider()
    outcome = _scorer(provider, loaded, tracker=tracker, max_cost_usd=1.0).score_many([ranked()])
    assert provider.prompts == []
    assert outcome.budget_exhausted is True


def test_unknown_price_warns_once_and_keeps_scoring(
    loaded: LoadedProfile,
    ranked: Callable[[], PrerankedJob],
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeProvider(cost=None)
    with caplog.at_level(logging.WARNING, logger="job_scout"):
        outcome = _scorer(provider, loaded, max_cost_usd=0.01).score_many(
            [ranked() for _ in range(3)]
        )
    assert len(outcome.scored) == 3
    assert caplog.text.count("price unknown") == 1


def test_cache_error_after_budget_is_reported(
    loaded: LoadedProfile, ranked: Callable[[], PrerankedJob]
) -> None:
    class FlakyCache(FakeCache):
        """Works for the first lookup, then fails."""

        def get(self, key: CacheKey) -> ScoreResult | None:
            self.gets += 1
            if self.gets > 1:
                raise OSError("disk gone")
            return None

    items = [ranked(), ranked()]
    outcome = _scorer(FakeProvider(), loaded, cache=FlakyCache(), max_cost_usd=0.0).score_many(
        items
    )
    assert outcome.budget_exhausted is True
    assert [reason for _, reason in outcome.failed] == ["OSError: disk gone"] * 2
    assert outcome.scored == []
