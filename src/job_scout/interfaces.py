"""The job-scout contract: shared types, protocols and errors.

Every module in job-scout codes against the definitions in this file. It is the
single source of truth for:

* enums (remote type, status, seniority, contract type, tier, ...),
* the ``Job`` model and how its stable ``job_id`` is derived from the URL,
* the ``Profile`` model, which mirrors ``profiles/<name>/profile.yaml`` exactly,
* the ``Settings`` model, which mirrors ``profiles/<name>/.env``,
* scoring results (``ScoreResult``, ``ScoredJob``) and tier thresholds,
* the LLM layer (``LLMResponse``, ``TokenUsage``, ``LLMProvider``),
* the plugin and storage protocols (``Source``, ``Storage``),
* run bookkeeping (``RunStats``) and the ``JobScoutError`` hierarchy.

Rules for contributors:

* Do not add I/O, network or heavy imports here. Only the standard library and
  pydantic are allowed, so importing this module is instant and side-effect free.
* Changing a public name or signature here is a breaking change for every
  module; discuss it in a PR first and update ARCHITECTURE.md in the same PR.
* All datetimes are timezone-aware UTC. Naive datetimes are assumed to be UTC.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, Protocol, runtime_checkable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

__all__ = [
    "API_KEY_ENV_VARS",
    "DEFAULT_MODELS",
    "MAX_DESCRIPTION_CHARS",
    "TIER_GOOD_MIN",
    "TIER_STRETCH_MIN",
    "TIER_STRONG_MIN",
    "TRACKING_QUERY_PARAMS",
    "ApplyError",
    "CacheKey",
    "ConfigError",
    "ContractType",
    "ExcludeConfig",
    "FilteredOut",
    "HealthStatus",
    "Job",
    "JobNotFoundError",
    "JobQuery",
    "JobRecord",
    "JobScoutError",
    "JobStatus",
    "LLMError",
    "LLMProvider",
    "LLMResponse",
    "LoadedProfile",
    "NotifyConfig",
    "NotifyError",
    "PdfRenderError",
    "PrerankedJob",
    "Profile",
    "ProfileError",
    "ProfilePaths",
    "ProviderName",
    "RemoteType",
    "RunStats",
    "SalaryPeriod",
    "SalaryRequirement",
    "ScoreParseError",
    "ScoreResult",
    "ScoredJob",
    "SeenOutcome",
    "Seniority",
    "SeniorityMatch",
    "Settings",
    "SkillsConfig",
    "Source",
    "SourceConfig",
    "SourceError",
    "SourceHealth",
    "SourceOptionValue",
    "SourceRunResult",
    "Storage",
    "StorageError",
    "Tier",
    "TokenUsage",
    "canonicalize_url",
    "compute_job_id",
    "compute_profile_hash",
    "normalize_key_text",
    "tier_for_score",
    "utcnow",
]


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def utcnow() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


def _to_utc(value: datetime | None) -> datetime | None:
    """Make a datetime timezone-aware UTC. Naive values are assumed to be UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #


class RemoteType(StrEnum):
    """Where the work happens. ``UNKNOWN`` never causes a job to be filtered out."""

    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"
    UNKNOWN = "unknown"


class JobStatus(StrEnum):
    """User-facing tracking status of a job (``job-scout mark``)."""

    NEW = "new"
    SHORTLISTED = "shortlisted"
    APPLIED = "applied"
    INTERVIEWING = "interviewing"
    REJECTED = "rejected"
    IGNORED = "ignored"


class Seniority(StrEnum):
    """Seniority level, used both for the profile target and for jobs."""

    INTERN = "intern"
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    PRINCIPAL = "principal"
    UNKNOWN = "unknown"


class ContractType(StrEnum):
    """Contract type. French/Moroccan CDI maps to FULL_TIME, CDD to TEMPORARY."""

    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    FREELANCE = "freelance"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"
    APPRENTICESHIP = "apprenticeship"
    UNKNOWN = "unknown"


class SalaryPeriod(StrEnum):
    YEAR = "year"
    MONTH = "month"
    DAY = "day"
    HOUR = "hour"


class Tier(StrEnum):
    """Digest grouping derived from the AI score. ``LOW`` jobs are not shown."""

    STRONG = "strong"
    GOOD = "good"
    STRETCH = "stretch"
    LOW = "low"


class SeniorityMatch(StrEnum):
    """How the role's level compares to the candidate's level."""

    MATCH = "match"
    UNDER = "under"  # the role is more junior than the candidate
    OVER = "over"  # the role is more senior than the candidate
    UNCLEAR = "unclear"


