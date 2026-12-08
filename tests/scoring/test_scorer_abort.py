"""The scoring loop stops calling a failing AI provider (and keeps the rest unseen)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from job_scout.interfaces import (
    Job,
    LLMError,
    LLMResponse,
    LoadedProfile,
    PrerankedJob,
    Profile,
    ProfilePaths,
    TokenUsage,
)
from job_scout.llm.cost import UsageTracker
from job_scout.scoring import Scorer
from job_scout.scoring.scorer import MAX_CONSECUTIVE_LLM_ERRORS

GOOD = (
    '{"score": 70, "fit_summary": "Fits. Gap.", "matched_skills": [], '
    '"missing_skills": [], "red_flags": [], "seniority_match": "match"}'
)


class Scripted:
    """Provider that follows a script of results (an exception is raised)."""

    name = "scripted"
    model = "scripted/m"

    def __init__(self, *script: str | Exception) -> None:
        self.script = list(script)
        self.calls = 0

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        self.calls += 1
        item = self.script.pop(0) if self.script else GOOD
        if isinstance(item, Exception):
            raise item
        return LLMResponse(text=item, model=self.model, usage=TokenUsage(), cost_usd=0.0)


def _jobs(make_job: Callable[..., Job], count: int) -> list[PrerankedJob]:
    return [
        PrerankedJob(job=make_job(description=f"Posting {n}"), prerank_score=0.5)
        for n in range(count)
    ]


def _loaded(tmp_path: Path, sample_profile: Profile) -> LoadedProfile:
    return LoadedProfile(
        profile=sample_profile, cv_text="cv", paths=ProfilePaths.for_root(tmp_path / "p")
    )


def test_fatal_error_stops_after_one_call(
    make_job: Callable[..., Job], sample_profile: Profile, tmp_path: Path
) -> None:
    bad_key = LLMError(
        "The provider rejected the API key.", hint="Check OPENAI_API_KEY", fatal=True
    )
    provider = Scripted(bad_key)
    tracker = UsageTracker()
    scorer = Scorer(provider, _loaded(tmp_path, sample_profile), tracker=tracker)
    outcome = scorer.score_many(_jobs(make_job, 5))
    assert provider.calls == 1
    assert outcome.scored == []
    assert outcome.not_scored == 5  # one failed, four left for the next run
    assert outcome.first_error == "The provider rejected the API key. (Check OPENAI_API_KEY)"
    assert tracker.calls == 1  # attempted calls are counted even when they fail
    assert tracker.failed_calls == 1
    assert "1 calls (1 failed)" in tracker.summary_line("m")


def test_three_errors_in_a_row_stop_scoring(
    make_job: Callable[..., Job], sample_profile: Profile, tmp_path: Path
) -> None:
    errors = [LLMError("provider down") for _ in range(MAX_CONSECUTIVE_LLM_ERRORS)]
    provider = Scripted(*errors)
    outcome = Scorer(provider, _loaded(tmp_path, sample_profile)).score_many(_jobs(make_job, 8))
    assert provider.calls == MAX_CONSECUTIVE_LLM_ERRORS
    assert outcome.not_scored == 8
    assert outcome.aborted_reason == "provider down"


def test_a_success_resets_the_error_streak(
    make_job: Callable[..., Job], sample_profile: Profile, tmp_path: Path
) -> None:
    provider = Scripted(LLMError("a"), LLMError("b"), GOOD, LLMError("c"), LLMError("d"))
    outcome = Scorer(provider, _loaded(tmp_path, sample_profile)).score_many(_jobs(make_job, 6))
    assert outcome.aborted_reason is None
    assert len(outcome.scored) == 2 and len(outcome.failed) == 4
    assert provider.calls == 6
