"""Tests for the SQLite storage layer."""

from __future__ import annotations

import pytest

from db.database import Database


def _observations(value: float, obs_date: str = "2026-11-01"):
    return [{"obs_date": obs_date, "value": value, "vintage_date": "2026-12-01"}]


def test_new_observation_is_counted(db: Database):
    result = db.upsert_macro_observations("CPIAUCSL", _observations(315.4))
    assert result.new_observations == 1
    assert result.revised_observations == 0

    latest = db.latest_observation("CPIAUCSL")
    assert latest["value"] == pytest.approx(315.4)
    assert latest["obs_date"] == "2026-11-01"


def test_unchanged_observation_is_not_duplicated(db: Database):
    db.upsert_macro_observations("CPIAUCSL", _observations(315.4))
    result = db.upsert_macro_observations(
        "CPIAUCSL", [{"obs_date": "2026-11-01", "value": 315.4, "vintage_date": "2026-12-08"}]
    )
    assert result.unchanged_observations == 1
    assert result.new_observations == 0
    assert result.revised_observations == 0

    vintages = db.macro_vintages("CPIAUCSL", "2026-11-01")
    assert len(vintages) == 1, "unchanged values must not create a new vintage"


def test_revision_is_stored_as_a_new_vintage(db: Database):
    db.upsert_macro_observations("CPIAUCSL", _observations(315.4))
    result = db.upsert_macro_observations(
        "CPIAUCSL", [{"obs_date": "2026-11-01", "value": 316.1, "vintage_date": "2026-12-15"}]
    )
    assert result.revised_observations == 1
    revision = result.revisions[0]
    assert revision["old_value"] == pytest.approx(315.4)
    assert revision["new_value"] == pytest.approx(316.1)

    vintages = db.macro_vintages("CPIAUCSL", "2026-11-01")
    assert len(vintages) == 2
    assert db.latest_observation("CPIAUCSL")["value"] == pytest.approx(316.1)


def test_calendar_event_insert_then_release(db: Database):
    event = {
        "event_id": "abc123",
        "source": "forexfactory",
        "event_name": "CPI m/m",
        "currency": "USD",
        "impact": "High",
        "release_time_utc": "2026-12-10T13:30:00Z",
        "actual": None,
        "forecast": 0.3,
        "previous": 0.2,
        "status": "upcoming",
        "merged_sources": ["forexfactory"],
    }
    result = db.upsert_calendar_events([event])
    assert result.inserted == ["abc123"]
    assert result.newly_released == []

    released = dict(event, actual=0.4, surprise=0.1, status="released")
    result = db.upsert_calendar_events([released])
    assert result.updated == ["abc123"]
    assert len(result.newly_released) == 1
    assert result.newly_released[0]["actual"] == pytest.approx(0.4)


def test_calendar_event_upsert_is_idempotent(db: Database):
    event = {
        "event_id": "abc123",
        "source": "forexfactory",
        "event_name": "CPI m/m",
        "currency": "USD",
        "impact": "High",
        "release_time_utc": "2026-12-10T13:30:00Z",
        "actual": None,
        "forecast": 0.3,
        "status": "upcoming",
    }
    db.upsert_calendar_events([event])
    db.upsert_calendar_events([event])
    rows = db.calendar_events()
    assert len(rows) == 1


def test_market_quotes_roundtrip(db: Database):
    db.upsert_market_quotes(
        [
            {
                "symbol": "DX-Y.NYB",
                "name": "US Dollar Index",
                "proxy_for": "DXY",
                "value": 106.248,
                "prev_close": 106.064,
                "change": 0.184,
                "change_pct": 0.173,
                "as_of": "2026-12-28T09:29:00Z",
                "source": "yahoo",
            }
        ]
    )
    quotes = db.market_quotes()
    assert len(quotes) == 1
    assert quotes[0]["proxy_for"] == "DXY"


def test_stats_and_run_bookkeeping(db: Database):
    run_id = db.start_sync_run("macro")
    db.finish_sync_run(run_id, "ok", {"new_observations": 3, "alerts_sent": 1})
    runs = db.recent_sync_runs()
    assert runs[0]["mode"] == "macro"
    assert runs[0]["status"] == "ok"
    assert db.stats()["last_sync"]["mode"] == "macro"
