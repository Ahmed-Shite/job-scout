"""Scoring loop: cache, LLM call, one retry, budget (WP3)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from job_scout.interfaces import Job, LLMProvider, LoadedProfile, PrerankedJob, ScoredJob
from job_scout.llm.cache import ScoreCache
from job_scout.llm.cost import UsageTracker


@dataclass
class ScoringOutcome:
    """Result of scoring a batch of jobs."""

    scored: list[ScoredJob] = field(default_factory=list)
    failed: list[tuple[Job, str]] = field(default_factory=list)
    budget_exhausted: bool = False


class Scorer:
    """Scores pre-ranked jobs with an LLM, using the cache and a cost budget."""

    def __init__(
        self,
        provider: LLMProvider,
        loaded: LoadedProfile,
        *,
        cache: ScoreCache | None = None,
        tracker: UsageTracker | None = None,
        max_cost_usd: float | None = None,
    ) -> None:
        """Create a scorer; no network access."""
        raise NotImplementedError

    def score_job(self, ranked: PrerankedJob) -> ScoredJob:
        """Score one job; raises ``LLMError`` / ``ScoreParseError``."""
        raise NotImplementedError

    def score_many(self, ranked: Sequence[PrerankedJob]) -> ScoringOutcome:
        """Score many jobs sequentially; never raises for per-job errors."""
        raise NotImplementedError
