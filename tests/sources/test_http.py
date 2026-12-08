"""HttpClient: rate limit, retries, Retry-After, robots.txt (no network)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from job_scout.interfaces import SourceError
from job_scout.sources import _http
from job_scout.sources._http import RETRY_STATUSES, USER_AGENT, HttpClient

Handler = Callable[[httpx.Request], httpx.Response]


def make_client(handler: Handler, **kwargs: object) -> tuple[HttpClient, list[float]]:
    """Client on a MockTransport with a fake sleep recording its delays."""
    sleeps: list[float] = []
    kwargs.setdefault("respect_robots", False)
    client = HttpClient(
        "test",
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        **kwargs,  # type: ignore[arg-type]
    )
    return client, sleeps


def test_get_success_sends_user_agent_and_params() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    client, sleeps = make_client(handler)
    assert client.get_json("https://api.example.com/jobs", params={"q": "python", "n": 3}) == {
        "ok": True
    }
    assert seen[0].headers["user-agent"] == USER_AGENT
    assert "job-scout" in USER_AGENT
    assert seen[0].url.params["q"] == "python"
    assert sleeps == []


def test_get_text_and_context_manager() -> None:
    with make_client(lambda r: httpx.Response(200, text="hello"))[0] as client:
        assert client.get_text("https://api.example.com/x") == "hello"


def test_invalid_json_raises_source_error() -> None:
    client, _ = make_client(lambda r: httpx.Response(200, text="<html>"))
    with pytest.raises(SourceError, match="invalid JSON"):
        client.get_json("https://api.example.com/x")


def test_rate_limit_spaces_requests_to_same_host() -> None:
    client, sleeps = make_client(lambda r: httpx.Response(200), min_interval_s=5.0)
    client.get("https://a.example.com/1")
    assert sleeps == []
    client.get("https://a.example.com/2")
    assert len(sleeps) == 1
    assert 0 < sleeps[0] <= 5.0
    client.get("https://b.example.com/1")  # other host: no wait
    assert len(sleeps) == 1


def test_retries_on_5xx_then_succeeds_with_exponential_backoff() -> None:
    codes = iter([503, 500, 200])
    client, sleeps = make_client(
        lambda r: httpx.Response(next(codes)), min_interval_s=0, backoff_base_s=2.0
    )
    assert client.get("https://api.example.com/x").status_code == 200
    assert 2.0 <= sleeps[0] <= 2.5  # base * 2**0 + jitter
    assert 4.0 <= sleeps[1] <= 4.5  # base * 2**1 + jitter


def test_gives_up_after_max_retries() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503)

    client, sleeps = make_client(handler, min_interval_s=0, max_retries=2)
    with pytest.raises(SourceError, match=r"HTTP 503 from api\.example\.com"):
        client.get("https://api.example.com/x")
    assert len(calls) == 3
    assert len(sleeps) == 2


def test_retry_after_seconds_is_honoured() -> None:
    responses = iter(
        [
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(429, headers={"Retry-After": "30"}),
            httpx.Response(200),
        ]
    )
    client, sleeps = make_client(lambda r: next(responses), min_interval_s=0)
    client.get("https://api.example.com/x")
    assert sleeps == [7.0, 30.0]


def test_retry_after_above_the_cap_gives_up_instead_of_retrying_sooner() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "999"})

    client, sleeps = make_client(handler, min_interval_s=0)
    with pytest.raises(SourceError, match=r"asked to wait 999s .*giving up"):
        client.get("https://api.example.com/x")
    assert len(calls) == 1
    assert sleeps == []


def test_retry_after_http_date_and_garbage() -> None:
    future = format_datetime(datetime.now(UTC) + timedelta(seconds=10), usegmt=True)
    assert 0 < (_http._retry_after_seconds(future) or 0) <= 10
    assert _http._retry_after_seconds("not a date") is None
    assert _http._retry_after_seconds(None) is None
    assert _http._retry_after_seconds("-5") == 0.0


def test_transport_errors_are_retried_then_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client, sleeps = make_client(handler, min_interval_s=0, max_retries=1)
    with pytest.raises(SourceError, match=r"ConnectError contacting api\.example\.com"):
        client.get("https://api.example.com/x")
    assert len(sleeps) == 1


def test_timeout_then_success() -> None:
    state = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, text="ok")

    client, sleeps = make_client(handler, min_interval_s=0)
    assert client.get_text("https://api.example.com/x") == "ok"
    assert len(sleeps) == 1


def test_non_retryable_4xx_fails_immediately() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404)

    client, _ = make_client(handler, min_interval_s=0)
    with pytest.raises(SourceError, match=r"HTTP 404 from api\.example\.com"):
        client.get("https://api.example.com/x")
    assert len(calls) == 1


def test_403_has_hint() -> None:
    client, _ = make_client(lambda r: httpx.Response(403))
    with pytest.raises(SourceError) as info:
        client.get("https://api.example.com/x")
    assert info.value.hint is not None
    assert "block automated access" in info.value.hint


def test_non_transport_http_error_is_wrapped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad body", request=request)

    client, sleeps = make_client(handler)
    with pytest.raises(SourceError, match=r"DecodingError for api\.example\.com"):
        client.get("https://api.example.com/x")
    assert sleeps == []  # not retried


def test_retry_statuses_constant() -> None:
    assert {429, 500, 502, 503, 504} == RETRY_STATUSES


def robots_handler(robots: Handler) -> tuple[Handler, list[str]]:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/robots.txt":
            return robots(request)
        return httpx.Response(200, text="page")

    return handler, paths


def test_robots_disallow_blocks_without_requesting() -> None:
    handler, paths = robots_handler(
        lambda r: httpx.Response(200, text="User-agent: *\nDisallow: /private\n")
    )
    client, _ = make_client(handler, respect_robots=True, min_interval_s=0)
    with pytest.raises(SourceError, match=r"blocked by robots\.txt: /private/jobs"):
        client.get("https://api.example.com/private/jobs")
    assert paths == ["/robots.txt"]
    assert client.get_text("https://api.example.com/public") == "page"


def test_robots_is_cached_per_host() -> None:
    handler, paths = robots_handler(lambda r: httpx.Response(200, text="User-agent: *\nAllow: /\n"))
    client, _ = make_client(handler, respect_robots=True, min_interval_s=0)
    client.get("https://api.example.com/a")
    client.get("https://api.example.com/b")
    assert paths.count("/robots.txt") == 1


@pytest.mark.parametrize("status", [401, 403, 404, 410])
def test_robots_4xx_means_allowed(status: int) -> None:
    handler, _ = robots_handler(lambda r: httpx.Response(status))
    client, _ = make_client(handler, respect_robots=True, min_interval_s=0)
    assert client.allowed_by_robots("https://api.example.com/anything") is True


@pytest.mark.parametrize("status", [500, 502, 503])
def test_robots_5xx_means_disallowed_for_this_run(status: int) -> None:
    handler, paths = robots_handler(lambda r: httpx.Response(status))
    client, _ = make_client(handler, respect_robots=True, min_interval_s=0)
    assert client.allowed_by_robots("https://api.example.com/anything") is False
    with pytest.raises(SourceError, match=r"blocked by robots\.txt"):
        client.get("https://api.example.com/a")
    assert paths == ["/robots.txt"]  # asked once, remembered for the run


def test_robots_unreachable_means_disallowed() -> None:
    def robots(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    handler, paths = robots_handler(robots)
    client, _ = make_client(handler, respect_robots=True, min_interval_s=0)
    with pytest.raises(SourceError, match=r"blocked by robots\.txt"):
        client.get_text("https://api.example.com/a")
    assert paths == ["/robots.txt"]


def test_redirect_target_is_checked_against_robots() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.example.com" and request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n")
        if request.url.host == "other.example.com" and request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /\n")
        if request.url.host == "api.example.com":
            return httpx.Response(302, headers={"Location": "https://other.example.com/x"})
        return httpx.Response(200, text="should not be fetched")

    client, _ = make_client(handler, respect_robots=True, min_interval_s=0)
    with pytest.raises(SourceError, match=r"blocked by robots\.txt after a redirect"):
        client.get("https://api.example.com/start")


def test_allowed_redirects_are_followed_and_limited() -> None:
    hops = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/loop":
            hops["n"] += 1
            return httpx.Response(302, headers={"Location": "/loop"})
        if request.url.path == "/old":
            return httpx.Response(301, headers={"Location": "/new"})
        return httpx.Response(200, text="new page")

    client, _ = make_client(handler, min_interval_s=0)
    assert client.get_text("https://api.example.com/old") == "new page"
    with pytest.raises(SourceError, match="too many redirects"):
        client.get("https://api.example.com/loop")
    assert hops["n"] == 6  # the first request plus five followed hops