class SeenOutcome(StrEnum):
    """Why a job was marked as seen (processed) for a profile."""

    FILTERED = "filtered"  # rejected by the hard filter
    PRERANK_CUT = "prerank_cut"  # not in the pre-rank top K
    SCORED = "scored"  # AI score stored


class HealthStatus(StrEnum):
    OK = "ok"  # live request worked and returned at least one job
    DEGRADED = "degraded"  # request worked but returned nothing / partial data
    FAILING = "failing"  # request failed (blocked, timeout, parse error, ...)
    DISABLED = "disabled"  # flagged off or optional dependency missing


class ProviderName(StrEnum):
    """AI providers selectable through ``JOB_SCOUT_PROVIDER``."""

    MOCK = "mock"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GEMINI = "gemini"
    OPENROUTER = "openrouter"
    OLLAMA = "ollama"
    CLAUDE_CLI = "claude-cli"  # local Claude Code CLI: uses the Claude subscription, no API key


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

#: Score thresholds (inclusive lower bounds) for each tier.
TIER_STRONG_MIN: Final = 80
TIER_GOOD_MIN: Final = 65
TIER_STRETCH_MIN: Final = 50

#: Descriptions longer than this are truncated by ``Job`` validation.
MAX_DESCRIPTION_CHARS: Final = 20_000

#: Query parameters removed by ``canonicalize_url`` (compared case-insensitively).
#: Any parameter starting with ``utm_`` is removed as well.
TRACKING_QUERY_PARAMS: Final = frozenset(
    {
        "campaign",
        "fbclid",
        "from",
        "gclid",
        "mc_cid",
        "mc_eid",
        "msclkid",
        "origin",
        "ref",
        "ref_src",
        "referer",
        "referrer",
        "refid",
        "source",
        "src",
        "trackingid",
        "trk",
    }
)

#: Default LiteLLM model string per provider when ``JOB_SCOUT_MODEL`` is unset.
#: Users override with ``JOB_SCOUT_MODEL``; values use LiteLLM's "<provider>/<model>" form.
DEFAULT_MODELS: Final[dict[ProviderName, str]] = {
    ProviderName.MOCK: "mock/deterministic",
    ProviderName.ANTHROPIC: "anthropic/claude-haiku-4-5",
    ProviderName.OPENAI: "openai/gpt-4o-mini",
    ProviderName.GEMINI: "gemini/gemini-2.5-flash",
    ProviderName.OPENROUTER: "openrouter/openai/gpt-4o-mini",
    ProviderName.OLLAMA: "ollama/llama3.1",
    ProviderName.CLAUDE_CLI: "claude-cli/haiku",  # small alias: scoring many jobs spares plan limits
}

#: Environment variable holding the API key for each provider (LiteLLM names).
#: ``None`` means the provider needs no key.
API_KEY_ENV_VARS: Final[dict[ProviderName, str | None]] = {
    ProviderName.MOCK: None,
    ProviderName.ANTHROPIC: "ANTHROPIC_API_KEY",
    ProviderName.OPENAI: "OPENAI_API_KEY",
    ProviderName.GEMINI: "GEMINI_API_KEY",
    ProviderName.OPENROUTER: "OPENROUTER_API_KEY",
    ProviderName.OLLAMA: None,
    ProviderName.CLAUDE_CLI: None,
}


def tier_for_score(score: int) -> Tier:
    """Map a 0-100 score to its digest tier."""
    if score >= TIER_STRONG_MIN:
        return Tier.STRONG
    if score >= TIER_GOOD_MIN:
        return Tier.GOOD
    if score >= TIER_STRETCH_MIN:
        return Tier.STRETCH
    return Tier.LOW


# --------------------------------------------------------------------------- #
# URL canonicalisation and job identity
# --------------------------------------------------------------------------- #


