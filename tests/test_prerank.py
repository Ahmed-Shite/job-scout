"""Tests for ``job_scout.prerank``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from job_scout.interfaces import Job, Profile, SkillsConfig
from job_scout.prerank import prerank, prerank_score

MakeJob = Callable[..., Job]


def profile(must: list[str], nice: list[str], titles: list[str] | None = None) -> Profile:
    return Profile(
        target_titles=titles or ["Data Engineer"],
        skills=SkillsConfig(must_have=must, nice_to_have=nice),
    )


class TestPrerankScore:
    def test_full_match_is_one(self, make_job: MakeJob, sample_profile: Profile) -> None:
        job = make_job(title="Data Engineer", description="Python and SQL with Airflow daily.")
        assert prerank_score(job, sample_profile) == 1.0

    def test_no_match_is_zero(self, make_job: MakeJob, sample_profile: Profile) -> None:
        job = make_job(title="Pastry Chef", description="Bake bread.")
        assert prerank_score(job, sample_profile) == 0.0

    def test_weighted_components(self, make_job: MakeJob) -> None:
        # title 1/1 * 0.40 + must 1/2 * 0.45 + nice 0/1 * 0.15 = 0.625
        p = profile(["Python", "Rust"], ["Airflow"])
        job = make_job(title="Data Engineer", description="We use Python.")
        assert prerank_score(job, p) == 0.625

    def test_partial_title_overlap(self, make_job: MakeJob) -> None:
        p = profile(["Python"], [], titles=["Senior Data Engineer"])
        job = make_job(title="Data Engineer", description="Python")
        # title 2/3 -> weights renormalised over title 0.40 + must 0.45
        expected = round((0.40 * (2 / 3) + 0.45 * 1) / 0.85, 4)
        assert prerank_score(job, p) == expected

    def test_best_target_title_wins(self, make_job: MakeJob) -> None:
        p = profile([], [], titles=["Pastry Chef", "Data Engineer"])
        assert prerank_score(make_job(title="Data Engineer", description=""), p) == 1.0

    def test_empty_skill_lists_are_dropped_and_weights_renormalised(
        self, make_job: MakeJob
    ) -> None:
        p = profile([], [])
        assert prerank_score(make_job(title="Data Engineer"), p) == 1.0
        assert prerank_score(make_job(title="Chef"), p) == 0.0

    def test_blank_skills_are_ignored(self, make_job: MakeJob) -> None:
        p = profile(["  ", "!!"], [])
        assert prerank_score(make_job(title="Data Engineer"), p) == 1.0

    def test_skill_matches_whole_phrases_only(self, make_job: MakeJob) -> None:
        p = profile(["SQL"], [])
        no = make_job(title="Chef", description="Uses PostgreSQL daily")
        yes = make_job(title="Chef", description="Uses SQL, daily")
        assert prerank_score(no, p) == 0.0
        assert prerank_score(yes, p) == round(0.45 / 0.85, 4) * 1.0

    def test_accents_and_case_are_normalised(self, make_job: MakeJob) -> None:
        p = profile(["Développement"], [])
        job = make_job(title="Chef", description="DEVELOPPEMENT logiciel")
        assert prerank_score(job, p) > 0.0

    def test_multiword_skill_and_title_text_count(self, make_job: MakeJob) -> None:
        p = profile(["machine learning"], [])
        job = make_job(title="Machine Learning Engineer", description="")
        assert prerank_score(job, p) > 0.5

    def test_rounded_to_four_decimals(self, make_job: MakeJob) -> None:
        p = profile(["a1", "b2", "c3"], [])
        job = make_job(title="Data Engineer", description="a1")
        score = prerank_score(job, p)
        assert score == round(score, 4)
        assert 0.0 <= score <= 1.0


class TestPrerank:
    def test_top_k_and_cut(self, make_job: MakeJob, sample_profile: Profile) -> None:
        best = make_job(title="Data Engineer", description="Python SQL Airflow")
        mid = make_job(title="Data Engineer", description="Python")
        worst = make_job(title="Chef", description="bread")
        kept, cut = prerank([worst, mid, best], sample_profile, top_k=2)
        assert [k.job for k in kept] == [best, mid]
        assert [k.prerank_score for k in kept] == sorted(
            (k.prerank_score for k in kept), reverse=True
        )
        assert cut == [worst]

    def test_ties_broken_by_posted_at_desc_none_last_then_id(
        self, make_job: MakeJob, sample_profile: Profile
    ) -> None:
        kwargs = {"title": "Data Engineer", "description": "Python SQL Airflow"}
        old = make_job(posted_at=datetime(2025, 1, 1, tzinfo=UTC), **kwargs)
        new = make_job(posted_at=datetime(2025, 3, 1, tzinfo=UTC), **kwargs)
        undated = make_job(**kwargs)
        kept, _ = prerank([undated, old, new], sample_profile, top_k=3)
        assert [k.job for k in kept] == [new, old, undated]

    def test_ties_without_dates_broken_by_job_id(
        self, make_job: MakeJob, sample_profile: Profile
    ) -> None:
        jobs = [make_job(title="Data Engineer") for _ in range(4)]
        kept, _ = prerank(jobs, sample_profile, top_k=4)
        ids = [k.job.job_id for k in kept]
        assert ids == sorted(ids)

    def test_top_k_larger_than_input(self, make_job: MakeJob, sample_profile: Profile) -> None:
        jobs = [make_job(), make_job()]
        kept, cut = prerank(jobs, sample_profile, top_k=10)
        assert len(kept) == 2
        assert cut == []

    def test_top_k_zero_cuts_everything(self, make_job: MakeJob, sample_profile: Profile) -> None:
        job = make_job()
        kept, cut = prerank([job], sample_profile, top_k=0)
        assert kept == []
        assert cut == [job]

    def test_empty(self, sample_profile: Profile) -> None:
        assert prerank([], sample_profile, top_k=5) == ([], [])
