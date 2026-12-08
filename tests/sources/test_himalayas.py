"""Himalayas source: parsing the recorded fixture, fetch via a mock transport, health."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from job_scout.interfaces import (
    ContractType,
    HealthStatus,
    Job,
    Profile,
    RemoteType,
    SalaryPeriod,
    Source,
    SourceError,
)
from job_scout.sources._http import HttpClient
from job_scout.sources.himalayas import SOURCE, HimalayasSource, parse

Loader = Callable[[str, str], str]
Handler = Callable[[httpx.Request], httpx.Response]
TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
API_PATH = "/jobs/api"


def _source(handler: Handler) -> HimalayasSource:
    http = HttpClient(
        "himalayas",
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        min_interval_s=0,
    )
    return HimalayasSource(http)


def _handler(body: str, status: int = 200, requests: list[httpx.Request] | None = None) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if requests is not None:
            requests.append(request)
        return httpx.Response(status, text=body)

    return handle


@pytest.fixture
def payload(load_fixture: Loader) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(load_fixture("himalayas", "jobs.json"))
    return result


def test_source_contract() -> None:
    assert isinstance(SOURCE, Source)
    assert SOURCE.name == "himalayas"
    assert SOURCE.enabled_by_default is True
    assert SOURCE.disabled_reason is None


def test_parse_fixture(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert len(jobs) == 8
    first = jobs[0]
    assert first.title == "Advisory | Accounting | Audit | Tax | Payroll"
    assert first.company == "ITC WORLDWIDE"
    assert first.url == (
        "https://himalayas.app/companies/itc-worldwide/jobs/"
        "advisory-accounting-audit-tax-payroll-5644435079"
    )
    assert first.source == "himalayas"
    assert first.posted_at == datetime.fromtimestamp(1796749708, tz=UTC)
    assert first.location == "Croatia"
    assert first.remote_type is RemoteType.REMOTE
    assert first.contract_type is ContractType.FULL_TIME


def test_country_only_when_single_restriction(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert jobs[1].country is None  # long list of countries: no single country
    assert jobs[1].location.startswith("Anguilla, Antigua and Barbuda")


def test_salary_is_mapped_when_stated(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    paid = next(j for j in jobs if j.company == "Abbott")
    assert paid.salary_min == 99300
    assert paid.salary_max == 198700
    assert paid.salary_currency == "USD"
    assert paid.salary_period is SalaryPeriod.YEAR
    tutor = next(j for j in jobs if j.company == "TPAPT")
    assert tutor.salary_period is SalaryPeriod.HOUR
    unpaid = jobs[0]
    assert unpaid.salary_min is None and unpaid.salary_period is None


def test_descriptions_are_plain_text(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    assert all(j.description for j in jobs)
    assert not any(TAG_RE.search(j.description) for j in jobs)


@pytest.mark.parametrize(
    "payload",
    [{}, {"jobs": []}, {"jobs": "not a list"}, [], None, {"jobs": [None, 5, "x", {"title": 1}]}],
)
def test_parse_empty_or_garbled(payload: Any) -> None:
    assert parse(payload) == []


def test_malformed_items_are_skipped(payload: dict[str, Any]) -> None:
    broken = {"jobs": [*payload["jobs"], {"title": "No link"}, {"guid": "x", "title": "Bad"}]}
    jobs = parse(broken)
    assert len(jobs) == 8
    assert all(isinstance(j, Job) for j in jobs)


def test_fetch_one_page_and_respects_limit(
    payload: dict[str, Any], sample_profile: Profile
) -> None:
    requests: list[httpx.Request] = []
    jobs = _source(_handler(json.dumps(payload), requests=requests)).fetch(sample_profile, 5)
    api_calls = [r for r in requests if r.url.path == API_PATH]
    assert len(api_calls) == 1
    assert api_calls[0].url.params["limit"] == "20"
    assert api_calls[0].url.params["offset"] == "0"
    assert len(jobs) == 5


def test_fetch_pages_are_capped(payload: dict[str, Any], sample_profile: Profile) -> None:
    requests: list[httpx.Request] = []
    _source(_handler(json.dumps(payload), requests=requests)).fetch(sample_profile, 1000)
    api_calls = [r for r in requests if r.url.path == API_PATH]
    assert [r.url.params["offset"] for r in api_calls] == ["0", "20", "40"]


def test_fetch_empty_feed(sample_profile: Profile) -> None:
    assert _source(_handler(json.dumps({"jobs": []}))).fetch(sample_profile, 10) == []


def test_fetch_invalid_json_is_source_error(sample_profile: Profile) -> None:
    with pytest.raises(SourceError):
        _source(_handler("<html>blocked</html>")).fetch(sample_profile, 10)


def test_health_ok(payload: dict[str, Any]) -> None:
    health = _source(_handler(json.dumps(payload))).health_check()
    assert health.status is HealthStatus.OK
    assert health.sample_count == 8


def test_health_degraded_when_empty() -> None:
    health = _source(_handler(json.dumps({"jobs": []}))).health_check()
    assert health.status is HealthStatus.DEGRADED


def test_health_failing_on_server_error() -> None:
    health = _source(_handler("boom", status=500)).health_check()
    assert health.status is HealthStatus.FAILING
    assert health.message


def test_application_link_becomes_apply_url(payload: dict[str, Any]) -> None:
    jobs = parse(payload)
    expected = {str(i["applicationLink"]) for i in payload["jobs"] if i.get("applicationLink")}
    assert expected
    assert {j.apply_url for j in jobs if j.apply_url} == expected
