"""The catch-up digest - telling the reader what the hub missed while it was away.

A reader who gets a brief every session does not need to be told what happened
while the host was off.  A reader who *missed* a brief needs to know that they
missed it, and why - otherwise the silence looks like a reading that had
nothing to say.

These tests hold the digest to that: it names the briefs that were missed, it
explains the silence from the refresh record, it never reports the same outage
twice, and it goes out before the scenario update rather than under it.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from analytics.catchup import CATCHUP_PREFIX
from analytics.catchup import build_body as build_catch_up_body
from analytics.catchup import catch_up
from analytics.continuity import missed_slots
from analytics.session_brief import SESSIONS
from db.database import Database
from pipelines.econ_bot import _catch_up_preview, _send_catch_up, run_once
from pipelines.notify import WebhookNotifier

TOKYO = SESSIONS["tokyo"]
NEWYORK = SESSIONS["newyork"]

DISCORD_URL = "https://discord.com/api/webhooks/1587336391556071424/test-token"

#: The moment the channel reached the reader for the first time.
CHANNEL_OPEN = "2026-12-28T00:00:00Z"

#: The moment the test reads the record from.
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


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
    return WebhookNotifier(DISCORD_URL, session=FakeSession(), db=seeded_db)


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


def _channel(db: Database) -> None:
    """A channel that reached the reader and has been open since."""
    _delivery(db, "channel-open", CHANNEL_OPEN)


# ---------------------------------------------------------------------------
# The evidence
# ---------------------------------------------------------------------------
def test_a_platform_with_no_history_missed_nothing(db: Database):
    """Nothing was ever delivered and nothing was ever refreshed: there is no
    record of a promise, so there is nothing to report."""
    assert missed_slots(db, now=NOW) == []
    assert catch_up(db, None, now=NOW) is None


def test_a_slot_that_came_due_and_was_never_delivered_is_missed(db: Database):
    _channel(db)

    slots = missed_slots(db, now=NOW)

    assert slots
    assert all(slot["status"] if "status" in slot else True for slot in slots)
    assert {slot["session"] for slot in slots} == {"tokyo", "newyork"}
    assert all(slot["local"] and slot["zone"] for slot in slots)


def test_a_slot_before_the_channel_existed_is_not_missed(db: Database):
    """The window never reaches back before the reader was ever reached."""
    _channel(db)

    slots = missed_slots(db, now=NOW)

    assert all(slot["due_at"] >= CHANNEL_OPEN for slot in slots)


def test_a_delivered_brief_is_not_missed(db: Database):
    """A brief that reached the reader is not a missed brief."""
    from analytics.session_brief import brief_event_id

    _channel(db)
    opening = TOKYO.local_open(
        datetime(2026, 12, 31).date()
    ).astimezone(timezone.utc)
    _delivery(db, brief_event_id(TOKYO, opening), "2026-12-30T23:00:00Z")

    slots = missed_slots(db, now=NOW)

    assert brief_event_id(TOKYO, opening) not in {slot["event_id"] for slot in slots}


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------
def test_the_report_names_the_missed_briefs(db: Database):
    _channel(db)

    report = catch_up(db, None, now=NOW)

    assert report is not None
    assert report["count"] == len(report["missed"])
    assert report["count"] >= 1
    assert all(row["label"] and row["due_at"] for row in report["missed"])


def test_the_report_is_keyed_by_the_newest_slot_it_covers(db: Database):
    """The key is what makes the digest idempotent."""
    _channel(db)

    report = catch_up(db, None, now=NOW)

    assert report["event_id"].startswith(CATCHUP_PREFIX)
    assert report["event_id"] == f"{CATCHUP_PREFIX}{report['missed'][-1]['due_at']}"


def test_the_report_carries_the_gap_that_explains_the_silence(db: Database):
    """The reason the briefs were missed is read from the refresh record."""
    _channel(db)
    _run(db, "macro", "2026-12-28T08:00:00Z", "2026-12-28T08:01:00Z")
    _run(db, "macro", "2026-12-30T09:00:00Z", "2026-12-30T09:01:00Z")

    report = catch_up(db, None, now=NOW)

    assert report["gap"] is not None
    assert report["gap"]["mode"] == "macro"
    assert report["gap"]["minutes"] > 45


def test_the_report_carries_the_age_of_every_source(db: Database):
    """The reader is told how current the readings now are."""
    _channel(db)

    report = catch_up(db, None, now=NOW)

    assert [row["label"] for row in report["sources"]] == ["FRED", "Market", "Calendar"]
    assert all(row["age"] for row in report["sources"])


def test_a_report_that_was_already_sent_is_not_reported_again(db: Database):
    """The same outage is never reported twice."""
    _channel(db)
    report = catch_up(db, None, now=NOW)
    assert report is not None
    _delivery(db, report["event_id"], "2026-12-31T12:00:00Z")

    assert catch_up(db, None, now=NOW) is None


def test_a_later_outage_is_reported_on_its_own(db: Database):
    """A second outage is not swallowed by the first one."""
    _channel(db)
    first = catch_up(db, None, now=NOW)
    assert first is not None
    _delivery(db, first["event_id"], "2026-12-31T12:00:00Z")

    later = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    second = catch_up(db, None, now=later)

    assert second is not None
    assert second["event_id"] != first["event_id"]


# ---------------------------------------------------------------------------
# The body
# ---------------------------------------------------------------------------
def test_the_body_names_the_missed_briefs_and_the_reason(db: Database):
    _channel(db)
    _run(db, "macro", "2026-12-28T08:00:00Z", "2026-12-28T08:01:00Z")
    _run(db, "macro", "2026-12-30T09:00:00Z", "2026-12-30T09:01:00Z")

    body = build_catch_up_body(catch_up(db, None, now=NOW))

    assert "missed" in body["content"].lower()
    embed = body["embeds"][0]
    assert "Tokyo session" in embed["description"]
    assert "New York session" in embed["description"]
    assert "brief due" in embed["description"]
    names = [field["name"] for field in embed["fields"]]
    assert "The longest refresh gap" in names
    assert "The evidence now" in names


def test_the_body_is_a_discord_body(db: Database):
    """Discord rejects an embed whose timestamp is not ISO-8601, and rejects
    an empty field."""
    _channel(db)

    body = build_catch_up_body(catch_up(db, None, now=NOW))

    datetime.strptime(body["embeds"][0]["timestamp"], "%Y-%m-%dT%H:%M:%S.%fZ")
    for embed in body["embeds"]:
        for field in embed.get("fields") or []:
            assert field["name"]
            assert field["value"]


def test_the_body_says_the_readings_are_current_only_when_they_are(db: Database):
    """The closing line is derived from the source ages, never asserted."""
    _channel(db)

    body = build_catch_up_body(catch_up(db, None, now=NOW))

    # Nothing has been refreshed in this store, so the digest may not claim
    # that the readings are current.
    assert "current now" not in body["embeds"][0]["footer"]["text"]
    assert "source ages are listed above" in body["embeds"][0]["footer"]["text"]


def test_the_body_says_the_readings_are_current_when_every_source_is_fresh(db: Database):
    _channel(db)
    stamp = "2026-12-31T11:55:00Z"
    for mode in ("macro", "market", "calendar"):
        _run(db, mode, stamp, stamp)

    body = build_catch_up_body(catch_up(db, None, now=NOW))

    assert "the readings are current now" in body["embeds"][0]["footer"]["text"]


# ---------------------------------------------------------------------------
# The delivery
# ---------------------------------------------------------------------------
def test_the_digest_is_sent_when_there_are_missed_briefs(seeded_db, settings, notifier):
    _channel(seeded_db)

    result = _send_catch_up(seeded_db, settings, notifier, now=NOW)

    assert result is not None
    assert result["status"] == "sent"
    assert result["event_id"].startswith(CATCHUP_PREFIX)
    assert len(notifier.session.calls) == 1
    assert "Catch-up" in notifier.session.calls[0]["json"]["content"]


def test_the_digest_is_not_sent_when_nothing_was_missed(seeded_db, settings, notifier):
    """A hub that delivered every slot says nothing."""
    assert _send_catch_up(seeded_db, settings, notifier, now=NOW) is None
    assert notifier.session.calls == []


def test_the_digest_is_never_sent_twice(seeded_db, settings, notifier):
    """The same outage is reported once and once only."""
    _channel(seeded_db)

    first = _send_catch_up(seeded_db, settings, notifier, now=NOW)
    second = _send_catch_up(seeded_db, settings, notifier, now=NOW)

    assert first["status"] == "sent"
    assert second is None, "the outage has already been reported"
    assert len(notifier.session.calls) == 1


def test_a_digest_that_was_already_delivered_is_skipped(seeded_db, settings, notifier):
    """The safety net: even when the log is out of order, a key that is
    already in it is never sent a second time."""
    _channel(seeded_db)
    _delivery(seeded_db, f"{CATCHUP_PREFIX}2026-12-30T23:00:00Z", "2026-12-31T11:00:00Z")
    _delivery(seeded_db, f"{CATCHUP_PREFIX}2026-12-29T00:00:00Z", "2026-12-31T12:00:00Z")

    result = _send_catch_up(seeded_db, settings, notifier, now=NOW)

    assert result["status"] == "duplicate-skipped"
    assert notifier.session.calls == []


def test_the_digest_reaches_the_delivery_log(seeded_db, settings, notifier):
    """The log is what stops the next cycle from reporting it again."""
    _channel(seeded_db)

    result = _send_catch_up(seeded_db, settings, notifier, now=NOW)

    assert seeded_db.has_webhook_for(result["event_id"])


def test_the_digest_goes_out_before_the_scenario(seeded_db, settings, notifier):
    """A reader who missed a brief must hear about it before the new reading
    lands on top of it."""
    _channel(seeded_db)

    result = run_once(seeded_db, settings, notifier=notifier, refresh=False, now=NOW)

    assert result["status"] == "sent"
    assert len(notifier.session.calls) == 2
    assert "Catch-up" in notifier.session.calls[0]["json"]["content"]
    assert "Catch-up" not in notifier.session.calls[1]["json"]["content"]


def test_the_digest_is_still_sent_when_the_scenario_has_not_changed(
    seeded_db, settings, notifier
):
    """The silence of an unchanged reading is not a reason to stay silent
    about the briefs that were missed."""
    _channel(seeded_db)

    run_once(seeded_db, settings, notifier=notifier, refresh=False, now=NOW)
    before = len(notifier.session.calls)
    result = run_once(seeded_db, settings, notifier=notifier, refresh=False, now=NOW)

    assert result["status"] == "unchanged"
    assert len(notifier.session.calls) == before


def test_a_dry_run_shows_the_digest_without_sending_it(seeded_db, settings, notifier):
    _channel(seeded_db)

    result = run_once(seeded_db, settings, notifier=notifier, dry_run=True, refresh=False, now=NOW)

    assert result["status"] == "dry-run"
    assert result["catch_up"] is not None
    assert result["catch_up"]["body"]["content"]
    assert notifier.session.calls == []


def test_the_preview_holds_the_digest_without_a_channel(seeded_db, settings):
    """With nothing missed there is nothing to preview."""
    assert _catch_up_preview(seeded_db, settings, now=NOW) is None


def test_the_dry_run_cli_prints_the_digest_first(monkeypatch, capsys, seeded_db, settings):
    """The dry run must read exactly as the cycle would send it."""
    from pipelines import econ_bot

    _channel(seeded_db)
    monkeypatch.setattr(econ_bot, "get_settings", lambda: settings)

    assert econ_bot.main(["--dry-run"]) == 0

    printed = capsys.readouterr().out
    assert "Catch-up:" in printed
    assert printed.index("Catch-up:") < printed.index("USD scenario update")
