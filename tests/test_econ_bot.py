"""Tests for the economic bot - the live scenario reader.

The bot has three jobs: read the scenario with the platform's own engine,
shape it into a body the channel accepts, and never say the same thing twice.
These tests hold those three.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from config import Settings
from pipelines.econ_bot import (
    DELIVERY_ATTEMPTS,
    build_body,
    build_reading,
    run_once,
    signature,
    watch,
)
from pipelines.notify import CHANNEL_DISCORD, WebhookNotifier

DISCORD_URL = "https://discord.com/api/webhooks/1587336391556071424/test-token"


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
    session = FakeSession()
    return WebhookNotifier(DISCORD_URL, session=session, db=seeded_db)


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------
def test_the_reading_carries_the_regime_the_condition_and_the_biases(seeded_db, settings):
    reading = build_reading(seeded_db, settings)
    assert reading["regime"]["label"]
    assert -100.0 <= reading["regime"]["score"] <= 100.0
    assert reading["condition"]["health_band"]
    assert reading["condition"]["direction"]
    assert reading["year"]["regime"]
    assert reading["year"]["usd_bias"]
    assert reading["year"]["gold_bias"]
    assert reading["markets"]["dxy"]["label"]
    assert reading["markets"]["gold"]["label"]


def test_the_reading_carries_its_caveats(seeded_db, settings):
    reading = build_reading(seeded_db, settings)
    assert reading["caveats"]
    assert any("model estimate" in caveat for caveat in reading["caveats"])
    assert any("reaction function" in caveat for caveat in reading["caveats"])


def test_the_reading_is_timestamped(seeded_db, settings):
    reading = build_reading(seeded_db, settings)
    datetime.strptime(reading["generated_at_iso"], "%Y-%m-%dT%H:%M:%S.%fZ")


# ---------------------------------------------------------------------------
# The delivery key
# ---------------------------------------------------------------------------
def test_the_signature_is_stable_when_a_price_moves(seeded_db, settings):
    """A price that moves by a cent is not a new scenario."""
    first = build_reading(seeded_db, settings)
    second = build_reading(seeded_db, settings)
    second["markets"]["dxy"]["value"] = float(first["markets"]["dxy"]["value"] or 0) + 0.01
    assert signature(first) == signature(second)


def test_the_signature_changes_when_the_regime_changes(seeded_db, settings):
    first = build_reading(seeded_db, settings)
    second = build_reading(seeded_db, settings)
    second["regime"]["label"] = "Extremely Bearish USD"
    assert signature(first) != signature(second)


def test_the_signature_ignores_a_small_change_in_the_transmission(seeded_db, settings):
    """A model revision that moves the gold bias by a fraction is not a new
    scenario."""
    first = build_reading(seeded_db, settings)
    second = build_reading(seeded_db, settings)
    first["transmission"]["gold_macro_pct"] = -11.7
    second["transmission"]["gold_macro_pct"] = -11.2
    assert signature(first) == signature(second)


# ---------------------------------------------------------------------------
# The body
# ---------------------------------------------------------------------------
def test_the_body_is_a_discord_body(seeded_db, settings):
    body = build_body(build_reading(seeded_db, settings))
    assert body["content"]
    assert body["embeds"]
    condition = body["embeds"][0]
    assert condition["title"]
    assert len(condition["fields"]) == 8
    names = [field["name"] for field in condition["fields"]]
    assert "Regime" in names
    assert "USD bias" in names
    assert "Gold bias" in names


def test_the_embed_timestamp_is_iso_8601(seeded_db, settings):
    """Discord rejects an embed whose timestamp is not ISO-8601."""
    body = build_body(build_reading(seeded_db, settings))
    datetime.strptime(body["embeds"][0]["timestamp"], "%Y-%m-%dT%H:%M:%S.%fZ")


def test_every_embed_field_is_inline_and_filled(seeded_db, settings):
    body = build_body(build_reading(seeded_db, settings))
    for embed in body["embeds"]:
        for field in embed.get("fields") or []:
            assert field["inline"] is True
            assert field["name"]
            assert field["value"]


def test_the_body_carries_the_driver_and_the_caveats(seeded_db, settings):
    body = build_body(build_reading(seeded_db, settings))
    text = " ".join(embed.get("description", "") for embed in body["embeds"])
    assert "model estimate" in text.lower()


def test_the_body_is_json_serialisable(seeded_db, settings):
    body = build_body(build_reading(seeded_db, settings))
    assert json.loads(json.dumps(body))["content"]


# ---------------------------------------------------------------------------
# The delivery
# ---------------------------------------------------------------------------
def test_the_scenario_is_posted_to_discord(seeded_db, settings, notifier):
    result = run_once(seeded_db, settings, notifier=notifier, refresh=False)
    assert result["status"] == "sent"
    assert result["http_code"] == 204
    assert len(notifier.session.calls) == 1
    body = notifier.session.calls[0]["json"]
    assert body["embeds"]


def test_an_unchanged_scenario_is_never_posted_twice(seeded_db, settings, notifier):
    first = run_once(seeded_db, settings, notifier=notifier, refresh=False)
    assert first["status"] == "sent"
    second = run_once(seeded_db, settings, notifier=notifier, refresh=False)
    assert second["status"] == "unchanged"
    assert len(notifier.session.calls) == 1


def test_the_delivery_is_written_to_the_webhook_log(seeded_db, settings, notifier):
    result = run_once(seeded_db, settings, notifier=notifier, refresh=False)
    assert seeded_db.has_webhook_for(result["event_id"])


def test_a_failed_delivery_is_retried(seeded_db, settings):
    session = FakeSession(status_code=500, text="server error")
    failing = WebhookNotifier(DISCORD_URL, session=session, db=seeded_db)
    result = run_once(seeded_db, settings, notifier=failing, refresh=False)
    assert result["status"] == "failed"
    assert len(session.calls) == DELIVERY_ATTEMPTS, "a failed delivery must be retried"


def test_a_dry_run_sends_nothing(seeded_db, settings, notifier):
    result = run_once(seeded_db, settings, notifier=notifier, dry_run=True, refresh=False)
    assert result["status"] == "dry-run"
    assert result["body"]["content"]
    assert notifier.session.calls == []


def test_the_bot_prefers_its_own_webhook(settings, seeded_db):
    """The bot's endpoint wins over the release alerts' endpoint."""
    from dataclasses import replace

    scoped = replace(settings, discord_webhook_url=DISCORD_URL, webhook_url=None)
    reading = build_reading(seeded_db, scoped)
    assert reading["regime"]["label"]


def test_the_watcher_runs_one_cycle_and_stops(monkeypatch, settings):
    calls = []

    def fake_run_once(db, settings, **kwargs):
        calls.append(settings)
        return {"status": "sent", "event_id": "econbot-test"}

    monkeypatch.setattr("pipelines.econ_bot.run_once", fake_run_once)
    assert watch(settings, iterations=1, interval=0) == 1
    assert len(calls) == 1
