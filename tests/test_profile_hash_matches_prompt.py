"""The profile hash must change exactly when what the AI sees changes."""

from __future__ import annotations

from typing import Any, ClassVar

import pytest

from job_scout.interfaces import (
    ContractType,
    ExcludeConfig,
    NotifyConfig,
    Profile,
    RemoteType,
    SalaryRequirement,
    Seniority,
    SkillsConfig,
    SourceConfig,
    compute_profile_hash,
)
from job_scout.scoring.prompt import _preferences_block

MUTATIONS: dict[str, Any] = {
    "name": "renamed",
    "target_titles": ["Something Else"],
    "seniority": [Seniority.SENIOR],
    "years_experience": 11,
    "skills": SkillsConfig(must_have=["Rust"], nice_to_have=["Go"]),
    "locations": ["Lyon"],
    "countries": ["DE"],
    "remote_from": "MA",
    "strict_remote": True,
    "remote_types": [RemoteType.REMOTE],
    "languages": ["de"],
    "contract_types": [ContractType.FREELANCE],
    "min_salary": SalaryRequirement(amount=123456),
    "exclude": ExcludeConfig(companies=["Evil Corp"], keywords=["intern"]),
    "dealbreakers": ["night shifts"],
    "max_job_age_days": 3,
    "prerank_top_k": 7,
    "results_per_digest": 5,
    "sources": {"remotive": SourceConfig(enabled=False)},
    "notify": NotifyConfig(email=True),
}


class TestHashMatchesPrompt:
    ALL_FIELDS: ClassVar[set[str]] = set(Profile.model_fields)

    def test_every_profile_field_has_a_mutation(self) -> None:
        # A new Profile field forces a decision: does the AI see it? Then it must be hashed.
        assert set(MUTATIONS) == self.ALL_FIELDS

    @pytest.mark.parametrize("field", sorted(MUTATIONS))
    def test_hash_changes_iff_the_prompt_changes(self, sample_profile: Profile, field: str) -> None:
        mutated = sample_profile.model_copy(deep=True)
        setattr(mutated, field, MUTATIONS[field])
        prompt_changed = _preferences_block(mutated) != _preferences_block(sample_profile)
        hash_changed = compute_profile_hash(mutated, "cv") != compute_profile_hash(
            sample_profile, "cv"
        )
        assert hash_changed == prompt_changed, field

    def test_exclusions_and_sources_keep_cached_scores(self, sample_profile: Profile) -> None:
        other = sample_profile.model_copy(deep=True)
        other.exclude = ExcludeConfig(companies=["Evil Corp"])
        other.sources = {"remotive": SourceConfig(enabled=False)}
        assert compute_profile_hash(other, "cv") == compute_profile_hash(sample_profile, "cv")
