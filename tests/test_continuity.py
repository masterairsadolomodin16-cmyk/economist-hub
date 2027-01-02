"""The continuity record - what the hub delivered, and what it could not.

A hub that only knows what it knows because it was awake to learn it has to
say so.  These tests cover the record itself: a slot is delivered when the
delivery log holds it, missed when the log does not and the window has
closed, and the gaps are the periods between two finished refreshes.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from analytics.continuity import (
    VERDICT_CONTINUOUS,
    VERDICT_INTERRUPTED,
    continuity,
    refresh_gaps,
    session_coverage,
)
from analytics.session_brief import SESSIONS, brief_event_id
from db.database import Database

TOKYO = SESSIONS["tokyo"]
NEWYORK = SESSIONS["newyork"]


def _delivery(db: Database, event_id: str, created_at: str) -> None:
    """A delivery that went out, written with the moment it went out."""
    db.conn.execute(
        "INSERT INTO webhook_log (event_id, event_name, channel, payload, status, created_at) "
        "VALUES (?, ?, 'discord', '{}', 'sent', ?)",
        (event_id, event_id, created_at),
    )
    db.conn.commit()


def _run(
    db: Database,
    mode: str,
    started_at: str,
    finished_at: str | None = None,
    status: str = "ok",
) -> None:
    """A refresh run, written with the moments it started and finished."""
    db.conn.execute(
        "INSERT INTO sync_runs (mode, started_at, finished_at, status) VALUES (?, ?, ?, ?)",
        (mode, started_at, finished_at, status),
    )
    db.conn.commit()


def test_a_slot_the_log_holds_is_delivered(db: Database):
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    day = datetime(2026, 12, 30).date()
    opening = TOKYO.local_open(day).astimezone(timezone.utc)
    _delivery(db, brief_event_id(TOKYO, opening), "2026-12-29T23:00:00Z")

    coverage = session_coverage(
        TOKYO, db.delivered_event_ids(), days=14, now=now, service_start=None
    )

    statuses = {slot["event_id"]: slot["status"] for slot in coverage["slots"]}
    assert statuses[brief_event_id(TOKYO, opening)] == "delivered"
    assert coverage["delivered"] == 1


def test_a_closed_slot_without_a_delivery_is_missed(db: Database):
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)

    coverage = session_coverage(TOKYO, set(), days=14, now=now, service_start=None)

    assert coverage["missed"] >= 1
    assert coverage["delivered"] == 0
    assert coverage["coverage"] == 0.0


def test_a_slot_that_has_not_closed_is_pending(db: Database):
    """A slot that is still inside its window is neither delivered nor missed."""
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)

    coverage = session_coverage(NEWYORK, set(), days=14, now=now, service_start=None)

    assert coverage["pending"] >= 1


def test_the_window_never_reaches_back_before_the_channel_started(db: Database):
    """A slot that came due before the channel existed was not missed."""
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    started = datetime(2026, 12, 29, 8, 0, tzinfo=timezone.utc)

    coverage = session_coverage(
        TOKYO, set(), days=14, now=now, service_start=started
    )

    dues = [
        datetime.fromisoformat(slot["due_at"].replace("Z", "+00:00"))
        for slot in coverage["slots"]
    ]
    assert dues, "the window still holds the slots that came due after the start"
    assert min(dues) >= started
    # The window reaches back to the channel, not to the fourteen days before it.
    assert min(dues) < started + timedelta(days=2)


def test_the_record_counts_the_delivered_and_the_missed(db: Database):
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    opening = NEWYORK.local_open(datetime(2026, 12, 30).date()).astimezone(timezone.utc)
    _delivery(db, brief_event_id(NEWYORK, opening), "2026-12-30T13:30:00Z")

    record = continuity(db, None, now=now)

    assert record["verdict"] == VERDICT_INTERRUPTED
    assert record["delivered"] >= 1
    assert record["missed"] >= 1
    assert record["notes"]


def test_a_clean_record_is_continuous(db: Database):
    """Every slot covered and no gap opened: the record says so plainly."""
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    for session in SESSIONS.values():
        for offset in range(0, 15):
            day = datetime(2026, 12, 31).date() - timedelta(days=offset)
            opening = session.local_open(day).astimezone(timezone.utc)
            _delivery(
                db,
                brief_event_id(session, opening),
                (opening - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )

    record = continuity(db, None, now=now)

    assert record["missed"] == 0
    assert record["verdict"] == VERDICT_CONTINUOUS
    assert record["coverage"] == 1.0


def test_a_gap_between_two_finished_refreshes_is_found(db: Database):
    """The host was off: the record names the period it was off for."""
    _run(db, "macro", "2026-12-30T08:00:00Z", "2026-12-30T08:01:00Z")
    _run(db, "macro", "2026-12-31T09:00:00Z", "2026-12-31T09:01:00Z")

    gaps = refresh_gaps(db, threshold_minutes=45)

    assert gaps
    assert gaps[0]["mode"] == "macro"
    assert gaps[0]["minutes"] == pytest.approx(1500.0, rel=0.01)


def test_a_run_that_never_finished_is_not_a_gap(db: Database):
    """A run without a finish is a dead host, not a finished refresh."""
    _run(db, "macro", "2026-12-30T08:00:00Z", "2026-12-30T08:01:00Z")
    _run(db, "macro", "2026-12-30T09:00:00Z", None, status="running")

    gaps = refresh_gaps(db, threshold_minutes=45)

    assert gaps == []


def test_the_record_names_the_unfinished_runs(db: Database):
    now = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    _run(db, "macro", "2026-12-30T09:00:00Z", None, status="running")

    record = continuity(db, None, now=now)

    assert record["unfinished_runs"] == 1
    assert any("never finished" in note for note in record["notes"])


def test_the_api_serves_the_record(db: Database, settings):
    from server import api

    payload = api.continuity(db, settings)

    assert payload["verdict"] in (VERDICT_CONTINUOUS, VERDICT_INTERRUPTED)
    assert payload["sessions"]
    assert "coverage" in payload


def test_the_data_health_payload_carries_the_record(db: Database, settings):
    from server import api

    payload = api.data_health(db, settings)

    assert payload["continuity"]["verdict"]
    assert payload["continuity"]["sessions"]
