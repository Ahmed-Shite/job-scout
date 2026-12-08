"""Scoring loop: cache, LLM call, one retry, budget (WP3).

For each job (ARCHITECTURE.md section 3.1, "AI score"):

1. Look the job up in the score cache; a hit costs nothing.
2. Otherwise call the provider with ``json_mode=True`` and parse the answer.
3. On ``ScoreParseError``, retry exactly once with ``build_retry_prompt``.
4. Store the validated result in the cache.

Before every LLM call the per-run budget (``max_cost_usd``) is checked. Once it
is reached no more LLM calls are made; remaining jobs are still served from
the cache when possible, the others are skipped (not reported as failed).

Nothing here logs CV text, prompts or raw model output: only ids, sizes and
error types.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

from job_scout.interfaces import (
    CacheKey,
    Job,
    LLMError,
    LLMProvider,
    LLMResponse,
    LoadedProfile,
    PrerankedJob,
    ScoredJob,
    ScoreParseError,
    ScoreResult,
    TokenUsage,
)
from job_scout.llm.cache import ScoreCache
from job_scout.llm.cost import UsageTracker
from job_scout.scoring.prompt import (
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    build_retry_prompt,
    build_user_prompt,
)
from job_scout.scoring.schema import parse_score_response

logger = logging.getLogger(__name__)

_MAX_FAILURE_CHARS = 200


@dataclass
class ScoringOutcome:
    """Result of scoring a batch of jobs."""

    scored: list[ScoredJob] = field(default_factory=list)
    failed: list[tuple[Job, str]] = field(default_factory=list)
    budget_exhausted: bool = False


class _BudgetExhaustedError(LLMError):
    """The per-run cost budget was reached before an LLM call."""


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
        self._provider = provider
        self._loaded = loaded
        self._cache = cache
        self._tracker = tracker
        self._max_cost_usd = max_cost_usd
        self._profile_hash = loaded.profile_hash
        self._spent_usd = 0.0
        self._unknown_price_warned = False

    # ------------------------------------------------------------------ public

    def score_job(self, ranked: PrerankedJob) -> ScoredJob:
        """Score one job; raises ``LLMError`` / ``ScoreParseError``.

        Raises ``_BudgetExhaustedError`` (an ``LLMError``) when the budget is
        reached before the LLM call.
        """
        key = self._cache_key(ranked.job)
        cached = self._from_cache(ranked, key)
        if cached is not None:
            return cached
        result, usage = self._score_with_llm(ranked.job)
        if self._cache is not None:
            self._cache.put(key, result, usage)
        return self._scored(ranked, result, cached=False)

    def score_many(self, ranked: Sequence[PrerankedJob]) -> ScoringOutcome:
        """Score many jobs sequentially; never raises for per-job errors."""
        outcome = ScoringOutcome()
        skipped = 0
        for item in ranked:
            if outcome.budget_exhausted:
                skipped += self._score_cached_only(item, outcome)
                continue
            try:
                outcome.scored.append(self.score_job(item))
            except _BudgetExhaustedError:
                outcome.budget_exhausted = True
                skipped += self._score_cached_only(item, outcome)
            except Exception as exc:  # per-job isolation boundary (ARCHITECTURE 5.2)
                outcome.failed.append((item.job, _failure_reason(exc)))
                logger.warning(
                    "scoring failed job_id=%s error=%s",
                    item.job.job_id,
                    _failure_reason(exc),
                )
        if outcome.budget_exhausted:
            logger.warning(
                "scoring budget reached max_cost_usd=%s skipped=%d",
                self._max_cost_usd,
                skipped,
            )
        return outcome

    # ----------------------------------------------------------------- helpers

    def _cache_key(self, job: Job) -> CacheKey:
        return CacheKey(
            job_hash=job.content_hash(),
            profile_hash=self._profile_hash,
            model=self._provider.model,
            prompt_version=PROMPT_VERSION,
        )

    def _from_cache(self, ranked: PrerankedJob, key: CacheKey) -> ScoredJob | None:
        if self._cache is None:
            return None
        result = self._cache.get(key)
        if result is None:
            return None
        if self._tracker is not None:
            self._tracker.record_cache_hit()
        logger.debug("score cache hit job_id=%s", ranked.job.job_id)
        return self._scored(ranked, result, cached=True)

    def _score_cached_only(self, item: PrerankedJob, outcome: ScoringOutcome) -> int:
        """After the budget is hit: use the cache, else skip. Returns 1 if skipped."""
        try:
            scored = self._from_cache(item, self._cache_key(item.job))
        except Exception as exc:  # per-job isolation boundary
            outcome.failed.append((item.job, _failure_reason(exc)))
            return 0
        if scored is None:
            return 1
        outcome.scored.append(scored)
        return 0

    def _score_with_llm(self, job: Job) -> tuple[ScoreResult, TokenUsage]:
        """Call the LLM, retrying once on an unusable answer."""
        user_prompt = build_user_prompt(job, self._loaded.profile, self._loaded.cv_text)
        first = self._call(job, user_prompt)
        try:
            return parse_score_response(first.text), first.usage
        except ScoreParseError as err:
            logger.info(
                "retrying invalid AI answer job_id=%s answer_chars=%d",
                job.job_id,
                len(first.text),
            )
            retry_prompt = build_retry_prompt(user_prompt, first.text, str(err))
        second = self._call(job, retry_prompt)
        usage = first.usage + second.usage
        try:
            return parse_score_response(second.text), usage
        except ScoreParseError as err:
            raise ScoreParseError(f"invalid AI answer after one retry: {err}") from None

    def _call(self, job: Job, user_prompt: str) -> LLMResponse:
        self._check_budget()
        logger.debug("scoring job_id=%s prompt_chars=%d", job.job_id, len(user_prompt))
        response = self._provider.complete(SYSTEM_PROMPT, user_prompt, json_mode=True)
        self._account(response)
        return response

    def _check_budget(self) -> None:
        if self._max_cost_usd is None:
            return
        if self._spent() >= self._max_cost_usd:
            raise _BudgetExhaustedError(
                f"Scoring budget of ${self._max_cost_usd:.2f} reached",
                hint="raise JOB_SCOUT_MAX_COST_USD in the profile's .env",
            )

    def _spent(self) -> float:
        tracked = self._tracker.cost_usd if self._tracker is not None else None
        return max(self._spent_usd, tracked or 0.0)

    def _account(self, response: LLMResponse) -> None:
        if self._tracker is not None:
            self._tracker.record(response)
        if response.cost_usd is not None:
            self._spent_usd += response.cost_usd
        elif self._max_cost_usd is not None and not self._unknown_price_warned:
            self._unknown_price_warned = True
            logger.warning(
                "price unknown for model=%s; the cost budget cannot count these calls",
                response.model,
            )

    def _scored(self, ranked: PrerankedJob, result: ScoreResult, *, cached: bool) -> ScoredJob:
        return ScoredJob(
            job=ranked.job,
            result=result,
            model=self._provider.model,
            profile_hash=self._profile_hash,
            prompt_version=PROMPT_VERSION,
            prerank_score=ranked.prerank_score,
            cached=cached,
        )


def _failure_reason(exc: Exception) -> str:
    """Short, single-line failure reason for reports and logs."""
    message = " ".join(str(exc).split()) or "no details"
    if not isinstance(exc, LLMError):
        message = f"{type(exc).__name__}: {message}"
    return message[:_MAX_FAILURE_CHARS]
