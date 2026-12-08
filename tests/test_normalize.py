"""Tests for ``job_scout.normalize``."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest

from job_scout.interfaces import ContractType, Job, RemoteType, SalaryPeriod, Seniority
from job_scout.normalize import (
    SalaryInfo,
    detect_language,
    html_to_text,
    infer_contract_type,
    infer_country,
    infer_remote_type,
    infer_seniority,
    matches_search_terms,
    normalize_jobs,
    parse_datetime,
    parse_salary,
)

MakeJob = Callable[..., Job]
NOW = datetime(2025, 6, 15, 12, 0, tzinfo=UTC)


class TestHtmlToText:
    def test_paragraphs_lists_and_breaks(self) -> None:
        html = "<h2>Role</h2><p>Build things.<br>Fast.</p><ul><li>Python</li><li>SQL</li></ul>"
        text = html_to_text(html)
        assert text.splitlines() == ["Role", "", "Build things.", "Fast.", "", "- Python", "- SQL"]

    def test_scripts_styles_and_entities(self) -> None:
        html = "<style>p{}</style><script>alert(1)</script><p>Fish &amp; chips&nbsp;now</p>"
        assert html_to_text(html) == "Fish & chips now"

    def test_whitespace_collapsed(self) -> None:
        assert html_to_text("<div>  a   b  </div>\n\n\n\n<div>c</div>") == "a b\n\nc"

    def test_plain_text_and_empty(self) -> None:
        assert html_to_text("just text") == "just text"
        assert html_to_text("") == ""


class TestParseDatetime:
    def test_none_and_empty(self) -> None:
        assert parse_datetime(None) is None
        assert parse_datetime("") is None
        assert parse_datetime("   ") is None
        assert parse_datetime(True) is None

    def test_datetime_passthrough_is_utc(self) -> None:
        naive = datetime(2025, 1, 2, 3, 4)
        assert parse_datetime(naive) == datetime(2025, 1, 2, 3, 4, tzinfo=UTC)
        tz = timezone(timedelta(hours=1))
        assert parse_datetime(datetime(2025, 1, 2, 3, 4, tzinfo=tz)) == datetime(
            2025, 1, 2, 2, 4, tzinfo=UTC
        )

    @pytest.mark.parametrize(
        "value",
        ["2025-01-02T03:04:05Z", "2025-01-02T04:04:05+01:00", "2025-01-02 03:04:05"],
    )
    def test_iso(self, value: str) -> None:
        assert parse_datetime(value) == datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)

    def test_iso_date_only(self) -> None:
        assert parse_datetime("2025-01-02") == datetime(2025, 1, 2, tzinfo=UTC)

    def test_rfc2822(self) -> None:
        got = parse_datetime("Thu, 02 Jan 2025 03:04:05 +0000")
        assert got == datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)

    def test_epoch_seconds_and_millis(self) -> None:
        expected = datetime(2025, 1, 2, 3, 4, 5, tzinfo=UTC)
        assert parse_datetime(1735787045) == expected
        assert parse_datetime(1735787045.0) == expected
        assert parse_datetime("1735787045") == expected
        assert parse_datetime(1735787045000) == expected

    def test_epoch_out_of_range(self) -> None:
        assert parse_datetime(10**18) is None

    @pytest.mark.parametrize(
        ("value", "delta"),
        [
            ("today", timedelta(0)),
            ("Today", timedelta(0)),
            ("yesterday", timedelta(days=1)),
            ("hier", timedelta(days=1)),
            ("3 days ago", timedelta(days=3)),
            ("1 day ago", timedelta(days=1)),
            ("5 hours ago", timedelta(hours=5)),
            ("30+ days ago", timedelta(days=30)),
            ("2 weeks ago", timedelta(weeks=2)),
            ("il y a 4 jours", timedelta(days=4)),
            ("Il y a 2 heures", timedelta(hours=2)),
            ("il y a 10 minutes", timedelta(minutes=10)),
        ],
    )
    def test_relative(self, value: str, delta: timedelta) -> None:
        assert parse_datetime(value, now=NOW) == NOW - delta

    def test_relative_with_naive_now(self) -> None:
        assert parse_datetime("yesterday", now=datetime(2025, 6, 15, 12, 0)) == NOW - timedelta(
            days=1
        )

    def test_relative_defaults_to_current_time(self) -> None:
        got = parse_datetime("today")
        assert got is not None
        assert abs((datetime.now(UTC) - got).total_seconds()) < 5

    @pytest.mark.parametrize("value", ["not a date", "3 days", "next week", "ago 3 days"])
    def test_unparseable(self, value: str) -> None:
        assert parse_datetime(value, now=NOW) is None


class TestInferRemoteType:
    @pytest.mark.parametrize(
        ("texts", "expected"),
        [
            (("Fully remote position",), RemoteType.REMOTE),
            (("Work from home",), RemoteType.REMOTE),
            (("Télétravail possible",), RemoteType.REMOTE),
            (("Remote-first company",), RemoteType.REMOTE),
            (("Hybrid role, 3 days in office",), RemoteType.HYBRID),
            (("Poste hybride",), RemoteType.HYBRID),
            (("2 days remote per week",), RemoteType.HYBRID),
            (("Télétravail partiel",), RemoteType.HYBRID),
            (("On-site only",), RemoteType.ONSITE),
            (("Poste en présentiel",), RemoteType.ONSITE),
            (("No remote work",), RemoteType.ONSITE),
            (("Data Engineer", "Paris", "Build pipelines"), RemoteType.UNKNOWN),
            (("",), RemoteType.UNKNOWN),
        ],
    )
    def test_cases(self, texts: tuple[str, ...], expected: RemoteType) -> None:
        assert infer_remote_type(*texts) is expected

    def test_combines_arguments(self) -> None:
        assert infer_remote_type("Engineer", "Remote - Worldwide", "x") is RemoteType.REMOTE


class TestInferCountry:
    @pytest.mark.parametrize(
        ("location", "expected"),
        [
            ("Casablanca, Morocco", "MA"),
            ("Paris, France", "FR"),
            ("Paris", "FR"),
            ("Lyon, Auvergne-Rhône-Alpes, France", "FR"),
            ("Rabat, Maroc", "MA"),
            ("Londres, Royaume-Uni", "GB"),
            ("Berlin", "DE"),
            ("San Francisco, CA, United States", "US"),
            ("Remote - US", "US"),
            ("Paris, FR", "FR"),
            ("Dublin, Ireland", "IE"),
            ("Remote (Germany)", "DE"),
            ("Greater Paris Area", "FR"),
            ("Côte d'Ivoire", "CI"),
            ("Remote", None),
            ("Worldwide", None),
            ("", None),
            ("Atlantis", None),
        ],
    )
    def test_cases(self, location: str, expected: str | None) -> None:
        assert infer_country(location) == expected

    def test_last_part_wins(self) -> None:
        assert infer_country("Paris, Texas, United States") == "US"

    def test_lowercase_two_letters_are_not_codes(self) -> None:
        assert infer_country("Somewhere, it") is None


class TestDetectLanguage:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("We are looking for an engineer to join our team and work with the data.", "en"),
            (
                "Nous recherchons un ingénieur pour rejoindre notre équipe dans une entreprise.",
                "fr",
            ),
            ("Wir suchen einen Entwickler für unser Team mit Erfahrung und Leidenschaft.", "de"),
            ("Buscamos un ingeniero para nuestro equipo con experiencia en el trabajo.", "es"),
            ("Wij zoeken een ontwikkelaar voor ons team met ervaring bij een bedrijf.", "nl"),
            ("Procuramos um engenheiro para nossa equipe com experiência e não só.", "pt"),
            ("Cerchiamo un ingegnere per il nostro team con esperienza che sono bravi.", "it"),
            ("نبحث عن مهندس بيانات للانضمام إلى فريقنا في الدار البيضاء", "ar"),
        ],
    )
    def test_languages(self, text: str, expected: str) -> None:
        assert detect_language(text) == expected

    def test_unknown_for_short_or_empty_text(self) -> None:
        assert detect_language("") is None
        assert detect_language("Python") is None
        assert detect_language("12345 !!!") is None

    def test_tie_returns_none(self) -> None:
        assert detect_language("the le") is None


class TestInferContractType:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("CDI - Data Engineer", ContractType.FULL_TIME),
            ("Permanent position", ContractType.FULL_TIME),
            ("Full-time role", ContractType.FULL_TIME),
            ("Temps plein", ContractType.FULL_TIME),
            ("CDD de 6 mois", ContractType.TEMPORARY),
            ("Fixed-term contract", ContractType.TEMPORARY),
            ("Intérim", ContractType.TEMPORARY),
            ("6-month contract", ContractType.CONTRACT),
            ("Independent contractor", ContractType.CONTRACT),
            ("Freelance mission", ContractType.FREELANCE),
            ("Indépendant", ContractType.FREELANCE),
            ("Part-time", ContractType.PART_TIME),
            ("Temps partiel", ContractType.PART_TIME),
            ("Summer internship", ContractType.INTERNSHIP),
            ("Stage de fin d'études", ContractType.INTERNSHIP),
            ("Stagiaire data", ContractType.INTERNSHIP),
            ("Alternance data analyst", ContractType.APPRENTICESHIP),
            ("Apprenticeship programme", ContractType.APPRENTICESHIP),
            ("Early stage startup", ContractType.UNKNOWN),
            ("Data Engineer", ContractType.UNKNOWN),
            ("", ContractType.UNKNOWN),
        ],
    )
    def test_cases(self, text: str, expected: ContractType) -> None:
        assert infer_contract_type(text) is expected

    def test_permanent_contract_is_full_time(self) -> None:
        assert infer_contract_type("Permanent contract") is ContractType.FULL_TIME


class TestInferSeniority:
    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("Senior Data Engineer", Seniority.SENIOR),
            ("Sr. Backend Developer", Seniority.SENIOR),
            ("Ingénieur Sénior", Seniority.SENIOR),
            ("Junior Data Analyst", Seniority.JUNIOR),
            ("Jr Developer", Seniority.JUNIOR),
            ("Graduate Software Engineer", Seniority.JUNIOR),
            ("Mid-level Engineer", Seniority.MID),
            ("Data Engineer (confirmé)", Seniority.MID),
            ("Tech Lead", Seniority.LEAD),
            ("Head of Data", Seniority.LEAD),
            ("Engineering Manager", Seniority.LEAD),
            ("Principal Engineer", Seniority.PRINCIPAL),
            ("Staff Software Engineer", Seniority.PRINCIPAL),
            ("Data Engineering Intern", Seniority.INTERN),
            ("Stage - Data Scientist", Seniority.INTERN),
            ("Alternant développeur", Seniority.INTERN),
            ("Data Engineer", Seniority.UNKNOWN),
            ("Staff Accountant", Seniority.UNKNOWN),
            ("", Seniority.UNKNOWN),
        ],
    )
    def test_cases(self, title: str, expected: Seniority) -> None:
        assert infer_seniority(title) is expected


class TestParseSalary:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            (
                "€50,000 - €60,000 per year",
                SalaryInfo(50000, 60000, "EUR", SalaryPeriod.YEAR),
            ),
            ("50k-60k EUR", SalaryInfo(50000, 60000, "EUR", SalaryPeriod.YEAR)),
            ("$80k - $100k a year", SalaryInfo(80000, 100000, "USD", SalaryPeriod.YEAR)),
            ("50-60k€", SalaryInfo(50000, 60000, "EUR", SalaryPeriod.YEAR)),
            ("45 000 - 55 000 € / an", SalaryInfo(45000, 55000, "EUR", SalaryPeriod.YEAR)),
            ("45.000 à 55.000 €", SalaryInfo(45000, 55000, "EUR", SalaryPeriod.YEAR)),
            ("£3,500 per month", SalaryInfo(3500, 3500, "GBP", SalaryPeriod.MONTH)),
            ("8000 MAD par mois", SalaryInfo(8000, 8000, "MAD", SalaryPeriod.MONTH)),
            ("€500/day", SalaryInfo(500, 500, "EUR", SalaryPeriod.DAY)),
            ("TJM 550 €", SalaryInfo(550, 550, "EUR", SalaryPeriod.DAY)),
            ("$45 - $60 per hour", SalaryInfo(45, 60, "USD", SalaryPeriod.HOUR)),
            ("25 €/h", SalaryInfo(25, 25, "EUR", SalaryPeriod.HOUR)),
            ("up to €70,000", SalaryInfo(None, 70000, "EUR", SalaryPeriod.YEAR)),
            ("from 40k USD", SalaryInfo(40000, None, "USD", SalaryPeriod.YEAR)),
            ("€1,234.56 per month", SalaryInfo(1234.56, 1234.56, "EUR", SalaryPeriod.MONTH)),
            ("60k", SalaryInfo(60000, 60000, None, SalaryPeriod.YEAR)),
            ("€1500", SalaryInfo(1500, 1500, "EUR", None)),
            ("90000 USD", SalaryInfo(90000, 90000, "USD", SalaryPeriod.YEAR)),
            ("60k - 50k EUR", SalaryInfo(50000, 60000, "EUR", SalaryPeriod.YEAR)),
        ],
    )
    def test_cases(self, text: str, expected: SalaryInfo) -> None:
        assert parse_salary(text) == expected

    @pytest.mark.parametrize(
        "text",
        ["", "Competitive salary", "5 years of experience", "2024 - 2025", "Join 300 people"],
    )
    def test_no_salary(self, text: str) -> None:
        assert parse_salary(text) == SalaryInfo(None, None, None, None)

    def test_skips_non_salary_numbers_before_salary(self) -> None:
        got = parse_salary("5 years experience required. Salary: €55,000 per year")
        assert got == SalaryInfo(55000, 55000, "EUR", SalaryPeriod.YEAR)

    def test_day_to_day_in_text_does_not_set_period(self) -> None:
        got = parse_salary("€50k plus a great day-to-day experience")
        assert got.period is SalaryPeriod.YEAR


class TestNormalizeJobs:
    def test_fills_unknown_fields(self, make_job: MakeJob) -> None:
        job = make_job(
            title="Senior Data Engineer (CDI)",
            location="Casablanca, Morocco",
            description="We are looking for an engineer to join our team. Fully remote work.",
        )
        (out,) = normalize_jobs([job])
        assert out.language == "en"
        assert out.remote_type is RemoteType.REMOTE
        assert out.country == "MA"
        assert out.contract_type is ContractType.FULL_TIME
        assert out.seniority is Seniority.SENIOR

    def test_returns_copies_and_leaves_input_untouched(self, make_job: MakeJob) -> None:
        job = make_job(location="Paris, France")
        (out,) = normalize_jobs([job])
        assert out is not job
        assert job.country is None
        assert out.country == "FR"
        assert out.job_id == job.job_id

    def test_known_fields_are_kept(self, make_job: MakeJob) -> None:
        job = make_job(
            title="Senior Engineer",
            location="Paris, France",
            description="Remote friendly full-time CDI",
            language="de",
            remote_type=RemoteType.ONSITE,
            country="BE",
            contract_type=ContractType.FREELANCE,
            seniority=Seniority.JUNIOR,
        )
        (out,) = normalize_jobs([job])
        assert out.language == "de"
        assert out.remote_type is RemoteType.ONSITE
        assert out.country == "BE"
        assert out.contract_type is ContractType.FREELANCE
        assert out.seniority is Seniority.JUNIOR

    def test_unknowns_stay_unknown(self, make_job: MakeJob) -> None:
        job = make_job(title="Data Engineer", location="", description="")
        (out,) = normalize_jobs([job])
        assert out.remote_type is RemoteType.UNKNOWN
        assert out.country is None
        assert out.contract_type is ContractType.UNKNOWN
        assert out.seniority is Seniority.UNKNOWN

    def test_empty_input(self) -> None:
        assert normalize_jobs([]) == []


@pytest.mark.parametrize(
    ("text", "terms", "expected"),
    [
        ("Backend Developer (Python)", ["Backend Engineer"], True),
        ("Senior Frontend Engineer", ["Backend Engineer"], False),  # "engineer" alone is filler
        ("Data Scientist", ["Python Developer", "Data Engineer"], True),
        ("Customer Success Lead", ["customer success"], True),
        ("Custom Furniture Maker", ["custom success"], True),
        ("Customer Support", ["custom"], False),  # whole words only
        ("PYTHON jobs", ["python"], True),
        ("Go Developer", ["Go"], True),  # short term: phrase fallback
        ("Go Developer", ["Go Lead", "Ruby"], False),  # "go" is too short to count
        ("Senior Engineer", ["Senior Engineer"], True),  # only filler: phrase fallback
        ("Staff Accountant", ["Senior Engineer"], False),
        ("anything", [], False),
        ("anything", ["", "  "], False),
    ],
)
def test_matches_search_terms(text: str, terms: list[str], expected: bool) -> None:
    assert matches_search_terms(text, terms) is expected
