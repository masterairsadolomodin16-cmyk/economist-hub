"""Tests for the session briefs - the USD condition note before a session.

The briefs are a model estimate over stored observations, sent an hour before
the Tokyo and the New York session opens.  These tests hold the three things
that matter: the times are right (and survive a daylight-saving change), the
body says what it is, and a brief is never sent twice.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from analytics.session_brief import (
    SESSIONS,
    brief_event_id,
    build_session_brief,
    next_open,
    next_slot,
    session_slots,
    slot_due,
)
from pipelines.notify import CHANNEL_DISCORD, WebhookNotifier
from pipelines.session_alerts import build_body, schedule, send_brief, send_due, watch

DISCORD_URL = "https://discord.com/api/webhooks/1587336391556071424/test-token"
TOKYO = SESSIONS["tokyo"]
NEWYORK = SESSIONS["newyork"]

#: A fixed moment: 07:00 in New York, an hour before the day's first release.
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)
#: Five minutes after the New York slot has opened.
DUE = datetime(2026, 12, 29, 13, 35, tzinfo=timezone.utc)


class FakeResponse:
    def __init__(self, status_code=204, text=""):
        self.status_code = status_code
        self.text = text


class FakeSession:
    def __init__(self, status_code=204, text=""):
        self.status_code = status_code
        self.text = text
        self.calls = []

    def post(self, url, json=None, data=None, timeout=None, headers=None):
        self.calls.append({"url": url, "json": json, "data": data})
        return FakeResponse(self.status_code, self.text)


@pytest.fixture()
def notifier(seeded_db):
    """A notifier that posts to a fake Discord webhook."""
    session = FakeSession()
    return WebhookNotifier(DISCORD_URL, session=session, db=seeded_db)


# ---------------------------------------------------------------------------
# The clock
# ---------------------------------------------------------------------------
def test_tokyo_opens_at_the_same_utc_hour_all_year():
    winter = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    assert next_open(TOKYO, winter).strftime("%H:%M") == "00:00"
    assert next_open(TOKYO, summer).strftime("%H:%M") == "00:00"


def test_new_york_opens_an_hour_earlier_in_summer():
    """The daylight-saving change must move the session, not the clock."""
    winter = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    assert next_open(NEWYORK, winter).strftime("%H:%M") == "14:30"
    assert next_open(NEWYORK, summer).strftime("%H:%M") == "13:30"


def test_the_brief_is_due_an_hour_before_the_session_opens():
    due, slot = slot_due(NEWYORK, NOW)
    assert due is False
    assert slot == datetime(2026, 12, 29, 13, 30, tzinfo=timezone.utc)
    assert slot + timedelta(hours=1) == next_open(NEWYORK, NOW)


def test_a_watcher_that_wakes_late_still_catches_the_brief():
    late = datetime(2026, 12, 29, 13, 40, tzinfo=timezone.utc)
    due, slot = slot_due(NEWYORK, late)
    assert due is True
    assert slot == datetime(2026, 12, 29, 13, 30, tzinfo=timezone.utc)


def test_a_stale_brief_is_not_sent():
    """An hour and a half late is too late - the reader gets the next one."""
    stale = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)
    due, slot = slot_due(NEWYORK, stale)
    assert due is False
    assert slot == datetime(2026, 12, 30, 13, 30, tzinfo=timezone.utc)


def test_the_two_slots_of_a_session_are_a_day_apart():
    slots = session_slots(TOKYO, NOW)
    assert len(slots) == 2
    assert slots[1] - slots[0] == timedelta(days=1)


def test_next_slot_picks_the_session_that_is_due_first():
    session, due = next_slot(DUE)
    assert session.key == "newyork"
    assert due == datetime(2026, 12, 29, 13, 30, tzinfo=timezone.utc)


def test_next_slot_skips_the_slots_already_handled():
    session, due = next_slot(DUE, after=datetime(2026, 12, 29, 13, 30, tzinfo=timezone.utc))
    assert session.key == "tokyo"
    assert due == datetime(2026, 12, 29, 23, 0, tzinfo=timezone.utc)


def test_the_delivery_key_is_the_local_date_of_the_session():
    opening = datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc)  # 09:00 in Tokyo
    assert brief_event_id(TOKYO, opening) == "session-tokyo-2026-12-30"
    # The same instant is still the 29th in New York.
    assert brief_event_id(NEWYORK, opening) == "session-newyork-2026-12-29"


def test_the_schedule_lists_both_sessions():
    rows = schedule(NOW)
    assert {row["session"] for row in rows} == {"tokyo", "newyork"}
    newyork = [row for row in rows if row["session"] == "newyork"][0]
    assert newyork["due_utc"] == "2026-12-29 13:30 UTC"
    assert newyork["opens_utc"].endswith("14:30 UTC")


# ---------------------------------------------------------------------------
# The brief
# ---------------------------------------------------------------------------
def test_the_brief_carries_the_condition_the_markets_and_the_watch(seeded_db, settings):
    brief = build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW)
    assert brief["session"] == "newyork"
    assert brief["label"] == "New York session"
    assert 0 <= brief["condition"]["health_score"] <= 100
    assert brief["condition"]["condition"]
    assert brief["condition"]["direction"]
    assert brief["usd"]["regime_label"]
    assert brief["scarcity"]["verdict"]
    assert brief["notes"], "the brief must disclose what it is"


def test_the_brief_says_it_is_a_model_estimate(seeded_db, settings):
    brief = build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW)
    notes = " ".join(brief["notes"]).lower()
    assert "model estimate" in notes
    assert "reaction function" in notes
    assert "not official statistics" in notes


def test_the_body_is_a_discord_body(seeded_db, settings):
    body = build_body(build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW))
    assert body["content"]
    assert body["embeds"]
    condition = body["embeds"][0]
    assert condition["title"]
    assert len(condition["fields"]) == 8
    names = [field["name"] for field in condition["fields"]]
    assert "Health" in names
    assert "USD regime" in names
    assert "USD scarcity" in names


def test_the_embed_timestamp_is_iso_8601(seeded_db, settings):
    """Discord rejects an embed whose timestamp is not ISO-8601."""
    body = build_body(build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW))
    stamp = body["embeds"][0]["timestamp"]
    assert datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ")


def test_every_embed_field_is_inline_and_filled(seeded_db, settings):
    """Discord rejects an embed that mixes inline fields, or leaves one empty."""
    body = build_body(build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW))
    for embed in body["embeds"]:
        for field in embed.get("fields") or []:
            assert field["inline"] is True
            assert field["name"]
            assert field["value"]


def test_the_market_line_quotes_the_stored_proxies(seeded_db, settings):
    seeded_db.upsert_market_quotes(
        [
            {
                "symbol": "DX-Y.NYB",
                "name": "Dollar Index",
                "proxy_for": "DXY",
                "value": 106.28,
                "prev_close": 106.16,
                "change": 0.12,
                "change_pct": 0.11,
                "as_of": "2026-12-29T00:00:00Z",
                "source": "test",
            },
            {
                "symbol": "EURUSD",
                "name": "EUR/USD",
                "proxy_for": "EURUSD",
                "value": 1.0691,
                "prev_close": 1.0707,
                "change": -0.0016,
                "change_pct": -0.15,
                "as_of": "2026-12-29T00:00:00Z",
                "source": "test",
            },
            {
                "symbol": "US10Y",
                "name": "10-year yield",
                "proxy_for": "UST10Y",
                "value": 5.028,
                "prev_close": 4.979,
                "change": 0.049,
                "change_pct": 0.98,
                "as_of": "2026-12-29T00:00:00Z",
                "source": "test",
            },
        ]
    )
    body = build_body(build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW))
    description = body["embeds"][0]["description"]
    assert "Dollar index 106.28" in description
    assert "EUR/USD 1.0691" in description
    assert "10-year yield 5.028" in description
    assert "▲ +0.11%" in description
    assert "▼ -0.15%" in description


def test_a_release_carries_its_reaction_function_not_a_price_forecast(seeded_db, settings):
    seeded_db.upsert_calendar_events(
        [
            {
                "event_id": "test-cpi-upcoming",
                "source": "forexfactory",
                "event_name": "Core CPI m/m",
                "currency": "USD",
                "release_time_utc": "2026-12-29T18:00:00Z",
                "impact": "High",
                "forecast": 0.3,
                "previous": 0.2,
                "unit": "%",
                "status": "upcoming",
            }
        ]
    )
    body = build_body(build_session_brief(seeded_db, settings, session=NEWYORK, now=NOW))
    watch_embeds = [embed for embed in body["embeds"] if embed["title"] == "What to watch"]
    assert watch_embeds, "the watch list must be an embed of its own"
    text = watch_embeds[0]["description"]
    assert "Core CPI m/m" in text
    assert "USD-positive" in text
    assert "not a forecast of price" in watch_embeds[0]["footer"]["text"]


# ---------------------------------------------------------------------------
# The delivery
# ---------------------------------------------------------------------------
def test_the_brief_is_sent_to_discord(seeded_db, settings, notifier):
    result = send_brief(seeded_db, settings, session=NEWYORK, now=DUE, notifier=notifier)
    assert result["status"] == "sent"
    assert result["http_code"] == 204
    assert result["channel"] == CHANNEL_DISCORD
    assert len(notifier.session.calls) == 1
    body = notifier.session.calls[0]["json"]
    assert body["embeds"]
    assert body["content"]


def test_a_brief_is_never_sent_twice(seeded_db, settings, notifier):
    first = send_brief(seeded_db, settings, session=NEWYORK, now=DUE, notifier=notifier)
    assert first["status"] == "sent"
    second = send_brief(seeded_db, settings, session=NEWYORK, now=DUE, notifier=notifier)
    assert second["status"] == "duplicate-skipped"
    assert len(notifier.session.calls) == 1


def test_the_delivery_is_written_to_the_webhook_log(seeded_db, settings, notifier):
    result = send_brief(seeded_db, settings, session=NEWYORK, now=DUE, notifier=notifier)
    assert seeded_db.has_webhook_for(result["event_id"])


def test_a_brief_that_is_not_due_is_not_sent(seeded_db, settings, notifier):
    result = send_brief(seeded_db, settings, session=NEWYORK, now=NOW, notifier=notifier)
    assert result["status"] == "not-due"
    assert result["next_due"] == "2026-12-29T13:30:00Z"
    assert notifier.session.calls == []


def test_a_brief_can_be_forced_out_of_its_slot(seeded_db, settings, notifier):
    result = send_brief(
        seeded_db, settings, session=NEWYORK, now=NOW, notifier=notifier, force=True
    )
    assert result["status"] == "sent"
    assert len(notifier.session.calls) == 1


def test_send_due_waits_for_the_next_slot(seeded_db, settings):
    result = send_due(seeded_db, settings, now=NOW)
    assert result["status"] == "not-due"
    assert result["next_due"] == "2026-12-29T13:30:00Z"


def test_the_watcher_sends_one_brief_and_stops(monkeypatch, settings):
    calls = []

    def fake_send_brief(db, settings, *, session, now=None, notifier=None, dry_run=False):
        calls.append(session.key)
        return {"status": "sent", "summary": ""}

    monkeypatch.setattr("pipelines.session_alerts.send_brief", fake_send_brief)
    monkeypatch.setattr(
        "pipelines.session_alerts.next_slot", lambda now, **kwargs: (NEWYORK, now)
    )
    assert watch(settings, iterations=1, poll_seconds=0) == 1
    assert calls == ["newyork"]
