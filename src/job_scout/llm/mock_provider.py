"""Deterministic offline provider used for tests and dry runs (WP2)."""

from __future__ import annotations

import hashlib
import json
import re

from job_scout.interfaces import LLMResponse, TokenUsage

MUST_PREFIX = "Must-have skills: "
NICE_PREFIX = "Nice-to-have skills: "
_EMPTY_MARKERS = {"", "none", "n/a", "-", "(none)"}
_MAX_LISTED = 20
# Phrases in a posting that the mock turns into a red flag, so the offline demo shows one.
_RED_FLAG_HINTS = {"on-call rotation": "Includes an on-call rotation: check the hours and the pay"}

_FIT_SUMMARY = (
    "This is a mock score based on keyword overlap between your skills and the posting. "
    "Switch to a real AI provider for a genuine assessment."
)

_MOCK_DRAFT = """# Mock draft

> Mock draft generated offline by the mock provider. No AI was used.

## Tailored CV summary

Mock draft: a short summary of your experience, adapted to the role, would appear here.

## Cover letter

Mock draft: a cover letter that links your real experience to this role would appear here.

## Talking points

- Mock draft: highlight experience that matches the posting.
- Mock draft: prepare an honest answer for any missing skill.
"""


def _section(text: str, tag: str) -> str | None:
    """Text between ``<tag>`` and ``</tag>``, or None when the tag pair is absent."""
    match = re.search(rf"<{tag}>(.*?)</{tag}>", text, re.DOTALL)
    return match.group(1) if match else None


def _skills_on_line(preferences: str, prefix: str) -> list[str]:
    for line in preferences.splitlines():
        if line.startswith(prefix):
            parts = [p.strip() for p in line[len(prefix) :].split(",")]
            return [p for p in parts if p.casefold() not in _EMPTY_MARKERS]
    return []


def _mentions(text: str, skill: str) -> bool:
    """Whole-word, case-insensitive match (works for names like ``C++``)."""
    return re.search(rf"(?<!\w){re.escape(skill)}(?!\w)", text, re.IGNORECASE) is not None


def _ratio(found: int, total: int) -> float:
    return found / total if total else 0.5


class MockProvider:
    """``LLMProvider`` that returns deterministic, free, offline answers."""

    calls: int

    def __init__(self, model: str = "mock/deterministic") -> None:
        """Create a mock provider with a call counter of zero."""
        self.calls = 0
        self._model = model

    @property
    def name(self) -> str:
        """Always ``"mock"``."""
        return "mock"

    @property
    def model(self) -> str:
        """The mock model string."""
        return self._model

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse:
        """Return a deterministic answer and increment ``calls``."""
        self.calls += 1
        text = self._scoring_json(user) if json_mode else _MOCK_DRAFT
        usage = TokenUsage(
            prompt_tokens=(len(system) + len(user)) // 4, completion_tokens=len(text) // 4
        )
        return LLMResponse(text=text, model=self._model, usage=usage, cost_usd=0.0)

    def _scoring_json(self, user: str) -> str:
        digest = int(hashlib.sha256(user.encode("utf-8")).hexdigest()[:8], 16)
        preferences = _section(user, "preferences")
        posting = _section(user, "job_posting")
        if preferences is None or posting is None or _section(user, "candidate_cv") is None:
            payload = _payload(35 + digest % 61, [], [])
        else:
            payload = _skill_payload(preferences, posting, digest)
        return json.dumps(payload)


def _skill_payload(preferences: str, posting: str, digest: int) -> dict[str, object]:
    must = _skills_on_line(preferences, MUST_PREFIX)
    nice = _skills_on_line(preferences, NICE_PREFIX)
    must_found = [s for s in must if _mentions(posting, s)]
    nice_found = [s for s in nice if _mentions(posting, s)]
    base = 30 + 50 * _ratio(len(must_found), len(must)) + 15 * _ratio(len(nice_found), len(nice))
    score = min(100, round(base) + digest % 6)
    missing = [s for s in must if s not in must_found]
    flags = [text for hint, text in _RED_FLAG_HINTS.items() if hint in posting.casefold()]
    return _payload(score, must_found + nice_found, missing, flags)


def _payload(
    score: int, matched: list[str], missing: list[str], red_flags: list[str] | None = None
) -> dict[str, object]:
    return {
        "score": score,
        "fit_summary": _FIT_SUMMARY,
        "matched_skills": matched[:_MAX_LISTED],
        "missing_skills": missing[:_MAX_LISTED],
        "red_flags": red_flags or [],
        "seniority_match": "unclear",
    }
