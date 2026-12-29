"""Forex Factory weekly calendar connector.

The public weekly feed (``ff_calendar_thisweek.json`` / ``ff_calendar_nextweek.json``)
is a plain JSON document published by Forex Factory and is the same feed the
classic calendar widgets consume.  When the feed is unavailable (rate limits,
captcha, network restrictions) the connector transparently falls back to the
bundled local fixture so the rest of the hub keeps working.
"""

from __future__ import annotations

import logging
from typing import Any

from .base import BaseCalendarClient
from .models import CalendarEvent, parse_value, to_utc_iso

LOGGER = logging.getLogger(__name__)

SOURCE = "forexfactory"

_IMPACT_ALIASES = {
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "holiday": "Holiday",
    "": None,
}


class ForexFactoryClient(BaseCalendarClient):
    """Reads the public Forex Factory weekly calendar JSON feed."""

    name = SOURCE
    fixture_name = "forexfactory_week.json"

    # ------------------------------------------------------------------
    def _fetch_live(self) -> list[CalendarEvent]:
        if self.offline:
            LOGGER.info("[%s] offline mode - skipping network", self.name)
            return []

        events: list[CalendarEvent] = []
        seen: set[tuple[str, str]] = set()

        for url in self.settings.ff_feed_urls:
            payload = self.http.get_json(url)
            if not isinstance(payload, list):
                LOGGER.warning("[%s] feed unavailable: %s", self.name, url)
                continue
            LOGGER.info("[%s] fetched %s events from %s", self.name, len(payload), url)
            for event in self.parse_payload(payload):
                key = (event.event_name, event.release_time_utc)
                if key in seen:
                    continue
                seen.add(key)
                events.append(event)

        return events

    # ------------------------------------------------------------------
    def parse_payload(self, payload: Any) -> list[CalendarEvent]:
        """Convert the raw feed payload into :class:`CalendarEvent` objects."""
        if isinstance(payload, dict):
            payload = payload.get("events") or payload.get("data") or []
        events: list[CalendarEvent] = []

        for item in payload or []:
            if not isinstance(item, dict):
                continue
            name = (item.get("title") or item.get("name") or "").strip()
            currency = (item.get("country") or item.get("currency") or "").strip().upper()
            release = to_utc_iso(item.get("date") or item.get("datetime"))
            if not name or not release:
                continue

            impact_raw = str(item.get("impact") or "").strip().lower()
            impact = _IMPACT_ALIASES.get(impact_raw, item.get("impact"))

            actual, unit_actual = parse_value(item.get("actual"))
            forecast, unit_forecast = parse_value(item.get("forecast"))
            previous, unit_previous = parse_value(item.get("previous"))
            unit = unit_actual or unit_forecast or unit_previous

            raw_actual = item.get("actual")
            raw_forecast = item.get("forecast")
            raw_previous = item.get("previous")

            events.append(
                CalendarEvent(
                    source=SOURCE,
                    event_name=name,
                    currency=currency,
                    release_time_utc=release,
                    impact=impact,
                    actual=actual,
                    forecast=forecast,
                    previous=previous,
                    raw_actual=None if raw_actual is None else str(raw_actual),
                    raw_forecast=None if raw_forecast is None else str(raw_forecast),
                    raw_previous=None if raw_previous is None else str(raw_previous),
                    unit=unit,
                    source_event_id=f"ff:{name}:{release}",
                    status="released" if actual is not None else "upcoming",
                )
            )
        return events