def canonicalize_url(url: str) -> str:
    """Return the canonical form of a job URL, used for identity and dedupe.

    Steps, in order:

    1. Strip surrounding whitespace and split the URL.
    2. Scheme is lower-cased; ``http`` becomes ``https``.
    3. Host is lower-cased, a leading ``www.`` is removed, user-info and the
       default ports ``:80`` / ``:443`` are dropped.
    4. Path: empty becomes ``/``; a trailing ``/`` is removed (except for ``/``).
    5. Query: blank values dropped, tracking parameters dropped (any key in
       ``TRACKING_QUERY_PARAMS`` or starting with ``utm_``, case-insensitive),
       remaining pairs sorted by (key, value) and re-encoded.
    6. Fragment is dropped.

    Example: ``HTTP://www.Example.com/jobs/42/?utm_source=x&b=2&a=1#top``
    becomes ``https://example.com/jobs/42?a=1&b=2``.
    """
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme == "http":
        scheme = "https"
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"
    pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=False)
        if key.lower() not in TRACKING_QUERY_PARAMS and not key.lower().startswith("utm_")
    ]
    query = urlencode(sorted(pairs))
    return urlunsplit((scheme, netloc, path, query, ""))


def compute_job_id(url: str) -> str:
    """Stable job id: first 16 hex chars of SHA-256 of the canonical URL."""
    return _sha256_hex(canonicalize_url(url))[:16]


#: Normalised company names that mean "company not known" (see ``Job.has_fuzzy_identity``).
_PLACEHOLDER_COMPANIES: Final = frozenset(
    {
        "unknown company",
        "unknown",
        "company confidential",
        "confidential",
        "confidential company",
        "anonymous",
        "undisclosed",
        "not specified",
        "n a",
        "na",
        "none",
        "tbd",
    }
)

_LEGAL_SUFFIXES: Final = frozenset(
    {"inc", "ltd", "llc", "sa", "sas", "sarl", "gmbh", "bv", "plc", "corp", "co", "ag", "srl"}
)
_GENDER_MARKERS: Final = re.compile(r"\(?\b(?:m/f/d|m/w/d|f/m/d|h/f|f/h|m/f|f/m)\b\)?", re.IGNORECASE)
_NON_ALNUM: Final = re.compile(r"[^a-z0-9]+")


