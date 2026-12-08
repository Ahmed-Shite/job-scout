"""Region membership table for remote-eligibility checks (ARCHITECTURE.md section 3.1).

Plain data, no logic beyond lookups. A "region" is a named group of countries as
job ads use them ("EMEA", "Americas", "Europe only"). The table is small and
explicit on purpose: it covers every African, European and Middle Eastern
country plus the main countries of the Americas and Asia-Pacific. A country
that is missing here is simply unknown to the table: only "worldwide" and an
explicit country match can make a job eligible for it, and a region-limited job
is then never rejected for it (unknown data never excludes).

Sub-region names that ads use loosely map to the nearest region on purpose
("Western Europe" counts as "Europe", "West Africa" as "Sub-Saharan Africa"):
the aim is to answer "can someone living in Morocco apply?", where this is exact.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final


def _codes(text: str) -> frozenset[str]:
    return frozenset(text.split())


_NORTH_AFRICA: Final = _codes("DZ EG LY MA SD TN")
_SUB_SAHARAN: Final = _codes(
    "AO BJ BW BF BI CV CM CF TD KM CG CD CI DJ GQ ER SZ ET GA GM GH GN GW KE LS LR MG MW ML MR "
    "MU MZ NA NE NG RW ST SN SC SL SO ZA SS TZ TG UG ZM ZW"
)
_AFRICA: Final = _NORTH_AFRICA | _SUB_SAHARAN
_MIDDLE_EAST: Final = _codes("AE BH IL IQ IR JO KW LB OM PS QA SA SY TR YE")
_EU: Final = _codes(
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE"
)
_EUROPE: Final = _EU | _codes("AL AD BY BA XK IS LI MD MC ME MK NO RU SM RS CH UA GB VA")
_NORTH_AMERICA: Final = _codes("US CA MX")
_LATAM: Final = _codes("AR BO BR CL CO CR CU DO EC SV GT HN MX NI PA PY PE UY VE PR HT JM TT")
_OCEANIA: Final = _codes("AU NZ FJ PG")
_ASIA: Final = _codes("IN CN JP KR SG ID MY TH VN PH PK BD LK NP HK TW KZ UZ MM KH LA MN AF AM AZ")

#: Canonical region name -> ISO alpha-2 codes of its member countries.
REGION_MEMBERS: Final[Mapping[str, frozenset[str]]] = {
    "Africa": _AFRICA,
    "North Africa": _NORTH_AFRICA,
    "Sub-Saharan Africa": _SUB_SAHARAN,
    "Middle East": _MIDDLE_EAST,
    "MENA": _NORTH_AFRICA | _MIDDLE_EAST,
    "EMEA": _EUROPE | _AFRICA | _MIDDLE_EAST,
    "Europe": _EUROPE,
    "EU": _EU,
    "Americas": _NORTH_AMERICA | _LATAM,
    "North America": _NORTH_AMERICA,
    "LATAM": _LATAM,
    "Asia": _ASIA,
    "APAC": _ASIA | _OCEANIA,
    "Oceania": _OCEANIA,
    "GCC": _codes("SA AE QA KW BH OM"),
    "Nordics": _codes("SE NO DK FI IS"),
    "DACH": _codes("DE AT CH"),
    "Benelux": _codes("BE NL LU"),
}

#: Every country the table knows (member of at least one region).
KNOWN_COUNTRIES: Final[frozenset[str]] = frozenset().union(*REGION_MEMBERS.values())

#: Lower-case, accent-free, hyphen-free phrase -> canonical region name.
REGION_ALIASES: Final[Mapping[str, str]] = {
    "africa": "Africa",
    "north africa": "North Africa",
    "maghreb": "North Africa",
    "afrique": "Africa",
    "afrique du nord": "North Africa",
    "sub saharan africa": "Sub-Saharan Africa",
    "subsaharan africa": "Sub-Saharan Africa",
    "east africa": "Sub-Saharan Africa",
    "west africa": "Sub-Saharan Africa",
    "central africa": "Sub-Saharan Africa",
    "southern africa": "Sub-Saharan Africa",
    "middle east": "Middle East",
    "moyen orient": "Middle East",
    "mena": "MENA",
    "emea": "EMEA",
    "europe": "Europe",
    "european": "Europe",
    "western europe": "Europe",
    "eastern europe": "Europe",
    "northern europe": "Europe",
    "southern europe": "Europe",
    "central europe": "Europe",
    "european union": "EU",
    "union europeenne": "EU",
    "european economic area": "EU",
    "eea": "EU",
    "eu": "EU",
    "americas": "Americas",
    "the americas": "Americas",
    "north america": "North America",
    "north american": "North America",
    "amerique du nord": "North America",
    "latam": "LATAM",
    "lat am": "LATAM",
    "latin america": "LATAM",
    "amerique latine": "LATAM",
    "south america": "LATAM",
    "central america": "LATAM",
    "asia": "Asia",
    "asie": "Asia",
    "southeast asia": "Asia",
    "south east asia": "Asia",
    "east asia": "Asia",
    "south asia": "Asia",
    "apac": "APAC",
    "asia pacific": "APAC",
    "oceania": "Oceania",
    "australasia": "Oceania",
    "gcc": "GCC",
    "nordics": "Nordics",
    "nordic countries": "Nordics",
    "dach": "DACH",
    "benelux": "Benelux",
}

#: Country names that ``normalize`` does not know (it covers the common ones). One entry per
#: country, names separated by ``|``: lower-case, no accents, no hyphens (English + French).
EXTRA_COUNTRY_NAMES: Final[Mapping[str, str]] = {
    "AL": "albania|albanie",
    "AD": "andorra|andorre",
    "BY": "belarus|bielorussie",
    "BA": "bosnia|bosnie",
    "XK": "kosovo",
    "CY": "cyprus|chypre",
    "EE": "estonia|estonie",
    "IS": "iceland|islande",
    "LV": "latvia|lettonie",
    "LI": "liechtenstein",
    "LT": "lithuania|lituanie",
    "MT": "malta|malte",
    "MD": "moldova|moldavie",
    "MC": "monaco",
    "ME": "montenegro",
    "MK": "north macedonia|macedonia|macedoine",
    "RU": "russia|russie",
    "SM": "san marino",
    "RS": "serbia|serbie",
    "SK": "slovakia|slovaquie",
    "SI": "slovenia|slovenie",
    "GB": "britain|northern ireland",
    "AO": "angola",
    "BJ": "benin",
    "BW": "botswana",
    "BF": "burkina faso",
    "BI": "burundi",
    "CV": "cape verde|cabo verde|cap vert",
    "CM": "cameroon|cameroun",
    "CF": "central african republic",
    "KM": "comoros|comores",
    "CG": "republic of the congo",
    "CD": "dr congo|drc|democratic republic of the congo",
    "DJ": "djibouti",
    "GQ": "equatorial guinea",
    "ER": "eritrea",
    "SZ": "eswatini|swaziland",
    "ET": "ethiopia|ethiopie",
    "GA": "gabon",
    "GM": "gambia|gambie",
    "GH": "ghana",
    "GW": "guinea bissau",
    "LS": "lesotho",
    "LR": "liberia",
    "LY": "libya|libye",
    "MG": "madagascar",
    "MW": "malawi",
    "ML": "mali",
    "MR": "mauritania|mauritanie",
    "MU": "mauritius|maurice",
    "MZ": "mozambique",
    "NA": "namibia|namibie",
    "RW": "rwanda",
    "ST": "sao tome",
    "SC": "seychelles",
    "SL": "sierra leone",
    "SO": "somalia|somalie",
    "SS": "south sudan",
    "SD": "sudan|soudan",
    "TZ": "tanzania|tanzanie",
    "TG": "togo",
    "UG": "uganda|ouganda",
    "ZM": "zambia|zambie",
    "ZW": "zimbabwe",
    "BH": "bahrain|bahrein",
    "IQ": "iraq|irak",
    "IR": "iran",
    "JO": "jordan|jordanie",
    "KW": "kuwait|koweit",
    "LB": "lebanon|liban",
    "OM": "oman",
    "PS": "palestine",
    "SY": "syria|syrie",
    "YE": "yemen",
    "BO": "bolivia|bolivie",
    "CR": "costa rica",
    "CU": "cuba",
    "DO": "dominican republic|republique dominicaine",
    "EC": "ecuador|equateur",
    "SV": "el salvador",
    "GT": "guatemala",
    "HN": "honduras",
    "NI": "nicaragua",
    "PA": "panama",
    "PY": "paraguay",
    "PE": "peru|perou",
    "UY": "uruguay",
    "VE": "venezuela",
    "JM": "jamaica|jamaique",
    "PR": "puerto rico",
    "TT": "trinidad",
    "HT": "haiti",
    "KR": "south korea|korea|coree du sud",
    "HK": "hong kong",
    "TW": "taiwan",
    "BD": "bangladesh",
    "LK": "sri lanka",
    "NP": "nepal",
    "KZ": "kazakhstan",
    "UZ": "uzbekistan",
    "MM": "myanmar",
    "KH": "cambodia|cambodge",
    "LA": "laos",
    "MN": "mongolia|mongolie",
    "AF": "afghanistan",
    "AM": "armenia|armenie",
    "AZ": "azerbaijan|azerbaidjan",
    "FJ": "fiji",
    "PG": "papua new guinea",
}


def regions_of(country: str) -> list[str]:
    """Canonical names of every region that contains ``country`` (sorted)."""
    return sorted(name for name, members in REGION_MEMBERS.items() if country in members)


#: States and provinces that job boards use as a location ("Remote, Florida"). They only
#: tell us the country. "Georgia" is left out on purpose (a US state and a country).
SUBDIVISION_NAMES: Final[Mapping[str, str]] = {
    "US": (
        "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|hawaii"
        "|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts"
        "|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire"
        "|new jersey|new mexico|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania"
        "|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia"
        "|west virginia|washington|wisconsin|wyoming|district of columbia"
    ),
    "CA": (
        "ontario|quebec|british columbia|alberta|manitoba|saskatchewan|nova scotia"
        "|new brunswick|newfoundland"
    ),
}
