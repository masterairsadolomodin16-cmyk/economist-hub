"""Base class shared by the calendar connectors."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Sequence

from config import Settings, get_settings
from connectors.base import HttpClient, load_json_file
from .models import CalendarEvent

LOGGER = logging.getLogger(__name__)


class BaseCalendarClient:
    """Common plumbing for calendar connectors.

    Subclasses implement :meth:`_fetch_live`; this class adds currency
    filtering, fixture fallbacks and defensive error handling so that a
    failing provider can never break the hub.
    """

    name = "base"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http: HttpClient | None = None,
        offline: bool | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.offline = self.settings.offline if offline is None else offline
        self.http = http or HttpClient(
            timeout=self.settings.http_timeout,
            retries=self.settings.http_retries,
            user_agent=self.settings.user_agent,
        )

    # ------------------------------------------------------------------
    def fetch_events(self, currencies: Sequence[str] | None = None) -> list[CalendarEvent]:
        """Return calendar events, filtered by currency when requested."""
        events: list[CalendarEvent] = []
        try:
            events = self._fetch_live()
        except Exception as exc:  # noqa: BLE001 - providers must never break the hub
            LOGGER.warning("[%s] live fetch failed: %s", self.name, exc)
            events = []

        if not events:
            events = self._load_fixture_events()

        if currencies:
            wanted = {c.upper() for c in currencies}
            events = [e for e in events if e.currency.upper() in wanted]
        return events

    # ------------------------------------------------------------------
    def _fetch_live(self) -> list[CalendarEvent]:  # pragma: no cover - interface
        raise NotImplementedError

    # ------------------------------------------------------------------
    @property
    def fixture_source(self) -> str:
        """The source label of an event that came from the bundled fixture.

        The live feed and the bundled fixture are different kinds of
        evidence, so the label says which one an event carries.
        """
        return f"{self.name}-fixture"

    @property
    def fixture_path(self) -> Path:
        return self.settings.fixtures_dir / "calendar" / f"{self.fixture_name}"

    fixture_name: str = "calendar_week.json"

    def _load_fixture_events(self) -> list[CalendarEvent]:
        payload = load_json_file(self.fixture_path)
        if not payload:
            LOGGER.warning("[%s] no fixture available at %s", self.name, self.fixture_path)
            return []
        events = self.parse_payload(payload)
        # The fixture is a recorded week, not the live feed: the events say
        # so in their own source label.
        for event in events:
            event.source = self.fixture_source
            event.from_fixture = True
        LOGGER.warning(
            "[%s] live source unavailable - using the bundled fixture (%s events)",
            self.name,
            len(events),
        )
        return events

    def parse_payload(self, payload: Any) -> list[CalendarEvent]:  # pragma: no cover
        raise NotImplementedError
