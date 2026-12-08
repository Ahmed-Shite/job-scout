"""AI scoring: prompts, JSON parsing and the scoring loop (WP3)."""

from job_scout.scoring.prompt import PROMPT_VERSION
from job_scout.scoring.schema import parse_score_response
from job_scout.scoring.scorer import Scorer, ScoringOutcome

__all__ = ["PROMPT_VERSION", "Scorer", "ScoringOutcome", "parse_score_response"]
