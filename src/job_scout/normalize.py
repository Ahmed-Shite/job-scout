"""Shared parsing and inference helpers, and the pipeline's normalize stage (WP1)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import NamedTuple

from job_scout.interfaces import ContractType, Job, RemoteType, SalaryPeriod, Seniority


class SalaryInfo(NamedTuple):
    """A parsed salary range."""

    min: float | None
    max: float | None
    currency: str | None
    period: SalaryPeriod | None


def html_to_text(html: str) -> str:
    """Convert HTML to readable plain text."""
    raise NotImplementedError


def parse_datetime(
    value: str | int | float | datetime | None, *, now: datetime | None = None
) -> datetime | None:
    """Parse ISO, RFC 2822, epoch seconds or relative phrases into UTC; None if unknown."""
    raise NotImplementedError


def infer_remote_type(*texts: str) -> RemoteType:
    """Infer the work mode from free text."""
    raise NotImplementedError


def infer_country(location: str) -> str | None:
    """Infer an ISO alpha-2 country code from a location string."""
    raise NotImplementedError


def detect_language(text: str) -> str | None:
    """Detect the ISO 639-1 language of ``text`` with an offline heuristic."""
    raise NotImplementedError


def infer_contract_type(text: str) -> ContractType:
    """Infer the contract type from free text."""
    raise NotImplementedError


def infer_seniority(title: str) -> Seniority:
    """Infer the seniority level from a job title."""
    raise NotImplementedError


def parse_salary(text: str) -> SalaryInfo:
    """Parse a salary range, currency and period from free text."""
    raise NotImplementedError


def normalize_jobs(jobs: Sequence[Job]) -> list[Job]:
    """Fill still-unknown fields of each job; returns copies."""
    raise NotImplementedError
