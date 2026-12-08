"""Shared pytest configuration and fixtures.

* Autouse network guard: ``socket.socket.connect`` raises unless the test is
  marked ``@pytest.mark.network``. Network tests are skipped unless
  ``--run-network`` is given.
* Fixtures: ``fixtures_dir``, ``load_fixture``, ``make_job``, ``sample_profile``,
  ``example_loaded_profile``.
"""

from __future__ import annotations

import itertools
import shutil
import socket
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from job_scout.interfaces import Job, LoadedProfile, Profile, SkillsConfig

REPO_ROOT = Path(__file__).resolve().parent.parent


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the ``--run-network`` option."""
    parser.addoption(
        "--run-network",
        action="store_true",
        default=False,
        help="Run tests marked @pytest.mark.network (real network access).",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the ``network`` marker (also declared in pyproject.toml)."""
    config.addinivalue_line("markers", "network: test needs real network access")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip network tests unless ``--run-network`` is given."""
    if config.getoption("--run-network"):
        return
    skip = pytest.mark.skip(reason="needs --run-network")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _network_guard(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[None]:
    """Fail any test that opens a socket, unless it is marked ``network``."""
    if request.node.get_closest_marker("network") is not None:
        yield
        return

    def guarded_connect(self: socket.socket, address: Any, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError(
            f"Network access blocked in tests (tried to connect to {address!r}). "
            "Use httpx.MockTransport / monkeypatch, or mark the test @pytest.mark.network."
        )

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    yield


@pytest.fixture
def fixtures_dir() -> Path:
    """Directory holding recorded payloads: ``tests/fixtures``."""
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def load_fixture(fixtures_dir: Path) -> Callable[[str, str], str]:
    """Return ``load(source, name) -> str`` reading ``tests/fixtures/<source>/<name>``."""

    def _load(source: str, name: str) -> str:
        return (fixtures_dir / source / name).read_text(encoding="utf-8")

    return _load


@pytest.fixture
def make_job() -> Callable[..., Job]:
    """Factory building a valid ``Job``; keyword overrides replace the defaults."""
    counter = itertools.count(1)

    def _make(**overrides: Any) -> Job:
        n = next(counter)
        data: dict[str, Any] = {
            "title": "Data Engineer",
            "company": "Acme Corp",
            "location": "Paris, France",
            "description": "Build data pipelines with Python and SQL.",
            "url": f"https://example.com/jobs/{n}",
            "source": "demo",
        }
        data.update(overrides)
        return Job(**data)

    return _make


@pytest.fixture
def sample_profile() -> Profile:
    """A small valid profile for unit tests."""
    return Profile(
        name="sample",
        target_titles=["Data Engineer"],
        skills=SkillsConfig(must_have=["Python", "SQL"], nice_to_have=["Airflow"]),
        countries=["FR"],
        languages=["en", "fr"],
    )


@pytest.fixture
def example_loaded_profile(tmp_path: Path) -> LoadedProfile:
    """Copy ``profiles/_example`` into ``tmp_path`` and load it.

    Skips when the example profile does not exist yet (it is owned by WP10).
    """
    source = REPO_ROOT / "profiles" / "_example"
    if not source.is_dir():
        pytest.skip("profiles/_example does not exist yet")
    shutil.copytree(source, tmp_path / "_example")
    from job_scout.profile_loader import load_profile

    return load_profile("_example", tmp_path)


@pytest.fixture(autouse=True)
def _plain_cli_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep CLI help output free of colour codes so assertions work in CI.

    Rich switches colour on when it sees ``GITHUB_ACTIONS``, which splits
    option names such as ``--all`` with escape sequences.
    """
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)
