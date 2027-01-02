"""Investing.com economic calendar connector.

Investing.com has no supported public API, so this adapter speaks three
optional protocols and degrades gracefully between them:

1. **Generic JSON endpoint** (``INVESTING_API_URL``) - any URL returning the
   event list in one of the common shapes.
2. **Apify actor** (``APIFY_TOKEN`` + ``INVESTING_APIFY_ACTOR``) - a hosted
   scraper, useful when a deployment is rate limited.
3. **Best-effort HTML scrape** of the public calendar page.

If every protocol fails the connector falls back to the bundled fixture, so a
markup change on investing.com can never take the hub down.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable

from ..base import browser_headers
from .base import BaseCalendarClient
from .models import CalendarEvent, parse_value, to_utc_iso

LOGGER = logging.getLogger(__name__)

SOURCE = "investing"
CALENDAR_URL = "https://www.investing.com/economic-calendar/"

_IMPACT_ALIASES = {
    "high": "High",
    "medium": "Medium",
    "med": "Medium",
    "low": "Low",
    "holiday": "Holiday",
    "3": "High",
    "2": "Medium",
    "1": "Low",
    "": None,
}

_NAME_KEYS = ("name", "event", "event_name", "eventName", "title")
_TIME_KEYS = (
    "release_time_utc",
    "releaseTimeUtc",
    "date_utc",
    "dateUtc",
    "release_time",
    "releaseTime",
    "datetime",
    "date",
    "time",
    "publish_time",
)
_ID_KEYS = ("id", "event_id", "eventId", "pair_ID", "pairId")
_IMPACT_KEYS = ("impact", "importance", "volatility", "significance")
_ACTUAL_KEYS = ("actual", "value", "actualValue", "act")
_FORECAST_KEYS = ("forecast", "forecastValue", "fore")
_PREVIOUS_KEYS = ("previous", "prev", "previousValue")
_CURRENCY_KEYS = ("currency", "cur", "country", "countryCode")


def _first(payload: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in payload and payload[key] not in (None, ""):
            return payload[key]
    return None


def _normalise_impact(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    return _IMPACT_ALIASES.get(text, str(value).strip() or None)


class InvestingClient(BaseCalendarClient):
    """Reads USD events from investing.com through a pluggable provider."""

    name = SOURCE
    fixture_name = "investing_week.json"

    # ------------------------------------------------------------------
    def _fetch_live(self) -> list[CalendarEvent]:
        if self.offline:
            LOGGER.info("[%s] offline mode - skipping network", self.name)
            return []

        events: list[CalendarEvent] = []

        if self.settings.investing_api_url:
            payload = self.http.get_json(
                self.settings.investing_api_url,
                headers=browser_headers(self.settings.investing_api_url),
            )
            parsed = self.parse_payload(payload) if payload else []
            if parsed:
                LOGGER.info("[%s] JSON provider returned %s events", self.name, len(parsed))
                events.extend(parsed)
            else:
                LOGGER.warning("[%s] JSON provider returned no usable events", self.name)

        if not events and self.settings.apify_token and self.settings.investing_apify_actor:
            payload = self._fetch_apify()
            parsed = self.parse_payload(payload) if payload else []
            if parsed:
                LOGGER.info("[%s] Apify provider returned %s events", self.name, len(parsed))
                events.extend(parsed)
            else:
                LOGGER.warning("[%s] Apify provider returned no usable events", self.name)

        if not events and self.settings.investing_scrape_enabled:
            html = self.http.get_text(
                CALENDAR_URL, headers=browser_headers(CALENDAR_URL)
            )
            parsed = self.parse_html(html) if html else []
            if parsed:
                LOGGER.info("[%s] scraped %s events", self.name, len(parsed))
                events.extend(parsed)
            else:
                LOGGER.warning("[%s] HTML scrape returned no usable events", self.name)

        return events

    # ------------------------------------------------------------------
    def _fetch_apify(self) -> Any:
        actor = self.settings.investing_apify_actor or ""
        url = (
            f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-results"
            f"?token={self.settings.apify_token}"
        )
        return self.http.get_json(url, headers={"Content-Type": "application/json"})

    # ------------------------------------------------------------------
    def parse_payload(self, payload: Any) -> list[CalendarEvent]:
        """Parse a JSON payload from any of the supported providers."""
        items = self._extract_items(payload)
        events: list[CalendarEvent] = []

        for item in items:
            if not isinstance(item, dict):
                continue
            name = _first(item, _NAME_KEYS)
            release = to_utc_iso(_first(item, _TIME_KEYS))
            if not name or not release:
                continue

            currency_raw = _first(item, _CURRENCY_KEYS)
            currency = str(currency_raw).strip().upper() if currency_raw else "USD"

            actual, unit_a = parse_value(_first(item, _ACTUAL_KEYS))
            forecast, unit_f = parse_value(_first(item, _FORECAST_KEYS))
            previous, unit_p = parse_value(_first(item, _PREVIOUS_KEYS))

            raw_actual = _first(item, _ACTUAL_KEYS)
            raw_forecast = _first(item, _FORECAST_KEYS)
            raw_previous = _first(item, _PREVIOUS_KEYS)

            event_id = _first(item, _ID_KEYS)

            events.append(
                CalendarEvent(
                    source=SOURCE,
                    event_name=str(name).strip(),
                    currency=currency,
                    release_time_utc=release,
                    impact=_normalise_impact(_first(item, _IMPACT_KEYS)),
                    actual=actual,
                    forecast=forecast,
                    previous=previous,
                    raw_actual=None if raw_actual is None else str(raw_actual),
                    raw_forecast=None if raw_forecast is None else str(raw_forecast),
                    raw_previous=None if raw_previous is None else str(raw_previous),
                    unit=unit_a or unit_f or unit_p,
                    source_event_id=f"inv:{event_id}" if event_id else None,
                    status="released" if actual is not None else "upcoming",
                )
            )
        return events

    @staticmethod
    def _extract_items(payload: Any) -> list[Any]:
        """Dig the event list out of the many shapes providers use."""
        if payload is None:
            return []
        if isinstance(payload, list):
            if payload and isinstance(payload[0], list):
                # Apify nests the dataset one level deeper.
                flat: list[Any] = []
                for chunk in payload:
                    flat.extend(chunk or [])
                return flat
            return payload
        if isinstance(payload, dict):
            for key in ("data", "events", "items", "results", "records", "economicCalendar"):
                if key in payload:
                    inner = payload[key]
                    if isinstance(inner, list):
                        return inner
                    if isinstance(inner, dict):
                        return InvestingClient._extract_items(inner)
            return []
        return []

    # ------------------------------------------------------------------
    def parse_html(self, html: str) -> list[CalendarEvent]:
        """Best-effort parse of the public investing.com calendar markup."""
        events: list[CalendarEvent] = []
        try:
            from bs4 import BeautifulSoup  # local import keeps the module light
        except Exception:  # pragma: no cover - bs4 is a hard dependency
            LOGGER.warning("[%s] beautifulsoup4 unavailable, skipping HTML parse", self.name)
            return []

        soup = BeautifulSoup(html, "lxml")
        rows = soup.select("tr[data-event-id]")
        if not rows:
            LOGGER.warning("[%s] no event rows found in markup", self.name)
            return []

        for row in rows:
            name_node = row.select_one("td.text-left a") or row.select_one("td.left")
            name = name_node.get_text(" ", strip=True) if name_node else None
            if not name:
                continue

            release = to_utc_iso(row.get("data-event-datetime"))
            if not release:
                time_node = row.select_one("td.time")
                release = to_utc_iso(time_node.get_text(" ", strip=True) if time_node else None)
            if not release:
                continue

            actual_node = row.select_one("td.bold")
            gray_nodes = row.select("td.gray")
            # investing.com marks the *previous* column with the extra
            # "fore" class, the forecast is the first plain grey cell.
            forecast_node = next(
                (
                    node
                    for node in gray_nodes
                    if "fore" not in (node.get("class") or [])
                ),
                None,
            )
            previous_node = next(
                (
                    node
                    for node in gray_nodes
                    if "fore" in (node.get("class") or [])
                ),
                None,
            )
            if forecast_node is None and len(gray_nodes) > 1:
                forecast_node = gray_nodes[0]
            if previous_node is None and len(gray_nodes) > 1:
                previous_node = gray_nodes[1]

            impact_node = row.select_one("td[data-event-impact] img") or row.select_one(
                "td.sentiment img"
            )
            impact = None
            if impact_node is not None:
                impact = _normalise_impact(
                    impact_node.get("alt") or impact_node.get("data-img_key")
                )

            currency_node = row.select_one("td.flagCur")
            currency = (
                currency_node.get_text(strip=True).upper()
                if currency_node
                else (row.get("data-currency") or "USD")
            )

            raw_actual = actual_node.get_text(strip=True) if actual_node else None
            raw_forecast = forecast_node.get_text(strip=True) if forecast_node else None
            raw_previous = previous_node.get_text(strip=True) if previous_node else None

            actual, unit_a = parse_value(raw_actual)
            forecast, unit_f = parse_value(raw_forecast)
            previous, unit_p = parse_value(raw_previous)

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
                    raw_actual=raw_actual or None,
                    raw_forecast=raw_forecast or None,
                    raw_previous=raw_previous or None,
                    unit=unit_a or unit_f or unit_p,
                    source_event_id=f"inv:{row.get('data-event-id')}",
                    status="released" if actual is not None else "upcoming",
                )
            )
        return events


__all__ = ["InvestingClient", "re"]
