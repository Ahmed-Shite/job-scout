"""The only HTTP client sources may use (WP-S0).

Polite by construction: honest user agent, per-host rate limit, retries with
backoff, ``Retry-After`` support and robots.txt. No proxies, no evasion.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Mapping
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import Any, Self
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from job_scout import __version__
from job_scout.interfaces import SourceError

logger = logging.getLogger(__name__)

USER_AGENT: str = (
    f"job-scout/{__version__} "
    "(+https://github.com/job-scout/job-scout; personal job search, respects robots.txt)"
)
RETRY_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
MAX_DELAY_S = 30.0
MAX_REDIRECTS = 5
_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})


def _retry_after_seconds(value: str | None) -> float | None:
    """Parse a ``Retry-After`` header (seconds or HTTP date); None if absent/invalid."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, when.timestamp() - time.time())


def _disallow_all() -> RobotFileParser:
    """A robots.txt parser that forbids everything (robots.txt unreachable, RFC 9309)."""
    parser = RobotFileParser()
    parser.parse(["User-agent: *", "Disallow: /"])
    return parser


class HttpClient:
    """Polite HTTP client: rate limit, retries with backoff, robots.txt."""

    def __init__(
        self,
        source: str,
        *,
        min_interval_s: float = 1.0,
        timeout_s: float = 20.0,
        max_retries: int = 3,
        backoff_base_s: float = 1.0,
        respect_robots: bool = True,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Create the client; no network access."""
        self._source = source
        self._min_interval_s = min_interval_s
        self._max_retries = max_retries
        self._backoff_base_s = backoff_base_s
        self._respect_robots = respect_robots
        self._sleep = sleep
        self._last_request: dict[str, float] = {}
        self._robots: dict[str, RobotFileParser | None] = {}
        self._client = httpx.Client(
            timeout=timeout_s,
            follow_redirects=False,  # redirects are followed in ``_send``, robots-checked
            headers={"User-Agent": USER_AGENT},
            transport=transport,
        )

    # -- public API ---------------------------------------------------------

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        """GET with rate limiting, robots.txt and retries; raises ``SourceError``."""
        if self._respect_robots and not self.allowed_by_robots(url):
            raise SourceError(self._source, f"blocked by robots.txt: {urlsplit(url).path or '/'}")
        host = urlsplit(url).netloc
        for attempt in range(self._max_retries + 1):
            final = attempt == self._max_retries
            response = self._attempt(url, host, params, headers, attempt, final)
            if response is not None:
                return response
        raise SourceError(self._source, f"request to {host} failed")  # pragma: no cover

    def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """GET and decode the JSON body."""
        response = self.get(url, params=params, headers=headers)
        try:
            return response.json()
        except ValueError as exc:
            host = urlsplit(url).netloc
            raise SourceError(self._source, f"invalid JSON from {host}") from exc

    def get_text(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> str:
        """GET and return the text body."""
        return self.get(url, params=params, headers=headers).text

    def allowed_by_robots(self, url: str) -> bool:
        """Whether robots.txt allows fetching ``url``.

        RFC 9309: a 4xx answer for robots.txt means "no rules" (allowed); a 5xx
        answer or a network error means "unreachable", so the whole site is
        treated as disallowed for this run.
        """
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            self._robots[origin] = self._load_robots(origin)
        parser = self._robots[origin]
        return True if parser is None else parser.can_fetch(USER_AGENT, url)

    def _send(
        self,
        url: str,
        params: Mapping[str, str | int] | None,
        headers: Mapping[str, str] | None,
    ) -> httpx.Response:
        """One GET that follows up to ``MAX_REDIRECTS`` redirects, checking robots at each hop."""
        current = url
        for hop in range(MAX_REDIRECTS + 1):
            self._wait_for_slot(urlsplit(current).netloc)
            same_host = urlsplit(current).netloc == urlsplit(url).netloc
            response = self._client.get(
                current,
                params=params if hop == 0 else None,
                headers=headers if same_host else None,
            )
            target = self._redirect_target(current, response)
            if target is None:
                return response
            if self._respect_robots and not self.allowed_by_robots(target):
                raise SourceError(
                    self._source,
                    f"blocked by robots.txt after a redirect: {urlsplit(target).path or '/'}",
                )
            current = target
        raise SourceError(self._source, f"too many redirects from {urlsplit(url).netloc}")

    @staticmethod
    def _redirect_target(current: str, response: httpx.Response) -> str | None:
        location = response.headers.get("Location")
        if response.status_code not in _REDIRECT_STATUSES or not location:
            return None
        target = urljoin(current, location)
        return target if urlsplit(target).scheme in ("http", "https") else None

    def close(self) -> None:
        """Close the underlying client."""
        self._client.close()

    def __enter__(self) -> Self:
        """Enter the context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the client."""
        self.close()

    # -- internals ----------------------------------------------------------

    def _wait_for_slot(self, host: str) -> None:
        """Sleep so that two requests to ``host`` are at least ``min_interval_s`` apart."""
        last = self._last_request.get(host)
        if last is not None:
            wait = self._min_interval_s - (time.monotonic() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_request[host] = time.monotonic()

    def _load_robots(self, origin: str) -> RobotFileParser | None:
        """Fetch and parse robots.txt once; None means 'treat as allowed'."""
        host = urlsplit(origin).netloc
        parser = RobotFileParser()
        try:
            response = self._fetch_robots(f"{origin}/robots.txt")
        except httpx.HTTPError as exc:
            logger.debug("robots.txt unreachable host=%s error=%s", host, type(exc).__name__)
            return _disallow_all()
        if response.status_code >= 500 or response.is_redirect:
            logger.debug("robots.txt unavailable host=%s status=%d", host, response.status_code)
            return _disallow_all()
        if response.status_code >= 400:
            return None
        parser.parse(response.text.splitlines())
        return parser

    def _fetch_robots(self, url: str) -> httpx.Response:
        """GET robots.txt, following up to ``MAX_REDIRECTS`` redirects (no robots check)."""
        self._wait_for_slot(urlsplit(url).netloc)
        response = self._client.get(url)
        for _ in range(MAX_REDIRECTS):
            target = self._redirect_target(url, response)
            if target is None:
                break
            self._wait_for_slot(urlsplit(target).netloc)
            url = target
            response = self._client.get(url)
        return response

    def _delay(self, host: str, attempt: int, response: httpx.Response | None) -> float:
        """Backoff delay for the given attempt; ``Retry-After`` wins when present.

        A ``Retry-After`` above ``MAX_DELAY_S`` means the site wants us gone for
        a while: give up instead of retrying sooner than it asked.
        """
        if response is not None:
            hinted = _retry_after_seconds(response.headers.get("Retry-After"))
            if hinted is not None:
                if hinted > MAX_DELAY_S:
                    raise SourceError(
                        self._source,
                        f"{host} asked to wait {hinted:.0f}s (Retry-After); giving up for this run",
                    )
                return hinted
        delay = self._backoff_base_s * 2.0**attempt + random.uniform(0, 0.5)
        return min(delay, MAX_DELAY_S)

    def _attempt(
        self,
        url: str,
        host: str,
        params: Mapping[str, str | int] | None,
        headers: Mapping[str, str] | None,
        attempt: int,
        final: bool,
    ) -> httpx.Response | None:
        """One request. Returns the response, or None to retry; raises on final failure."""
        try:
            response = self._send(url, params, headers)
        except httpx.TransportError as exc:
            if final:
                msg = f"{type(exc).__name__} contacting {host} after {attempt + 1} attempts"
                raise SourceError(self._source, msg) from exc
            self._back_off(host, attempt, None, type(exc).__name__)
            return None
        except httpx.HTTPError as exc:
            raise SourceError(self._source, f"{type(exc).__name__} for {host}") from exc
        code = response.status_code
        if code in RETRY_STATUSES:
            if final:
                msg = f"HTTP {code} from {host} after {attempt + 1} attempts"
                raise SourceError(self._source, msg)
            self._back_off(host, attempt, response, f"HTTP {code}")
            return None
        if code >= 400:
            hint = "the site may block automated access" if code == 403 else None
            raise SourceError(self._source, f"HTTP {code} from {host}", hint=hint)
        return response

    def _back_off(
        self, host: str, attempt: int, response: httpx.Response | None, reason: str
    ) -> None:
        """Sleep before the next attempt."""
        delay = self._delay(host, attempt, response)
        logger.debug("retrying host=%s reason=%s delay_s=%.1f", host, reason, delay)
        self._sleep(delay)
