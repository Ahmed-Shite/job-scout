"""Tests for remote-eligibility parsing (``normalize.remote_regions``) and the region table."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from job_scout.interfaces import Job, RemoteType
from job_scout.normalize import (
    RemoteEligibility,
    is_remote_job,
    place_label,
    remote_regions,
    timezone_hint,
)
from job_scout.regions import KNOWN_COUNTRIES, REGION_ALIASES, REGION_MEMBERS, regions_of

MakeJob = Callable[..., Job]


def _shape(location: str, description: str = "") -> tuple[str, frozenset[str], frozenset[str]]:
    """Summarise a result as (kind, countries, regions) for compact test tables."""
    found = remote_regions(location, description)
    kind = "worldwide" if found.worldwide else "restricted" if found.restricted else "unknown"
    return kind, found.countries, found.regions


def _countries(*codes: str) -> frozenset[str]:
    return frozenset(codes)


NONE: frozenset[str] = frozenset()


class TestLocationField:
    @pytest.mark.parametrize(
        "location",
        [
            "Worldwide",
            "worldwide",
            "Anywhere",
            "Anywhere in the World",
            "Global",
            "Remote",
            "Remote (Worldwide)",
            "100% Remote",
            "Fully remote",
            "Work from anywhere",
            "Remote - Anywhere",
        ],
    )
    def test_worldwide(self, location: str) -> None:
        assert _shape(location) == ("worldwide", NONE, NONE)

    @pytest.mark.parametrize(
        ("location", "countries"),
        [
            ("USA Only", {"US"}),
            ("US only", {"US"}),
            ("United States", {"US"}),
            ("USA, Canada, UK", {"US", "CA", "GB"}),
            ("USA, Canada and the UK", {"US", "CA", "GB"}),
            ("Remote - Germany", {"DE"}),
            ("Remote (UK)", {"GB"}),
            ("Berlin, Germany", {"DE"}),
            ("Brazil / Argentina", {"BR", "AR"}),
            ("France; Spain", {"FR", "ES"}),
            ("Morocco", {"MA"}),
            ("MA", {"MA"}),
            ("Canada (Remote)", {"CA"}),
            ("United Arab Emirates", {"AE"}),
        ],
    )
    def test_countries(self, location: str, countries: set[str]) -> None:
        assert _shape(location) == ("restricted", frozenset(countries), NONE)

    @pytest.mark.parametrize(
        ("location", "regions"),
        [
            ("EMEA", {"EMEA"}),
            ("Remote - EMEA", {"EMEA"}),
            ("MENA", {"MENA"}),
            ("Africa", {"Africa"}),
            ("North Africa", {"North Africa"}),
            ("Sub-Saharan Africa", {"Sub-Saharan Africa"}),
            ("Europe", {"Europe"}),
            ("Europe only", {"Europe"}),
            ("European Union", {"EU"}),
            ("Americas", {"Americas"}),
            ("North America", {"North America"}),
            ("LATAM", {"LATAM"}),
            ("Latin America", {"LATAM"}),
            ("APAC", {"APAC"}),
            ("Asia Pacific", {"APAC"}),
            ("Asia", {"Asia"}),
            ("Oceania", {"Oceania"}),
            ("Middle East", {"Middle East"}),
            ("Middle East and North Africa", {"Middle East", "North Africa"}),
            ("Europe/Africa", {"Europe", "Africa"}),
            ("Remote, Western Europe", {"Europe"}),
        ],
    )
    def test_regions(self, location: str, regions: set[str]) -> None:
        assert _shape(location) == ("restricted", NONE, frozenset(regions))

    def test_empty_location_is_unknown(self) -> None:
        assert _shape("") == ("unknown", NONE, NONE)
        assert _shape("   ") == ("unknown", NONE, NONE)

    @pytest.mark.parametrize(
        "location",
        ["Worldwide (excluding US)", "Anywhere (Europe preferred)", "Worldwide, not Europe"],
    )
    def test_exclusions_and_preferences_are_not_restrictions(self, location: str) -> None:
        assert _shape(location) == ("worldwide", NONE, NONE)

    def test_unrecognised_text_is_unknown(self) -> None:
        assert _shape("Flexible schedule") == ("unknown", NONE, NONE)

    def test_restriction_beats_a_bare_remote(self) -> None:
        assert _shape("Remote, US") == ("restricted", _countries("US"), NONE)


class TestDescriptionPhrases:
    """The description is only read when the location field has no restriction."""

    @pytest.mark.parametrize(
        ("text", "countries"),
        [
            ("This role is US only.", {"US"}),
            ("USA-only position", {"US"}),
            ("U.S.-based candidates only", {"US"}),
            ("We want U.S. based candidates.", {"US"}),
            ("You must be based in the United States.", {"US"}),
            ("Applicants must reside in the UK or Ireland.", {"GB", "IE"}),
            ("Candidates must be authorized to work in the US.", {"US"}),
            ("You must be legally eligible to work in the United Kingdom.", {"GB"}),
            ("Must have the right to work in the UK", {"GB"}),
            ("Remote (US)", {"US"}),
            ("Location: Remote, Canada", {"CA"}),
            ("Please be located within the United States.", {"US"}),
            ("Work from anywhere in the U.S.", {"US"}),
            ("Available in the UK, Germany or France only", {"GB", "DE", "FR"}),
            ("Remote position in Canada", {"CA"}),
            ("Must be a US citizen", {"US"}),
            ("A valid UK work permit is required", {"GB"}),
            ("Only open to candidates from Canada", {"CA"}),
            ("Nous recherchons un profil pouvant résider en France", {"FR"}),
            ("Basé(e) en France obligatoire", {"FR"}),
            ("Vous devez être basé en Belgique", {"BE"}),
            ("Poste ouvert uniquement en France", {"FR"}),
            ("Autorisation de travail en Allemagne requise", {"DE"}),
        ],
    )
    def test_country_restrictions(self, text: str, countries: set[str]) -> None:
        assert _shape("", text) == ("restricted", frozenset(countries), NONE)

    @pytest.mark.parametrize(
        ("text", "regions"),
        [
            ("EU work permit required", {"EU"}),
            ("Eligible to work in the EU", {"EU"}),
            ("Open to candidates in EMEA only", {"EMEA"}),
            ("Must be based in Europe.", {"Europe"}),
            ("Europe only, no exceptions", {"Europe"}),
            ("We only hire in North America.", {"North America"}),
        ],
    )
    def test_region_restrictions(self, text: str, regions: set[str]) -> None:
        assert _shape("", text) == ("restricted", NONE, frozenset(regions))

    @pytest.mark.parametrize(
        "text",
        [
            "We have offices in New York and Berlin.",
            "Our headquarters are in San Francisco.",
            "We are a US-based company building developer tools.",
            "Our US-based employees enjoy great benefits.",
            "Join us only if you love code.",
            "Contact us only by email.",
            "You do not need to be based in the US.",
            "You don't have to reside in the UK.",
            "No need to be authorized to work in the US for this role.",
            "Overlap with Europe time zones is expected.",
            "Must work US hours.",
            "We are hiring in Berlin and Paris this year.",
            "Founded in the United States, we ship worldwide.",
            "Salary in USD, paid monthly.",
            "Offices: London, Paris and Casablanca.",
            "Notre équipe est basée à Paris.",
        ],
    )
    def test_not_a_restriction(self, text: str) -> None:
        assert _shape("", text)[0] == "unknown"

    def test_location_restriction_wins_over_the_description(self) -> None:
        assert _shape("Europe", "Must be based in the United States.") == (
            "restricted",
            NONE,
            frozenset({"Europe"}),
        )

    def test_description_overrides_a_worldwide_location(self) -> None:
        assert _shape("Worldwide", "You must be based in the United States.") == (
            "restricted",
            _countries("US"),
            NONE,
        )

    def test_worldwide_location_stays_worldwide_without_a_phrase(self) -> None:
        assert _shape("Worldwide", "We have offices in New York and Berlin.")[0] == "worldwide"


class TestAllowsForMorocco:
    @pytest.mark.parametrize(
        ("location", "expected"),
        [
            ("Worldwide", True),
            ("Africa", True),
            ("North Africa", True),
            ("MENA", True),
            ("EMEA", True),
            ("Morocco", True),
            ("USA, Morocco", True),
            ("Europe", False),
            ("European Union", False),
            ("UK", False),
            ("Americas", False),
            ("North America", False),
            ("LATAM", False),
            ("APAC", False),
            ("Sub-Saharan Africa", False),
            ("USA Only", False),
            ("", None),
            ("Flexible schedule", None),
        ],
    )
    def test_morocco(self, location: str, expected: bool | None) -> None:
        assert remote_regions(location, "").allows("MA") is expected

    def test_unknown_country_never_matches_a_region(self) -> None:
        assert remote_regions("EMEA", "").allows("ZZ") is None
        assert remote_regions("USA", "").allows("ZZ") is False
        assert remote_regions("Worldwide", "").allows("ZZ") is True


class TestEligibilityValue:
    def test_is_frozen(self) -> None:
        found = remote_regions("USA", "")
        with pytest.raises(AttributeError):
            found.worldwide = True  # type: ignore[misc]

    def test_default_is_unknown(self) -> None:
        assert RemoteEligibility().allows("MA") is None

    def test_describe(self) -> None:
        assert remote_regions("EMEA", "").describe() == "EMEA"
        assert remote_regions("USA, Canada", "").describe() == "Canada, United States"
        assert remote_regions("Worldwide", "").describe() == ""
        many = remote_regions("US, CA, GB, DE, FR, ES", "")
        assert many.describe(limit=2) == "Canada, France +4"

    def test_place_label(self) -> None:
        assert place_label("MA") == "Morocco"
        assert place_label("GH") == "Ghana"
        assert place_label("ZZ") == "ZZ"


class TestRegionTable:
    def test_morocco_memberships(self) -> None:
        assert regions_of("MA") == ["Africa", "EMEA", "MENA", "North Africa"]

    @pytest.mark.parametrize("region", ["Europe", "EU", "Americas", "APAC", "North America"])
    def test_morocco_is_not_in(self, region: str) -> None:
        assert "MA" not in REGION_MEMBERS[region]

    @pytest.mark.parametrize(
        ("code", "region"),
        [
            ("US", "North America"),
            ("US", "Americas"),
            ("CA", "North America"),
            ("BR", "LATAM"),
            ("MX", "LATAM"),
            ("DE", "EU"),
            ("GB", "Europe"),
            ("GB", "EMEA"),
            ("CH", "Europe"),
            ("NG", "Sub-Saharan Africa"),
            ("EG", "North Africa"),
            ("EG", "MENA"),
            ("SA", "Middle East"),
            ("IN", "APAC"),
            ("AU", "Oceania"),
            ("AU", "APAC"),
        ],
    )
    def test_membership(self, code: str, region: str) -> None:
        assert code in REGION_MEMBERS[region]

    def test_uk_is_in_europe_but_not_in_the_eu(self) -> None:
        assert "GB" in REGION_MEMBERS["Europe"]
        assert "GB" not in REGION_MEMBERS["EU"]

    def test_every_african_european_and_mena_country_is_known(self) -> None:
        for name in ("Africa", "Europe", "MENA", "Middle East"):
            assert REGION_MEMBERS[name] <= KNOWN_COUNTRIES
        assert len(REGION_MEMBERS["Africa"]) >= 54

    def test_regions_are_nested_correctly(self) -> None:
        assert REGION_MEMBERS["North Africa"] <= REGION_MEMBERS["Africa"]
        assert REGION_MEMBERS["EU"] <= REGION_MEMBERS["Europe"]
        assert REGION_MEMBERS["Europe"] <= REGION_MEMBERS["EMEA"]
        assert REGION_MEMBERS["MENA"] <= REGION_MEMBERS["EMEA"]
        assert REGION_MEMBERS["LATAM"] <= REGION_MEMBERS["Americas"]

    def test_every_alias_points_at_a_region(self) -> None:
        assert set(REGION_ALIASES.values()) <= set(REGION_MEMBERS)


class TestTimezoneHint:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Core hours are 9am-5pm PST.", "PST"),
            ("You must work US Pacific hours.", "US Pacific"),
            ("Overlap with Eastern time is required", "US Eastern"),
            ("Working hours: UTC-8 to UTC-5", "UTC-8"),
            ("Must be available during AEST business hours", "AEST"),
            ("Core hours 10-6 UTC+10", "UTC+10"),
        ],
    )
    def test_far_zones(self, text: str, expected: str) -> None:
        assert timezone_hint(text) == expected

    @pytest.mark.parametrize(
        "text",
        [
            "Europe time zones, CET overlap.",
            "Working hours UTC+1",
            "Central European Time",
            "Python 3 and PT-BR support",
            "",
        ],
    )
    def test_near_zones_and_noise_give_nothing(self, text: str) -> None:
        assert timezone_hint(text) is None


class TestIsRemoteJob:
    def test_remote_and_onsite(self, make_job: MakeJob) -> None:
        assert is_remote_job(make_job(remote_type=RemoteType.REMOTE))
        assert not is_remote_job(make_job(remote_type=RemoteType.ONSITE))
        assert not is_remote_job(make_job(remote_type=RemoteType.HYBRID))

    def test_unknown_needs_a_remote_signal(self, make_job: MakeJob) -> None:
        assert is_remote_job(make_job(description="Fully remote team."))
        assert not is_remote_job(make_job(description="Come to our office."))


class TestRealWorldShapes:
    """Shapes seen in live feeds."""

    def test_us_state_in_location_means_the_country(self) -> None:
        assert _shape("Remote, Florida") == ("restricted", _countries("US"), NONE)
        assert _shape("Ontario, Canada") == ("restricted", _countries("CA"), NONE)
        assert _shape("New Mexico") == ("restricted", _countries("US"), NONE)

    def test_benefit_aside_is_not_a_restriction(self) -> None:
        text = "Stock purchase plan for eligible employees (United States only)"
        assert _shape("Anywhere in the World", text)[0] == "worldwide"

    def test_location_aside_is_a_restriction(self) -> None:
        assert _shape("", "Location: Remote (US only)") == ("restricted", _countries("US"), NONE)

    def test_default_anywhere_is_overridden_by_an_explicit_sentence(self) -> None:
        text = "This is a fully remote position only open to candidates residing in Canada."
        assert _shape("Anywhere in the World", text) == ("restricted", _countries("CA"), NONE)

    def test_long_himalayas_country_list_that_includes_morocco(self) -> None:
        listed = "Algeria, Egypt, Morocco, Tunisia, United States, Bosnia and Herzegovina"
        found = remote_regions(listed, "")
        assert found.restricted
        assert found.allows("MA") is True
