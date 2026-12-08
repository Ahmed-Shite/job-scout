"""Health checks do not contact sources that are switched off."""

from __future__ import annotations

from job_scout.interfaces import HealthStatus, Job, Profile, SourceHealth
from job_scout.sources import registry


class FakeSource:
    description = "fake"
    disabled_reason: str | None = None

    def __init__(self, name: str, *, enabled: bool = True, error: str | None = None) -> None:
        self.name = name
        self.enabled_by_default = enabled
        self._error = error

    def fetch(self, profile: Profile, limit: int) -> list[Job]:
        return []

    def health_check(self) -> SourceHealth:
        if self._error:
            raise RuntimeError(self._error)
        return SourceHealth(name=self.name, status=HealthStatus.OK)


def test_sources_that_are_off_are_not_contacted() -> None:
    off = FakeSource("off", enabled=False, error="must not be called")
    off.disabled_reason = "blocks automated clients"
    health = registry.check_health([off, FakeSource("on")])
    assert [h.name for h in health] == ["off", "on"]
    assert health[0].status is HealthStatus.DISABLED
    assert health[0].message == "off — blocks automated clients"
    assert health[1].status is HealthStatus.OK


def test_include_off_contacts_everything() -> None:
    (health,) = registry.check_health(
        [FakeSource("off", enabled=False, error="broken")], include_off=True
    )
    assert health.status is HealthStatus.FAILING


def test_profile_state_wins_over_the_default() -> None:
    sources = [FakeSource("a", enabled=False), FakeSource("b", enabled=True)]
    health = registry.check_health(sources, enabled={"a": True, "b": False})
    assert [h.status for h in health] == [HealthStatus.OK, HealthStatus.DISABLED]
