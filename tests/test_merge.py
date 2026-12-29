"""Tests for the cross-source de-duplication / merge stage."""

from __future__ import annotations

import pytest

from connectors.calendar import merge_events
from connectors.calendar.merge import canonical_name
from connectors.calendar.forexfactory_client import ForexFactoryClient
from connectors.calendar.investing_client import InvestingClient


@pytest.mark.parametrize(
    "left,right",
    [
        ("Non-Farm Payrolls Change", "Nonfarm Payrolls Change"),
        ("Core CPI m/m", "Core CPI (MoM)"),
        ("Retail Sales m/m", "Retail Sales (MoM)"),
        ("CPI m/m", "Consumer Price Index MoM"),
    ],
)
def test_cross_provider_names_canonicalise(left, right):
    assert canonical_name(left) == canonical_name(right)


def test_forex_and_investing_events_are_deduplicated(settings):
    ff = ForexFactoryClient(settings=settings).fetch_events(currencies=["USD"])
    investing = InvestingClient(settings=settings).fetch_events(currencies=["USD"])
    assert ff and investing

    merged = merge_events(ff + investing, tolerance_minutes=settings.dedupe_tolerance_minutes)

    keys = [event.event_key for event in merged]
    assert len(keys) == len(set(keys)), "merged events must be unique"

    payrolls = [
        event for event in merged if canonical_name(event.event_name) == "nonfarm payrolls"
    ]
    assert len(payrolls) == 1
    assert set(payrolls[0].sources) == {"forexfactory", "investing"}
    assert payrolls[0].actual == pytest.approx(161.0)
    assert payrolls[0].surprise == pytest.approx(11.0)


def test_events_outside_the_tolerance_stay_separate(settings):
    from connectors.calendar.models import CalendarEvent

    early = CalendarEvent(
        source="forexfactory",
        event_name="Initial Jobless Claims",
        currency="USD",
        release_time_utc="2026-12-10T13:30:00Z",
        impact="Medium",
        forecast=215.0,
        unit="K",
    )
    late = CalendarEvent(
        source="investing",
        event_name="Initial Jobless Claims",
        currency="USD",
        release_time_utc="2026-12-17T13:30:00Z",
        impact="Medium",
        forecast=210.0,
        unit="K",
    )
    merged = merge_events([early, late], tolerance_minutes=90)
    assert len(merged) == 2


def test_merged_event_carries_surprise_and_bias(settings):
    ff = ForexFactoryClient(settings=settings).fetch_events(currencies=["USD"])
    merged = merge_events(ff, tolerance_minutes=settings.dedupe_tolerance_minutes)

    cpi = next(event for event in merged if event.event_name == "CPI m/m")
    assert cpi.surprise == pytest.approx(0.1)
    assert cpi.polarity_signal == "bullish_usd"
    assert cpi.status == "released"

    unemployment = next(
        event for event in merged if event.event_name == "Unemployment Rate"
    )
    # Unemployment came in *below* the forecast -> tighter labour market.
    assert unemployment.surprise == pytest.approx(-0.1)
    assert unemployment.polarity_signal == "bullish_usd"

    upcoming = next(event for event in merged if event.event_name == "Chicago PMI")
    assert upcoming.status == "upcoming"
    assert upcoming.actual is None
