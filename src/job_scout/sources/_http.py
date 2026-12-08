"""The only HTTP client sources may use (WP-S0)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any, Self

import httpx

from job_scout import __version__

USER_AGENT: str = (
    f"job-scout/{__version__} "
    "(+https://github.com/job-scout/job-scout; personal job search, respects robots.txt)"
)
RETRY_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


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
        raise NotImplementedError

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        """GET with rate limiting, robots.txt and retries; raises ``SourceError``."""
        raise NotImplementedError

    def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """GET and decode the JSON body."""
        raise NotImplementedError

    def get_text(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> str:
        """GET and return the text body."""
        raise NotImplementedError

    def allowed_by_robots(self, url: str) -> bool:
        """Whether robots.txt allows fetching ``url``."""
        raise NotImplementedError

    def close(self) -> None:
        """Close the underlying client."""
        raise NotImplementedError

    def __enter__(self) -> Self:
        """Enter the context manager."""
        raise NotImplementedError

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the client."""
        raise NotImplementedError
