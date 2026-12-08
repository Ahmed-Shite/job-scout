"""Tests for ``job_scout.filters``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from job_scout.filters import apply_hard_filters, check_job
from job_scout.interfaces import (
    ContractType,
    ExcludeConfig,
    Job,
    Profile,
    RemoteType,
    SalaryPeriod,
    SalaryRequirement,
)

MakeJob = Callable[..., Job]
NOW = datetime(2025, 6, 15, 12, 0, tzinfo=UTC)


def profile(**overrides: object) -> Profile:
    data: dict[str, object] = {"target_titles": ["Data Engineer"]}
    data.update(overrides)
    return Profile.model_validate(data)


class TestPassing:
    def test_clean_job_passes(self, make_job: MakeJob, sample_profile: Profile) -> None:
        assert check_job(make_job(), sample_profile, NOW) is None

    def test_unknown_data_never_excludes(self, make_job: MakeJob) -> None:
        strict = profile(
            countries=["FR"],
            languages=["fr"],
            contract_types=[ContractType.FULL_TIME],
            remote_types=[RemoteType.REMOTE],
            locations=["Lyon"],
            min_salary=SalaryRequirement(amount=50000, currency="EUR"),
        )
        job = make_job(location="", description="")
        assert check_job(job, strict, NOW) is None

    def test_empty_profile_lists_mean_no_restriction(self, make_job: MakeJob) -> None:
        loose = profile(remote_types=[])
        job = make_job(remote_type=RemoteType.ONSITE, country="JP", language="ja")
        assert check_job(job, loose, NOW) is None


class TestExcludedCompany:
    def test_case_insensitive_substring(self, make_job: MakeJob) -> None:
        p = profile(exclude=ExcludeConfig(companies=["acme"]))
        assert check_job(make_job(company="ACME Corp"), p, NOW) == "excluded company: acme"

    def test_no_match(self, make_job: MakeJob) -> None:
        p = profile(exclude=ExcludeConfig(companies=["globex", "  "]))
        assert check_job(make_job(company="Acme"), p, NOW) is None


class TestExcludedKeyword:
    def test_whole_word_in_title_or_description(self, make_job: MakeJob) -> None:
        p = profile(exclude=ExcludeConfig(keywords=["php"]))
        assert check_job(make_job(title="PHP Developer"), p, NOW) == "excluded keyword: php"
        assert (
            check_job(make_job(description="We use Java, PHP."), p, NOW) == "excluded keyword: php"
        )

    def test_partial_word_does_not_match(self, make_job: MakeJob) -> None:
        p = profile(exclude=ExcludeConfig(keywords=["php"]))
        assert check_job(make_job(description="phpstorm users welcome"), p, NOW) is None

    def test_keyword_with_symbols(self, make_job: MakeJob) -> None:
        p = profile(exclude=ExcludeConfig(keywords=["C++", " "]))
        assert check_job(make_job(description="Strong C++ skills"), p, NOW) == (
            "excluded keyword: C++"
        )
        assert check_job(make_job(description="Strong C# skills"), p, NOW) is None

    def test_company_rule_runs_before_keyword_rule(self, make_job: MakeJob) -> None:
        p = profile(exclude=ExcludeConfig(companies=["acme"], keywords=["python"]))
        assert check_job(make_job(), p, NOW) == "excluded company: acme"


class TestTooOld:
    def test_old_job_rejected(self, make_job: MakeJob) -> None:
        p = profile(max_job_age_days=30)
        job = make_job(posted_at=NOW - timedelta(days=45))
        assert check_job(job, p, NOW) == "too old: 45 days > 30"

    def test_boundary_and_recent_pass(self, make_job: MakeJob) -> None:
        p = profile(max_job_age_days=30)
        assert check_job(make_job(posted_at=NOW - timedelta(days=30)), p, NOW) is None
        assert check_job(make_job(posted_at=NOW - timedelta(days=1)), p, NOW) is None

    def test_unknown_date_passes(self, make_job: MakeJob) -> None:
        assert check_job(make_job(posted_at=None), profile(), NOW) is None

    def test_naive_now_is_treated_as_utc(self, make_job: MakeJob) -> None:
        job = make_job(posted_at=NOW - timedelta(days=45))
        naive = NOW.replace(tzinfo=None)
        assert check_job(job, profile(max_job_age_days=30), naive) == "too old: 45 days > 30"


class TestRemoteType:
    def test_unwanted_type_rejected(self, make_job: MakeJob) -> None:
        p = profile(remote_types=[RemoteType.REMOTE])
        job = make_job(remote_type=RemoteType.ONSITE)
        assert check_job(job, p, NOW) == "remote type onsite not wanted"

    def test_wanted_and_unknown_pass(self, make_job: MakeJob) -> None:
        p = profile(remote_types=[RemoteType.REMOTE])
        assert check_job(make_job(remote_type=RemoteType.REMOTE), p, NOW) is None
        assert check_job(make_job(remote_type=RemoteType.UNKNOWN), p, NOW) is None


class TestCountry:
    def test_wrong_country_rejected(self, make_job: MakeJob, sample_profile: Profile) -> None:
        job = make_job(country="DE")
        assert check_job(job, sample_profile, NOW) == "country DE not in profile"

    def test_right_unknown_or_unrestricted_pass(
        self, make_job: MakeJob, sample_profile: Profile
    ) -> None:
        assert check_job(make_job(country="FR"), sample_profile, NOW) is None
        assert check_job(make_job(country=None), sample_profile, NOW) is None
        assert check_job(make_job(country="DE"), profile(), NOW) is None


class TestLocation:
    def test_onsite_job_outside_locations_rejected(self, make_job: MakeJob) -> None:
        p = profile(locations=["Lyon"])
        job = make_job(location="Paris, France", remote_type=RemoteType.ONSITE)
        assert check_job(job, p, NOW) == "location Paris, France not in profile"

    def test_hybrid_also_checked(self, make_job: MakeJob) -> None:
        p = profile(locations=["Lyon"])
        job = make_job(location="Paris", remote_type=RemoteType.HYBRID)
        assert check_job(job, p, NOW) == "location Paris not in profile"

    def test_matching_location_passes_case_insensitively(self, make_job: MakeJob) -> None:
        p = profile(locations=["lyon", " "])
        job = make_job(location="LYON, France", remote_type=RemoteType.ONSITE)
        assert check_job(job, p, NOW) is None

    @pytest.mark.parametrize("remote_type", [RemoteType.REMOTE, RemoteType.UNKNOWN])
    def test_remote_and_unknown_not_checked(
        self, make_job: MakeJob, remote_type: RemoteType
    ) -> None:
        p = profile(locations=["Lyon"])
        assert check_job(make_job(location="Paris", remote_type=remote_type), p, NOW) is None

    def test_empty_job_location_passes(self, make_job: MakeJob) -> None:
        p = profile(locations=["Lyon"])
        assert check_job(make_job(location="", remote_type=RemoteType.ONSITE), p, NOW) is None


class TestLanguage:
    def test_wrong_language_rejected(self, make_job: MakeJob, sample_profile: Profile) -> None:
        assert (
            check_job(make_job(language="de"), sample_profile, NOW) == "language de not in profile"
        )

    def test_ok_unknown_or_unrestricted_pass(
        self, make_job: MakeJob, sample_profile: Profile
    ) -> None:
        assert check_job(make_job(language="fr"), sample_profile, NOW) is None
        assert check_job(make_job(language=None), sample_profile, NOW) is None
        assert check_job(make_job(language="de"), profile(), NOW) is None


class TestContract:
    def test_unwanted_contract_rejected(self, make_job: MakeJob) -> None:
        p = profile(contract_types=[ContractType.FULL_TIME])
        job = make_job(contract_type=ContractType.INTERNSHIP)
        assert check_job(job, p, NOW) == "contract internship not wanted"

    def test_wanted_unknown_and_unrestricted_pass(self, make_job: MakeJob) -> None:
        p = profile(contract_types=[ContractType.FULL_TIME])
        assert check_job(make_job(contract_type=ContractType.FULL_TIME), p, NOW) is None
        assert check_job(make_job(contract_type=ContractType.UNKNOWN), p, NOW) is None
        assert check_job(make_job(contract_type=ContractType.INTERNSHIP), profile(), NOW) is None


class TestSalary:
    def p(self) -> Profile:
        return profile(min_salary=SalaryRequirement(amount=50000, currency="EUR"))

    def test_below_minimum_rejected(self, make_job: MakeJob) -> None:
        job = make_job(salary_max=45000, salary_currency="EUR", salary_period=SalaryPeriod.YEAR)
        assert check_job(job, self.p(), NOW) == "salary below minimum"

    def test_uses_min_when_max_missing(self, make_job: MakeJob) -> None:
        job = make_job(salary_min=40000, salary_currency="EUR", salary_period=SalaryPeriod.YEAR)
        assert check_job(job, self.p(), NOW) == "salary below minimum"

    def test_max_above_minimum_passes(self, make_job: MakeJob) -> None:
        job = make_job(
            salary_min=40000,
            salary_max=60000,
            salary_currency="EUR",
            salary_period=SalaryPeriod.YEAR,
        )
        assert check_job(job, self.p(), NOW) is None

    def test_different_currency_or_period_not_checked(self, make_job: MakeJob) -> None:
        usd = make_job(salary_max=10, salary_currency="USD", salary_period=SalaryPeriod.YEAR)
        monthly = make_job(salary_max=10, salary_currency="EUR", salary_period=SalaryPeriod.MONTH)
        assert check_job(usd, self.p(), NOW) is None
        assert check_job(monthly, self.p(), NOW) is None

    def test_no_salary_data_passes(self, make_job: MakeJob) -> None:
        job = make_job(salary_currency="EUR", salary_period=SalaryPeriod.YEAR)
        assert check_job(job, self.p(), NOW) is None
        assert check_job(make_job(), self.p(), NOW) is None


class TestApplyHardFilters:
    def test_splits_kept_and_rejected_in_order(
        self, make_job: MakeJob, sample_profile: Profile
    ) -> None:
        good = make_job(title="Good")
        bad_country = make_job(title="Bad", country="DE")
        also_good = make_job(title="Also good")
        kept, rejected = apply_hard_filters([good, bad_country, also_good], sample_profile, now=NOW)
        assert kept == [good, also_good]
        assert len(rejected) == 1
        assert rejected[0].job == bad_country
        assert rejected[0].reason == "country DE not in profile"

    def test_default_now_is_current_time(self, make_job: MakeJob) -> None:
        old = make_job(posted_at=datetime.now(UTC) - timedelta(days=400))
        kept, rejected = apply_hard_filters([old], profile(max_job_age_days=365))
        assert kept == []
        assert rejected[0].reason.startswith("too old: ")

    def test_empty(self, sample_profile: Profile) -> None:
        assert apply_hard_filters([], sample_profile) == ([], [])