def normalize_key_text(text: str) -> str:
    """Casefold, strip accents, replace non-alphanumerics with single spaces."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM.sub(" ", ascii_only).strip()


# --------------------------------------------------------------------------- #
# Job
# --------------------------------------------------------------------------- #


class Job(BaseModel):
    """One job posting, normalised. Sources build these directly.

    ``job_id`` is ALWAYS recomputed from ``url`` (see ``compute_job_id``); any
    value passed in is overwritten. Optional fields are ``None`` / ``UNKNOWN``
    when the source does not provide them; unknown values never cause a job to
    be filtered out.

    Lenient coercions (so scrapers do not crash on odd data): ``country`` is
    upper-cased and set to ``None`` unless it is two letters; ``language`` is
    lower-cased and set to ``None`` unless it is two letters; ``salary_currency``
    is upper-cased and set to ``None`` unless it is three letters; datetimes are
    converted to UTC; ``description`` is truncated to ``MAX_DESCRIPTION_CHARS``.
    """

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    job_id: str = ""
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)  # sources use "Unknown company" if missing
    location: str = ""  # free text as shown by the source, e.g. "Casablanca, Morocco"
    remote_type: RemoteType = RemoteType.UNKNOWN
    country: str | None = None  # ISO 3166-1 alpha-2, upper-case, e.g. "MA"
    description: str = ""  # plain text (HTML already stripped by the source)
    url: str  # absolute http(s) URL of the posting
    apply_url: str | None = None  # direct application link, when the source provides one
    source: str = Field(min_length=1)  # Source.name that produced it
    source_job_id: str | None = None  # the site's own id, if any
    posted_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=utcnow)
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str | None = None  # ISO 4217, e.g. "EUR"
    salary_period: SalaryPeriod | None = None
    language: str | None = None  # ISO 639-1 of the posting text, e.g. "fr"
    contract_type: ContractType = ContractType.UNKNOWN
    seniority: Seniority = Seniority.UNKNOWN
    tags: list[str] = Field(default_factory=list)

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        if not value.lower().startswith(("http://", "https://")):
            raise ValueError("url must be an absolute http(s) URL")
        return value

    @field_validator("apply_url", mode="before")
    @classmethod
    def _coerce_apply_url(cls, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        value = value.strip()
        return value if value.lower().startswith(("http://", "https://")) else None

    @field_validator("country", mode="before")
    @classmethod
    def _coerce_country(cls, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        value = value.strip().upper()
        return value if len(value) == 2 and value.isalpha() else None

    @field_validator("language", mode="before")
    @classmethod
    def _coerce_language(cls, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        value = value.strip().lower()
        return value if len(value) == 2 and value.isalpha() else None

    @field_validator("salary_currency", mode="before")
    @classmethod
    def _coerce_currency(cls, value: object) -> str | None:
        if not isinstance(value, str):
            return None
        value = value.strip().upper()
        return value if len(value) == 3 and value.isalpha() else None

    @field_validator("description")
    @classmethod
    def _truncate_description(cls, value: str) -> str:
        return value[:MAX_DESCRIPTION_CHARS]

    @field_validator("posted_at", "fetched_at")
    @classmethod
    def _utc(cls, value: datetime | None) -> datetime | None:
        return _to_utc(value)

    @model_validator(mode="after")
    def _set_job_id(self) -> Job:
        self.job_id = compute_job_id(self.url)
        return self

    @property
    def canonical_url(self) -> str:
        return canonicalize_url(self.url)

    def content_hash(self) -> str:
        """SHA-256 (first 16 hex chars) of the scoring-relevant content.

        Part of the LLM cache key: if a posting's text changes, it is re-scored.
        """
        payload = "\n".join([self.title, self.company, self.location, self.description])
        return _sha256_hex(payload)[:16]

    def has_fuzzy_identity(self) -> bool:
        """False when the company is empty or a placeholder: fuzzy matching would be unsafe.

        Two different jobs titled "Backend Engineer" in the same city, both from
        "Unknown company", must not be merged.
        """
        words = [w for w in normalize_key_text(self.company).split() if w not in _LEGAL_SUFFIXES]
        return bool(words) and " ".join(words) not in _PLACEHOLDER_COMPANIES

    def fuzzy_key(self) -> str:
        """Key for fuzzy dedupe across sources: ``"<company>|<title>|<city>"``.

        * company: ``normalize_key_text`` then legal suffix words removed
          (inc, ltd, llc, sa, sas, sarl, gmbh, bv, plc, corp, co, ag, srl);
        * title: gender markers such as "(m/f/d)", "H/F" removed, then
          ``normalize_key_text``;
        * city: the part of ``location`` before the first comma, normalised.
        """
        company_words = [
            w for w in normalize_key_text(self.company).split() if w not in _LEGAL_SUFFIXES
        ]
        title = normalize_key_text(_GENDER_MARKERS.sub(" ", self.title))
        city = normalize_key_text(self.location.split(",")[0])
        return f"{' '.join(company_words)}|{title}|{city}"


class FilteredOut(BaseModel):
    """A job rejected by the hard filter, with a short human-readable reason."""

    job: Job
    reason: str  # e.g. "excluded company: acme", "too old: 45 days > 30"


class PrerankedJob(BaseModel):
    """A job that survived pre-ranking, with its cheap 0.0-1.0 relevance score."""

    job: Job
    prerank_score: float = Field(ge=0.0, le=1.0)


# --------------------------------------------------------------------------- #
# Profile (mirrors profiles/<name>/profile.yaml)
# --------------------------------------------------------------------------- #

_YAML_MODEL = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SkillsConfig(BaseModel):
    model_config = _YAML_MODEL

    must_have: list[str] = Field(default_factory=list)
    nice_to_have: list[str] = Field(default_factory=list)


class SalaryRequirement(BaseModel):
    model_config = _YAML_MODEL

    amount: float = Field(gt=0)
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    period: SalaryPeriod = SalaryPeriod.YEAR


class ExcludeConfig(BaseModel):
    model_config = _YAML_MODEL

    companies: list[str] = Field(default_factory=list)  # case-insensitive substring of company
    keywords: list[str] = Field(default_factory=list)  # whole word, title or description


class NotifyConfig(BaseModel):
    """Which delivery channels to use. Credentials live in .env, never here."""

    model_config = _YAML_MODEL

    email: bool = False
    telegram: bool = False
    telegram_top_n: int = Field(default=10, ge=1, le=50)


#: Value types allowed in ``SourceConfig.options`` (source-specific knobs).
SourceOptionValue = str | int | float | bool | list[str]


class SourceConfig(BaseModel):
    """Per-source settings under ``sources.<source_name>`` in profile.yaml."""

    model_config = _YAML_MODEL

    enabled: bool | None = None  # None -> use Source.enabled_by_default
    search_terms: list[str] = Field(default_factory=list)  # empty -> profile.target_titles
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")  # None -> countries[0]
    location: str | None = None  # free-text location passed to the site's search
    max_results: int = Field(default=50, ge=1, le=1000)
    options: dict[str, SourceOptionValue] = Field(default_factory=dict)


class Profile(BaseModel):
    """A person's search preferences. ``extra="forbid"`` so typos are caught.

    ``name`` is not read from the YAML file: the profile loader sets it from the
    directory name. Empty lists mean "no restriction" for filters.
    """

    model_config = _YAML_MODEL

    name: str = ""
    target_titles: list[str] = Field(min_length=1)
    seniority: list[Seniority] = Field(default_factory=list)  # acceptable levels; [] = any
    years_experience: int | None = Field(default=None, ge=0, le=60)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)
    locations: list[str] = Field(default_factory=list)  # cities/regions for onsite/hybrid
    countries: list[str] = Field(default_factory=list)  # ISO alpha-2, upper-case
    remote_from: str | None = None  # ISO alpha-2 country you work from; None = feature off
    # True: a remote job must be open to remote_from itself; being open to one of `countries`
    # (relocation or local work rights) is not enough. Rules only: the AI never sees it.
    strict_remote: bool = False
    remote_types: list[RemoteType] = Field(
        default_factory=lambda: [RemoteType.REMOTE, RemoteType.HYBRID, RemoteType.ONSITE]
    )
    languages: list[str] = Field(default_factory=list)  # ISO 639-1 the person can work in
    contract_types: list[ContractType] = Field(default_factory=list)  # [] = any
    min_salary: SalaryRequirement | None = None
    exclude: ExcludeConfig = Field(default_factory=ExcludeConfig)
    dealbreakers: list[str] = Field(default_factory=list)  # free text, judged by the AI
    max_job_age_days: int = Field(default=30, ge=1, le=365)
    prerank_top_k: int = Field(default=40, ge=1, le=500)
    results_per_digest: int = Field(default=20, ge=1, le=200)
    sources: dict[str, SourceConfig] = Field(default_factory=dict)
    notify: NotifyConfig = Field(default_factory=NotifyConfig)

    @field_validator("countries")
    @classmethod
    def _countries_upper(cls, value: list[str]) -> list[str]:
        out = [c.strip().upper() for c in value]
        for code in out:
            if len(code) != 2 or not code.isalpha():
                raise ValueError(f"country must be an ISO 3166-1 alpha-2 code, got {code!r}")
        return out

    @field_validator("remote_from")
    @classmethod
    def _remote_from_upper(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        code = value.strip().upper()
        if len(code) != 2 or not code.isalpha():
            raise ValueError(f"remote_from must be an ISO 3166-1 alpha-2 code, got {code!r}")
        return code

    @field_validator("languages")
    @classmethod
    def _languages_lower(cls, value: list[str]) -> list[str]:
        out = [lang.strip().lower() for lang in value]
        for code in out:
            if len(code) != 2 or not code.isalpha():
                raise ValueError(f"language must be an ISO 639-1 code, got {code!r}")
        return out

    def source_config(self, source_name: str) -> SourceConfig:
        """Config for one source; a default ``SourceConfig()`` if not in the YAML."""
        return self.sources.get(source_name, SourceConfig())

    def search_terms_for(self, source_name: str) -> list[str]:
        """The source's ``search_terms`` if set, else ``target_titles``."""
        return self.source_config(source_name).search_terms or list(self.target_titles)

    def country_for(self, source_name: str) -> str | None:
        """The source's ``country`` if set, else the first of ``countries``, else None."""
        configured = self.source_config(source_name).country
        if configured:
            return configured
        return self.countries[0] if self.countries else None


