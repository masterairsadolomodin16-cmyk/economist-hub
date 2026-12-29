"""Tests for the sync pipeline (calendar + macro modes)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from connectors.calendar.models import CalendarEvent
from db.database import Database
from pipelines.notify import WebhookResult
from pipelines.sync_hub import export_curated, sync_calendar, sync_macro


class StubCalendarClient:
    """Calendar client returning a fixed list of events."""

    name = "stub"

    def __init__(self, events):
        self.events = events

    def fetch_events(self, currencies=None):
        if not currencies:
            return list(self.events)
        wanted = {c.upper() for c in currencies}
        return [e for e in self.events if e.currency.upper() in wanted]


class StubNotifier:
    """Webhook notifier that records what would have been sent."""

    def __init__(self):
        self.sent = []

    def send(self, event):
        self.sent.append(event)
        return WebhookResult(ok=True, channel="stub", status="sent", http_code=200)


class StubFredClient:
    """FRED client returning one synthetic series."""

    def __init__(self, series_id="UNRATE", values=None):
        self.series_id = series_id
        self.values = values or [4.1, 4.0, 3.9]
        self.fetched = []

    def fetch_many(self, series_ids=None, **kwargs):
        self.fetched.append(list(series_ids or []))
        return [
            type(
                "Series",
                (),
                {
                    "series_id": self.series_id,
                    "observations": [
                        {
                            "obs_date": f"2026-{10 + index:02d}-01",
                            "value": value,
                            "vintage_date": "2026-12-01",
                        }
                        for index, value in enumerate(self.values)
                    ],
                    "meta": {"title": "Stub"},
                    "source": "fred",
                },
            )()
        ]


def _event(name="CPI m/m", impact="High", actual=None, forecast=0.3, minutes_ago=30):
    """Build a calendar event ``minutes_ago`` before now (inside the alert window)."""
    from datetime import datetime, timedelta, timezone

    stamp = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return CalendarEvent(
        source="forexfactory",
        event_name=name,
        currency="USD",
        release_time_utc=stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        impact=impact,
        actual=actual,
        forecast=forecast,
        previous=0.2,
        unit="%" if forecast is not None and forecast < 10 else None,
    )


def test_calendar_sync_inserts_events_without_alerts(db: Database, settings):
    notifier = StubNotifier()
    report = sync_calendar(
        db,
        settings,
        clients=[StubCalendarClient([_event(actual=None)])],
        notifier=notifier,
    )

    assert report.inserted_events == 1
    assert report.newly_released == 0
    assert notifier.sent == []
    assert len(db.calendar_events()) == 1


def test_calendar_sync_alerts_on_a_new_actual(db: Database, settings):
    notifier = StubNotifier()
    sync_calendar(
        db,
        settings,
        clients=[StubCalendarClient([_event(actual=None)])],
        notifier=notifier,
    )
    report = sync_calendar(
        db,
        settings,
        clients=[StubCalendarClient([_event(actual=0.4)])],
        notifier=notifier,
    )

    assert report.newly_released == 1
    assert report.alerts_sent == 1
    assert len(notifier.sent) == 1
    payload = notifier.sent[0]
    assert payload["event_name"] == "CPI m/m"
    assert payload["actual"] == pytest.approx(0.4)
    assert payload["polarity_signal"] == "bullish_usd"

    stored = db.calendar_events()[0]
    assert stored["status"] == "released"
    assert stored["surprise"] == pytest.approx(0.1)


def test_medium_impact_events_without_keywords_do_not_alert(db: Database, settings):
    notifier = StubNotifier()
    sync_calendar(
        db,
        settings,
        clients=[StubCalendarClient([_event(name="Widgets Index", impact="Low", actual=None)])],
        notifier=notifier,
    )
    report = sync_calendar(
        db,
        settings,
        clients=[StubCalendarClient([_event(name="Widgets Index", impact="Low", actual=1.0)])],
        notifier=notifier,
    )
    assert report.newly_released == 1
    assert report.alerts_sent == 0


def test_dry_run_does_not_send_webhooks(db: Database, settings):
    notifier = StubNotifier()
    report = sync_calendar(
        db,
        settings,
        clients=[StubCalendarClient([_event(actual=0.4)])],
        notifier=notifier,
        dry_run=True,
    )
    assert report.alerts_sent == 0
    assert report.alerts and report.alerts[0]["status"] == "dry-run"


def test_macro_sync_persists_observations(db: Database, settings):
    client = StubFredClient()
    report = sync_macro(db, settings, client=client, export=False)

    assert report.new_observations == 3
    assert db.latest_observation("UNRATE")["value"] == pytest.approx(3.9)

    # A second run must not create duplicate observations
    second = sync_macro(db, settings, client=client, export=False)
    assert second.new_observations == 0


def test_curated_export_writes_snapshots(db: Database, settings):
    sync_macro(db, settings, client=StubFredClient(), export=False)
    notes = export_curated(db, settings)

    assert notes
    written = list(settings.curated_dir.glob("macro_series.*"))
    assert written, "curated export must produce a macro snapshot"
