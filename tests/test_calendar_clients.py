"""Tests for the calendar connectors (fixture driven, no network)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from connectors.calendar.forexfactory_client import ForexFactoryClient
from connectors.calendar.investing_client import InvestingClient


class FakeFeedHttp:
    """Serves one live calendar feed payload."""

    def __init__(self, payload):
        self.payload = payload

    def get_json(self, url, params=None, headers=None):
        return self.payload

    def get_text(self, url, params=None, headers=None):
        return None


LIVE_FEED = [
    {
        "title": "Core CPI m/m",
        "country": "USD",
        "date": "2026-12-10T08:30:00-05:00",
        "impact": "high",
        "actual": "0.4",
        "forecast": "0.3",
        "previous": "0.2",
    }
]


def test_forexfactory_fixture_is_parsed(settings):
    client = ForexFactoryClient(settings=settings)
    events = client.fetch_events()

    assert events, "the bundled Forex Factory fixture must produce events"
    names = {event.event_name for event in events}
    assert "Non-Farm Payrolls Change" in names

    payrolls = next(e for e in events if e.event_name == "Non-Farm Payrolls Change")
    assert payrolls.currency == "USD"
    assert payrolls.impact == "High"
    assert payrolls.actual == pytest.approx(161.0)
    assert payrolls.forecast == pytest.approx(150.0)
    assert payrolls.previous == pytest.approx(110.0)
    assert payrolls.unit == "K"
    assert payrolls.release_time_utc == "2026-12-04T13:30:00Z"
    assert payrolls.status == "released"


def test_forexfactory_currency_filter(settings):
    client = ForexFactoryClient(settings=settings)
    usd = client.fetch_events(currencies=["USD"])
    assert usd
    assert {e.currency for e in usd} == {"USD"}


def test_forexfactory_missing_feed_falls_back_to_empty(tmp_path, settings):
    broken = replace(settings, fixtures_dir=tmp_path / "no-fixtures")
    client = ForexFactoryClient(settings=broken)
    assert client.fetch_events() == []


def test_investing_fixture_is_parsed(settings):
    client = InvestingClient(settings=settings)
    events = client.fetch_events()

    assert events
    names = {event.event_name for event in events}
    assert "Nonfarm Payrolls Change" in names

    cpi = next(e for e in events if e.event_name == "Core CPI (MoM)")
    assert cpi.impact == "High"
    assert cpi.actual == pytest.approx(0.3)
    assert cpi.forecast == pytest.approx(0.2)
    assert cpi.release_time_utc == "2026-12-10T13:30:00Z"


def test_investing_handles_multiple_payload_shapes():
    client = InvestingClient.__new__(InvestingClient)  # no network needed
    flat = [
        {
            "name": "CPI m/m",
            "currency": "USD",
            "date": "2026-12-10T13:30:00Z",
            "impact": "high",
            "actual": "0.3",
            "forecast": "0.2",
            "previous": "0.2",
        }
    ]
    assert len(client.parse_payload(flat)) == 1
    assert len(client.parse_payload({"data": flat})) == 1
    assert len(client.parse_payload({"events": {"items": flat}})) == 1
    assert client.parse_payload(None) == []


def test_investing_html_scraping():
    client = InvestingClient.__new__(InvestingClient)
    html = """
    <table>
      <tr data-event-id="9001" data-event-datetime="2026-12-16 15:00:00">
        <td class="flagCur">USD</td>
        <td class="left"><a href="#">ISM Manufacturing PMI</a></td>
        <td class="bold">54.2</td>
        <td class="gray">52.5</td>
        <td class="gray fore">52.0</td>
        <td data-event-impact><img alt="High" src="bull.png"/></td>
      </tr>
    </table>
    """
    events = client.parse_html(html)
    assert len(events) == 1
    event = events[0]
    assert event.event_name == "ISM Manufacturing PMI"
    assert event.impact == "High"
    assert event.actual == pytest.approx(54.2)
    assert event.forecast == pytest.approx(52.5)
    assert event.previous == pytest.approx(52.0)
    assert event.release_time_utc == "2026-12-16T15:00:00Z"


def test_investing_html_failure_is_not_fatal():
    client = InvestingClient.__new__(InvestingClient)
    assert client.parse_html("<html><body>blocked</body></html>") == []


# ---------------------------------------------------------------------------
# Provenance: the fixture must not look like the live feed
# ---------------------------------------------------------------------------
def test_forexfactory_fixture_events_are_labelled_as_a_fixture(settings):
    client = ForexFactoryClient(settings=settings)
    events = client.fetch_events()

    assert events, "the bundled Forex Factory fixture must produce events"
    assert {event.source for event in events} == {"forexfactory-fixture"}
    assert all(event.from_fixture for event in events)


def test_investing_fixture_events_are_labelled_as_a_fixture(settings):
    client = InvestingClient(settings=settings)
    events = client.fetch_events()

    assert events
    assert {event.source for event in events} == {"investing-fixture"}
    assert all(event.from_fixture for event in events)


def test_live_calendar_events_are_not_labelled_as_a_fixture(settings):
    live = replace(settings, offline=False)
    client = ForexFactoryClient(settings=live, http=FakeFeedHttp(LIVE_FEED))
    events = client.fetch_events()

    assert len(events) == 1
    assert events[0].source == "forexfactory"
    assert events[0].from_fixture is False
    assert events[0].actual == pytest.approx(0.4)