#: Profile fields the AI actually sees (``scoring.prompt._preferences_block``). Only these
#: and the CV text go into the profile hash; a test keeps the two lists in step.
PROFILE_HASH_FIELDS: Final = frozenset(
    {
        "target_titles",
        "seniority",
        "years_experience",
        "skills",
        "locations",
        "countries",
        "remote_from",
        "remote_types",
        "languages",
        "contract_types",
        "min_salary",
        "dealbreakers",
    }
)


def compute_profile_hash(profile: Profile, cv_text: str) -> str:
    """SHA-256 (first 16 hex chars) of the CV text plus the profile fields sent to the AI.

    Part of the LLM cache key. Changing the CV or anything the AI sees
    (titles, skills, seniority, dealbreakers, ...) invalidates cached scores;
    changing exclusions, sources, notifications or digest size does not.
    """
    relevant = profile.model_dump(mode="json", include=set(PROFILE_HASH_FIELDS))
    payload = json.dumps(relevant, sort_keys=True, ensure_ascii=False) + "\n---\n" + cv_text
    return _sha256_hex(payload)[:16]


class ProfilePaths(BaseModel):
    """Every on-disk location belonging to one profile (see ARCHITECTURE.md)."""

    root: Path  # profiles/<name>/
    cv: Path  # profiles/<name>/cv.md
    profile_yaml: Path  # profiles/<name>/profile.yaml
    env: Path  # profiles/<name>/.env (may not exist)
    data_dir: Path  # profiles/<name>/data/
    db: Path  # profiles/<name>/data/jobs.db
    llm_cache_db: Path  # profiles/<name>/data/llm_cache.db
    reports_dir: Path  # profiles/<name>/reports/
    answers: Path  # profiles/<name>/answers.yaml (private; used by `job-scout apply`)
    browser_dir: Path  # profiles/<name>/data/browser/ (persistent browser profile)

    @classmethod
    def for_root(cls, root: Path) -> ProfilePaths:
        data = root / "data"
        return cls(
            root=root,
            cv=root / "cv.md",
            profile_yaml=root / "profile.yaml",
            env=root / ".env",
            data_dir=data,
            db=data / "jobs.db",
            llm_cache_db=data / "llm_cache.db",
            reports_dir=root / "reports",
            answers=root / "answers.yaml",
            browser_dir=data / "browser",
        )


