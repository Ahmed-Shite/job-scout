"""Fan-out of the digest to the enabled notification channels (WP9b)."""

from __future__ import annotations

from collections.abc import Sequence

from job_scout.interfaces import Profile, ScoredJob, Settings


def send_notifications(
    profile: Profile,
    settings: Settings,
    entries: Sequence[ScoredJob],
    html: str,
    markdown: str,
) -> list[str]:
    """Deliver to every enabled channel; returns channels delivered, never raises."""
    raise NotImplementedError
