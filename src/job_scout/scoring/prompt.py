"""Scoring prompts (WP3)."""

from __future__ import annotations

from job_scout.interfaces import Job, Profile

PROMPT_VERSION: str = "1"
MAX_CV_CHARS: int = 12_000
MAX_JOB_CHARS: int = 6_000
SYSTEM_PROMPT: str = ""  # TODO(WP3): write the system prompt (ARCHITECTURE.md sections 3, 8)


def build_user_prompt(job: Job, profile: Profile, cv_text: str) -> str:
    """Build the tagged user prompt (CV, preferences, job posting)."""
    raise NotImplementedError


def build_retry_prompt(user_prompt: str, bad_output: str, error: str) -> str:
    """Build the single retry prompt after invalid JSON."""
    raise NotImplementedError