class LoadedProfile(BaseModel):
    """A validated profile plus its CV text and paths, as returned by the loader.

    ``cv_text`` must never be logged or printed in full.
    """

    profile: Profile
    cv_text: str = Field(repr=False)
    paths: ProfilePaths

    @property
    def profile_hash(self) -> str:
        return compute_profile_hash(self.profile, self.cv_text)


# --------------------------------------------------------------------------- #
# Settings (mirrors profiles/<name>/.env, merged with the process environment)
# --------------------------------------------------------------------------- #


class Settings(BaseModel):
    """Runtime settings from the profile's .env (process environment wins).

    Secrets are ``SecretStr`` so they never appear in ``repr`` or logs.
    ``api_key`` holds the key for the selected provider only.
    """

    model_config = ConfigDict(extra="forbid")

    provider: ProviderName = ProviderName.MOCK
    model: str = DEFAULT_MODELS[ProviderName.MOCK]
    api_key: SecretStr | None = None
    api_base: str | None = None  # OLLAMA_API_BASE (default http://localhost:11434) or custom
    claude_cli_path: str | None = None  # CLAUDE_CLI_PATH: the `claude` binary (default: PATH)
    max_cost_usd_per_run: float | None = Field(default=None, ge=0)  # stop scoring above this

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_to: str | None = None  # comma-separated list allowed
    smtp_starttls: bool = True

    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    @property
    def email_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_from and self.smtp_to)

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #


