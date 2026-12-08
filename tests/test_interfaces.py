"""Tests for the helpers and validators in ``job_scout.interfaces``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from job_scout.interfaces import (
    TIER_GOOD_MIN,
    TIER_STRETCH_MIN,
    TIER_STRONG_MIN,
    ConfigError,
    Job,
    JobNotFoundError,
    JobScoutError,
    Profile,
    ScoreResult,
    SkillsConfig,
    SourceError,
    StorageError,
    Tier,
    TokenUsage,
    canonicalize_url,
    compute_job_id,
    compute_profile_hash,
    normalize_key_text,
    tier_for_score,
)

MakeJob = Callable[..., Job]


class TestCanonicalizeUrl:
    def test_documented_example(self) -> None:
        url = "HTTP://www.Example.com/jobs/42/?utm_source=x&b=2&a=1#top"
        assert canonicalize_url(url) == "https://example.com/jobs/42?a=1&b=2"

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("  https://example.com/a  ", "https://example.com/a"),
            ("http://example.com/a", "https://example.com/a"),
            ("https://example.com", "https://example.com/"),
            ("https://example.com/", "https://example.com/"),
            ("https://example.com/a/", "https://example.com/a"),
            ("https://example.com:443/a", "https://example.com/a"),
            ("http://example.com:80/a", "https://example.com/a"),
            ("https://example.com:8080/a", "https://example.com:8080/a"),
            ("https://user:pw@example.com/a", "https://example.com/a"),
            ("https://www.example.com/a#frag", "https://example.com/a"),
            ("https://example.com/a?b=&c=1", "https://example.com/a?c=1"),
            ("https://example.com/a?UTM_Medium=x&REF=y&id=7", "https://example.com/a?id=7"),
            ("https://example.com/a?z=1&a=2&a=1", "https://example.com/a?a=1&a=2&z=1"),
        ],
    )
    def test_rules(self, raw: str, expected: str) -> None:
        assert canonicalize_url(raw) == expected

    def test_idempotent(self) -> None:
        once = canonicalize_url("HTTP://www.Example.com/x/?b=2&a=1&utm_x=1")
        assert canonicalize_url(once) == once


class TestJobId:
    def test_stable_and_16_hex_chars(self) -> None:
        job_id = compute_job_id("https://example.com/jobs/1")
        assert len(job_id) == 16
        assert int(job_id, 16) >= 0
        assert job_id == compute_job_id("https://example.com/jobs/1")

    def test_same_for_equivalent_urls(self) -> None:
        a = compute_job_id("http://www.example.com/jobs/1/?utm_campaign=z")
        b = compute_job_id("https://example.com/jobs/1")
        assert a == b

    def test_differs_for_different_urls(self) -> None:
        assert compute_job_id("https://example.com/1") != compute_job_id("https://example.com/2")

    def test_job_overwrites_supplied_id(self, make_job: MakeJob) -> None:
        job = make_job(url="https://example.com/jobs/9", job_id="bogus")
        assert job.job_id == compute_job_id("https://example.com/jobs/9")


class TestNormalizeKeyText:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Café  Ingénieur!", "cafe ingenieur"),
            ("  C++ / .NET ", "c net"),
            ("Straße", "strasse"),
            ("", ""),
        ],
    )
    def test_cases(self, raw: str, expected: str) -> None:
        assert normalize_key_text(raw) == expected


class TestFuzzyKey:
    def test_basic_shape(self, make_job: MakeJob) -> None:
        job = make_job(title="Data Engineer", company="Acme Corp", location="Paris, France")
        assert job.fuzzy_key() == "acme|data engineer|paris"

    def test_legal_suffixes_removed(self, make_job: MakeJob) -> None:
        job = make_job(company="Société Générale SA")
        assert job.fuzzy_key().split("|")[0] == "societe generale"

    def test_gender_markers_removed(self, make_job: MakeJob) -> None:
        a = make_job(title="Développeur Python (H/F)")
        b = make_job(title="Developpeur Python")
        c = make_job(title="Python Developer (m/f/d)")
        assert a.fuzzy_key().split("|")[1] == b.fuzzy_key().split("|")[1]
        assert c.fuzzy_key().split("|")[1] == "python developer"

    def test_city_is_part_before_first_comma(self, make_job: MakeJob) -> None:
        assert make_job(location="Lyon, Auvergne-Rhône-Alpes").fuzzy_key().endswith("|lyon")
        assert make_job(location="").fuzzy_key().endswith("|")

    def test_equal_across_sources(self, make_job: MakeJob) -> None:
        a = make_job(source="a", url="https://a.example/1")
        b = make_job(source="b", url="https://b.example/2")
        assert a.fuzzy_key() == b.fuzzy_key()


class TestContentHash:
    def test_stable_and_sensitive(self, make_job: MakeJob) -> None:
        job = make_job(url="https://example.com/x")
        same = make_job(url="https://example.com/y")  # url is not part of the hash
        assert job.content_hash() == same.content_hash()
        assert len(job.content_hash()) == 16
        changed = make_job(description="Something else entirely")
        assert changed.content_hash() != job.content_hash()


class TestTiers:
    @pytest.mark.parametrize(
        ("score", "tier"),
        [
            (100, Tier.STRONG),
            (TIER_STRONG_MIN, Tier.STRONG),
            (TIER_STRONG_MIN - 1, Tier.GOOD),
            (TIER_GOOD_MIN, Tier.GOOD),
            (TIER_GOOD_MIN - 1, Tier.STRETCH),
            (TIER_STRETCH_MIN, Tier.STRETCH),
            (TIER_STRETCH_MIN - 1, Tier.LOW),
            (0, Tier.LOW),
        ],
    )
    def test_boundaries(self, score: int, tier: Tier) -> None:
        assert tier_for_score(score) is tier

    def test_score_result_tier(self) -> None:
        result = ScoreResult(score=72, fit_summary="Good fit. Skills match.")
        assert result.tier is Tier.GOOD


class TestProfileHash:
    def test_stable(self, sample_profile: Profile) -> None:
        assert compute_profile_hash(sample_profile, "cv") == compute_profile_hash(
            sample_profile, "cv"
        )
        assert len(compute_profile_hash(sample_profile, "cv")) == 16

    def test_cv_changes_hash(self, sample_profile: Profile) -> None:
        assert compute_profile_hash(sample_profile, "a") != compute_profile_hash(
            sample_profile, "b"
        )

    def test_ai_visible_field_changes_hash(self, sample_profile: Profile) -> None:
        other = sample_profile.model_copy(deep=True)
        other.skills = SkillsConfig(must_have=["Rust"])
        assert compute_profile_hash(other, "cv") != compute_profile_hash(sample_profile, "cv")

    def test_ignored_fields_do_not_change_hash(self, sample_profile: Profile) -> None:
        other = sample_profile.model_copy(deep=True)
        other.name = "other"
        other.results_per_digest = 5
        other.prerank_top_k = 7
        other.max_job_age_days = 3
        assert compute_profile_hash(other, "cv") == compute_profile_hash(sample_profile, "cv")


class TestJobCoercions:
    def test_country_language_currency(self, make_job: MakeJob) -> None:
        job = make_job(country="fr", language="FR", salary_currency="eur")
        assert (job.country, job.language, job.salary_currency) == ("FR", "fr", "EUR")

    def test_invalid_values_become_none(self, make_job: MakeJob) -> None:
        job = make_job(country="France", language="fra", salary_currency="EU")
        assert job.country is None
        assert job.language is None
        assert job.salary_currency is None

    def test_naive_datetimes_are_utc(self, make_job: MakeJob) -> None:
        job = make_job(posted_at=datetime(2025, 1, 1, 12, 0))
        assert job.posted_at == datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

    def test_aware_datetimes_converted_to_utc(self, make_job: MakeJob) -> None:
        tz = timezone(timedelta(hours=2))
        job = make_job(posted_at=datetime(2025, 1, 1, 12, 0, tzinfo=tz))
        assert job.posted_at == datetime(2025, 1, 1, 10, 0, tzinfo=UTC)

    def test_rejects_non_http_url(self, make_job: MakeJob) -> None:
        with pytest.raises(ValidationError):
            make_job(url="ftp://example.com/x")

    def test_description_truncated(self, make_job: MakeJob) -> None:
        assert len(make_job(description="x" * 30_000).description) == 20_000


class TestProfileValidation:
    def test_countries_upper_cased(self) -> None:
        profile = Profile(target_titles=["x"], countries=["fr", " ma "])
        assert profile.countries == ["FR", "MA"]

    def test_bad_country_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Profile(target_titles=["x"], countries=["FRA"])

    def test_languages_lower_cased_and_validated(self) -> None:
        assert Profile(target_titles=["x"], languages=["EN"]).languages == ["en"]
        with pytest.raises(ValidationError):
            Profile(target_titles=["x"], languages=["english"])

    def test_source_helpers(self, sample_profile: Profile) -> None:
        assert sample_profile.search_terms_for("anything") == ["Data Engineer"]
        assert sample_profile.country_for("anything") == "FR"
        assert Profile(target_titles=["x"]).country_for("s") is None


class TestErrorsAndUsage:
    def test_str_with_and_without_hint(self) -> None:
        assert str(JobScoutError("boom")) == "boom"
        assert str(JobScoutError("boom", hint="fix it")) == "boom\nHint: fix it"

    def test_source_error_prefix(self) -> None:
        err = SourceError("remotive", "HTTP 503")
        assert err.message == "[remotive] HTTP 503"
        assert err.source == "remotive"

    def test_hierarchy(self) -> None:
        assert issubclass(JobNotFoundError, StorageError)
        assert issubclass(StorageError, JobScoutError)
        assert issubclass(ConfigError, JobScoutError)

    def test_token_usage_add(self) -> None:
        total = TokenUsage(prompt_tokens=1, completion_tokens=2) + TokenUsage(prompt_tokens=3)
        assert (total.prompt_tokens, total.completion_tokens, total.total_tokens) == (4, 2, 6)


class TestRemoteFrom:
    def test_default_is_off(self) -> None:
        assert Profile(target_titles=["x"]).remote_from is None

    def test_upper_cased_and_stripped(self) -> None:
        assert Profile(target_titles=["x"], remote_from=" ma ").remote_from == "MA"

    def test_blank_means_off(self) -> None:
        assert Profile(target_titles=["x"], remote_from="  ").remote_from is None

    @pytest.mark.parametrize("value", ["MAR", "M", "1A", "Morocco"])
    def test_bad_code_rejected(self, value: str) -> None:
        with pytest.raises(ValidationError):
            Profile(target_titles=["x"], remote_from=value)

    def test_is_part_of_the_profile_hash(self, sample_profile: Profile) -> None:
        other = sample_profile.model_copy(update={"remote_from": "MA"})
        assert compute_profile_hash(other, "cv") != compute_profile_hash(sample_profile, "cv")
