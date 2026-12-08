"""Score JSON schema and response parser (WP3)."""

from __future__ import annotations

from typing import Any

from job_scout.interfaces import ScoreResult

SCORE_JSON_SCHEMA: dict[str, Any] = {}  # TODO(WP3): JSON schema from ARCHITECTURE.md section 8


def extract_json(text: str) -> str:
    """Strip Markdown fences and return the outermost ``{...}`` object text."""
    raise NotImplementedError


def parse_score_response(text: str) -> ScoreResult:
    """Parse and validate an AI answer; raises ``ScoreParseError``."""
    raise NotImplementedError