class ScoreResult(BaseModel):
    """The validated JSON object the AI returns for one job.

    Unknown extra keys are ignored (lenient); missing or wrongly typed required
    keys are errors (strict), which triggers the single retry in the scorer.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    score: int = Field(ge=0, le=100)
    fit_summary: str = Field(min_length=1, max_length=600)  # exactly 2 sentences requested
    matched_skills: list[str] = Field(default_factory=list, max_length=20)
    missing_skills: list[str] = Field(default_factory=list, max_length=20)
    red_flags: list[str] = Field(default_factory=list, max_length=10)
    seniority_match: SeniorityMatch = SeniorityMatch.UNCLEAR

    @property
    def tier(self) -> Tier:
        return tier_for_score(self.score)


class CacheKey(BaseModel):
    """Key of the LLM score cache: (job hash, profile hash, model, prompt version)."""

    model_config = ConfigDict(frozen=True)

    job_hash: str  # Job.content_hash()
    profile_hash: str  # compute_profile_hash(...)
    model: str  # Settings.model, e.g. "anthropic/claude-haiku-4-5"
    prompt_version: str  # scoring.prompt.PROMPT_VERSION

    def digest(self) -> str:
        """Single string primary key: SHA-256 hex of the four parts joined by '|'."""
        return _sha256_hex("|".join([self.job_hash, self.profile_hash, self.model, self.prompt_version]))


class ScoredJob(BaseModel):
    """A job with its AI score and the provenance of that score."""

    job: Job
    result: ScoreResult
    model: str
    profile_hash: str
    prompt_version: str
    prerank_score: float = Field(default=0.0, ge=0.0, le=1.0)
    scored_at: datetime = Field(default_factory=utcnow)
    cached: bool = False  # True if served from the LLM cache (no tokens spent)

    @property
    def tier(self) -> Tier:
        return self.result.tier


# --------------------------------------------------------------------------- #
# LLM layer
# --------------------------------------------------------------------------- #


class TokenUsage(BaseModel):
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def __add__(self, other: TokenUsage) -> TokenUsage:
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            completion_tokens=self.completion_tokens + other.completion_tokens,
        )


class LLMResponse(BaseModel):
    text: str  # raw model output (JSON text when json_mode=True)
    model: str  # model actually used, LiteLLM form
    usage: TokenUsage = Field(default_factory=TokenUsage)
    cost_usd: float | None = None  # None when the price is unknown


class LLMProvider(Protocol):
    """Anything that can complete a (system, user) prompt pair.

    Implementations: ``llm.litellm_provider.LiteLLMProvider`` and
    ``llm.mock_provider.MockProvider``. ``complete`` raises ``LLMError`` on any
    failure (network, auth, rate limit after retries); the message must never
    contain the API key.
    """

    @property
    def name(self) -> str:
        """Provider name, a ``ProviderName`` value such as "openai" or "mock"."""
        ...

    @property
    def model(self) -> str:
        """LiteLLM model string, e.g. "openai/gpt-4o-mini"."""
        ...

    def complete(self, system: str, user: str, *, json_mode: bool = False) -> LLMResponse: ...


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #


class SourceHealth(BaseModel):
    name: str
    status: HealthStatus
    message: str = ""  # one line, shown by `job-scout sources`
    checked_at: datetime = Field(default_factory=utcnow)
    latency_ms: int | None = None
    sample_count: int | None = None  # jobs returned by the probe request


class SourceRunResult(BaseModel):
    """Outcome of one source during a run (recorded in ``RunStats``)."""

    name: str
    ok: bool
    job_count: int = 0
    error: str | None = None  # short message, no traceback
    duration_s: float = 0.0


@runtime_checkable
class Source(Protocol):
    """A job source plugin. One module per source in ``job_scout/sources/``.

    Each module exposes a module-level ``SOURCE`` instance; the registry finds it.
    Declare the attributes as plain class attributes, e.g. ``name = "remotive"``.

    * ``name``: unique, lower-case, ``[a-z0-9_]+``; used in profile.yaml and CLI.
    * ``enabled_by_default``: False for sources that are flagged off.
    * ``disabled_reason``: one line explaining why it is off by default, else None.
    * ``fetch``: returns at most ``limit`` jobs. May raise ``SourceError`` (or
      any exception); the registry catches it, logs a warning and continues.
      Never prompts, never logs in, never bypasses anti-bot measures.
    * ``health_check``: one small live request; must never raise.
    """

    @property
    def name(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def enabled_by_default(self) -> bool: ...

    @property
    def disabled_reason(self) -> str | None: ...

    def fetch(self, profile: Profile, limit: int) -> list[Job]: ...

    def health_check(self) -> SourceHealth: ...


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #


class JobQuery(BaseModel):
    """Filters for ``Storage.list_jobs`` (used by `job-scout list` and the digest)."""

    statuses: list[JobStatus] | None = None  # None = any status
    min_score: int | None = Field(default=None, ge=0, le=100)
    scored_only: bool = True
    run_id: int | None = None  # only jobs scored in this run
    limit: int = Field(default=50, ge=1, le=10_000)


class JobRecord(BaseModel):
    """A stored job with its current status and latest score (if any)."""

    job: Job
    status: JobStatus = JobStatus.NEW
    status_note: str | None = None
    first_seen_at: datetime
    scored: ScoredJob | None = None


class RunStats(BaseModel):
    """Counters for one `job-scout run`, persisted in the ``runs`` table."""

    run_id: int | None = None  # assigned by Storage.start_run
    profile: str
    started_at: datetime = Field(default_factory=utcnow)
    finished_at: datetime | None = None
    dry_run: bool = False
    provider: str = ProviderName.MOCK.value
    model: str = DEFAULT_MODELS[ProviderName.MOCK]
    sources: list[SourceRunResult] = Field(default_factory=list)
    fetched: int = 0  # total jobs returned by all sources
    new_jobs: int = 0  # after dedupe (in-batch and against already-seen jobs)
    filtered_out: int = 0
    preranked: int = 0  # jobs sent to AI scoring (<= prerank_top_k)
    scored: int = 0  # successful scores (including cache hits)
    cache_hits: int = 0
    scoring_failures: int = 0  # jobs that could not be scored (failed or left for the next run)
    scoring_error: str | None = None  # first failure reason, one line, with its hint
    llm_calls: int = 0  # attempted AI calls, including failed ones
    llm_failures: int = 0  # attempted AI calls that failed
    usage: TokenUsage = Field(default_factory=TokenUsage)
    cost_usd: float | None = None
    digest_html: str | None = None  # path as string
    digest_md: str | None = None
    digest_unchanged: bool = False  # True: nothing new was scored, so latest.* was kept as is


class Storage(Protocol):
    """Per-profile persistence. Implementation: ``storage.SQLiteStorage``.

    All methods raise ``StorageError`` on database failures. "Seen" means fully
    processed for this profile (filtered out, cut by pre-rank, or scored);
    jobs whose scoring failed stay unseen so the next run retries them.
    """

    def close(self) -> None: ...

    def upsert_jobs(self, jobs: Sequence[Job]) -> int:
        """Insert new jobs or refresh existing ones; return how many were new."""
        ...

    def seen_job_ids(self, job_ids: Iterable[str]) -> set[str]:
        """Return the subset of ``job_ids`` already marked seen."""
        ...

    def seen_fuzzy_keys(self, keys: Iterable[str], since: datetime | None = None) -> set[str]:
        """Return the subset of ``Job.fuzzy_key()`` values belonging to seen jobs.

        With ``since``, only jobs first seen at or after that time count.
        """
        ...

    def mark_seen(self, job_id: str, outcome: SeenOutcome, reason: str | None = None) -> None: ...

    def save_score(self, scored: ScoredJob, run_id: int | None) -> None: ...

    def get_score(self, job_id: str) -> ScoredJob | None:
        """Latest score for a job (any model), or None."""
        ...

    def get_job(self, job_id: str) -> Job | None: ...

    def resolve_job_id(self, id_or_prefix: str) -> str:
        """Full job id from an id or unique prefix (min 4 chars).

        Raises ``JobNotFoundError`` if no job or more than one job matches.
        """
        ...

    def get_status(self, job_id: str) -> JobStatus:
        """Current status; ``NEW`` if never set. Raises ``JobNotFoundError``."""
        ...

    def set_status(self, job_id: str, status: JobStatus, note: str | None = None) -> None:
        """Set status (raises ``JobNotFoundError`` for unknown ids)."""
        ...

    def list_jobs(self, query: JobQuery) -> list[JobRecord]:
        """Matching jobs sorted by score desc (unscored last), then first_seen_at desc."""
        ...

    def start_run(self, stats: RunStats) -> int:
        """Insert a run row and return its id."""
        ...

    def finish_run(self, stats: RunStats) -> None:
        """Update the run row identified by ``stats.run_id``."""
        ...

    def latest_run(self) -> RunStats | None: ...


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #


class JobScoutError(Exception):
    """Base for user-facing errors. The CLI prints ``message`` (+ ``hint``), no traceback."""

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint

    def __str__(self) -> str:
        return self.message if self.hint is None else f"{self.message}\nHint: {self.hint}"


class ProfileError(JobScoutError):
    """Profile missing, invalid YAML, schema violation, missing or empty cv.md."""


class ApplyError(JobScoutError):
    """The apply assistant cannot continue (missing extra, bad answers.yaml, no browser)."""


class PdfRenderError(JobScoutError):
    """A PDF could not be produced (the optional browser is missing or failed)."""


class ConfigError(JobScoutError):
    """Invalid .env / settings, unknown provider, missing API key, unknown source."""


class SourceError(JobScoutError):
    """A source failed (HTTP error after retries, robots.txt disallow, parse failure)."""

    def __init__(self, source: str, message: str, *, hint: str | None = None) -> None:
        super().__init__(f"[{source}] {message}", hint=hint)
        self.source = source


class LLMError(JobScoutError):
    """The AI provider failed (auth, network, rate limit after retries, budget).

    ``fatal`` is True when retrying other jobs cannot help (rejected API key,
    unknown model): the scoring loop stops calling the provider.
    """

    def __init__(self, message: str, *, hint: str | None = None, fatal: bool = False) -> None:
        super().__init__(message, hint=hint)
        self.fatal = fatal


class ScoreParseError(LLMError):
    """The AI answer was not valid JSON or did not match ``ScoreResult``."""


class StorageError(JobScoutError):
    """SQLite failure (locked, corrupt, unwritable path)."""


class JobNotFoundError(StorageError):
    """No stored job matches the given id or prefix (or the prefix is ambiguous)."""


class NotifyError(JobScoutError):
    """Email or Telegram delivery failed. Never fatal for a run."""
