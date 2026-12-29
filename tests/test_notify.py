"""Tests for the webhook notifier."""

from __future__ import annotations

import json

import pytest

from pipelines.notify import (
    CHANNEL_DISCORD,
    CHANNEL_GENERIC,
    CHANNEL_PUSHOVER,
    CHANNEL_TELEGRAM,
    DISCORD_COLOR_NEUTRAL,
    DISCORD_COLOR_USD_DOWN,
    DISCORD_COLOR_USD_UP,
    WebhookNotifier,
    build_discord_payload,
    build_payload,
    detect_channel,
    format_title,
)


class FakeResponse:
    status_code = 200
    text = "ok"

    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text


class FakeSession:
    def __init__(self, status_code=200, text="ok"):
        self.status_code = status_code
        self.text = text
        self.calls = []

    def post(self, url, json=None, data=None, timeout=None, headers=None):
        self.calls.append({"url": url, "json": json, "data": data})
        return FakeResponse(self.status_code, self.text)


EVENT = {
    "event_id": "abc",
    "event_name": "Core CPI m/m",
    "currency": "USD",
    "impact": "High",
    "release_time_utc": "2026-12-10T13:30:00Z",
    "actual": 0.4,
    "forecast": 0.3,
    "previous": 0.2,
    "surprise": 0.1,
    "surprise_pct": 33.3,
    "polarity_signal": "bullish_usd",
    "source": "forexfactory",
}


def test_detect_channel():
    assert detect_channel("https://api.telegram.org/bot123/sendMessage") == CHANNEL_TELEGRAM
    assert detect_channel("https://api.pushover.net/1/messages.json") == CHANNEL_PUSHOVER
    assert detect_channel("https://n8n.example.com/webhook/economist") == CHANNEL_GENERIC


def test_payload_contains_every_required_field():
    payload = build_payload(EVENT)
    for key in (
        "event",
        "actual",
        "forecast",
        "previous",
        "surprise",
        "bias",
        "release_time_utc",
        "timestamp",
    ):
        assert key in payload
    assert payload["event"] == "Core CPI m/m"
    assert payload["bias"] == "bullish_usd"
    assert "Core CPI m/m" in payload["title"]


def test_title_contains_the_numbers():
    title = format_title(EVENT)
    assert "0.40" in title and "0.30" in title and "bullish_usd" in title


def test_generic_delivery():
    session = FakeSession()
    notifier = WebhookNotifier(
        "https://n8n.example.com/webhook/economist", session=session
    )
    result = notifier.send(EVENT)

    assert result.ok
    assert result.channel == CHANNEL_GENERIC
    assert result.http_code == 200
    assert session.calls[0]["json"]["event"] == "Core CPI m/m"


def test_failed_delivery_is_reported():
    session = FakeSession(status_code=500)
    notifier = WebhookNotifier(
        "https://n8n.example.com/webhook/economist", session=session
    )
    result = notifier.send(EVENT)

    assert not result.ok
    assert result.status == "failed"
    assert result.http_code == 500


def test_disabled_notifier_does_nothing(monkeypatch):
    # the local .env configures a real webhook - the notifier must not pick
    # it up from the environment when it is meant to stay disabled.
    monkeypatch.delenv("WEBHOOK_URL", raising=False)
    notifier = WebhookNotifier(None, session=FakeSession())
    result = notifier.send(EVENT)
    assert not result.ok
    assert result.status == "disabled"


def test_telegram_requires_chat_id(monkeypatch):
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    session = FakeSession()
    notifier = WebhookNotifier("https://api.telegram.org/bot123/sendMessage", session=session)
    result = notifier.send(EVENT)
    assert not result.ok
    assert "TELEGRAM_CHAT_ID" in (result.error or "")


def test_telegram_sends_text(monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100123")
    session = FakeSession()
    notifier = WebhookNotifier("https://api.telegram.org/bot123/sendMessage", session=session)
    result = notifier.send(EVENT)
    assert result.ok
    assert session.calls[0]["json"]["chat_id"] == "-100123"
    assert "Core CPI m/m" in session.calls[0]["json"]["text"]


# ---------------------------------------------------------------------------
# Discord
# ---------------------------------------------------------------------------
DISCORD_URL = "https://discord.com/api/webhooks/1587336391556071424/test-token"

DISCORD_EVENT = {
    "event_id": "discord-test-1",
    "event_name": "Core CPI m/m",
    "currency": "USD",
    "impact": "High",
    "release_time_utc": "2026-12-10T13:30:00Z",
    "actual": 0.4,
    "forecast": 0.3,
    "previous": 0.2,
    "surprise": 0.1,
    "surprise_pct": 33.3,
    "polarity_signal": "bullish_usd",
    "status": "released",
    "source": "forexfactory",
}


def test_discord_url_is_detected():
    assert detect_channel(DISCORD_URL) == CHANNEL_DISCORD
    # the legacy host is still a Discord webhook
    assert detect_channel("https://discordapp.com/api/webhooks/1/tok") == CHANNEL_DISCORD


def test_discord_url_is_not_any_other_channel():
    assert detect_channel(DISCORD_URL) not in {
        CHANNEL_GENERIC,
        CHANNEL_TELEGRAM,
        CHANNEL_PUSHOVER,
    }
    # ... and a generic receiver that merely mentions Discord stays generic
    assert detect_channel("https://n8n.example.com/webhook?target=discord.com") == CHANNEL_GENERIC


def test_discord_payload_has_content_and_one_embed():
    body = build_discord_payload(DISCORD_EVENT)

    assert body["content"]
    assert "Core CPI m/m" in body["content"]
    assert "bullish" in body["content"]
    assert len(body["content"]) < 2000

    assert len(body["embeds"]) == 1
    embed = body["embeds"][0]
    assert embed["title"] == "Core CPI m/m"
    assert embed["description"] == format_title(DISCORD_EVENT)
    assert embed["color"] == DISCORD_COLOR_USD_UP
    assert embed["timestamp"].endswith("Z")
    assert embed["footer"]["text"] == "Source: forexfactory"


def test_discord_embed_carries_every_field():
    embed = build_discord_payload(DISCORD_EVENT)["embeds"][0]
    fields = {field["name"]: field["value"] for field in embed["fields"]}

    assert list(fields) == [
        "Currency",
        "Impact",
        "Actual",
        "Forecast",
        "Previous",
        "Surprise",
        "Surprise %",
        "Event ID",
    ]
    assert fields["Currency"] == "USD"
    assert fields["Impact"] == "High"
    assert fields["Actual"] == "+0.40"
    assert fields["Forecast"] == "+0.30"
    assert fields["Previous"] == "+0.20"
    assert fields["Surprise"] == "+0.10"
    assert fields["Surprise %"] == "+33.30%"
    assert fields["Event ID"] == "discord-test-1"


def test_discord_missing_numbers_render_as_na():
    event = dict(DISCORD_EVENT, actual=None, forecast=None, previous=None, surprise=None, surprise_pct=None)
    body = build_discord_payload(event)
    fields = {field["name"]: field["value"] for field in body["embeds"][0]["fields"]}

    assert fields["Actual"] == "n/a"
    assert fields["Forecast"] == "n/a"
    assert fields["Previous"] == "n/a"
    assert fields["Surprise"] == "n/a"
    assert fields["Surprise %"] == "n/a"
    assert "None" not in json.dumps(body)
    # every field value stays a non-empty string
    for field in body["embeds"][0]["fields"]:
        assert isinstance(field["value"], str)
        assert field["value"].strip()


def test_discord_colour_follows_the_usd_bias():
    bullish = build_discord_payload(dict(DISCORD_EVENT, polarity_signal="bullish_usd"))
    bearish = build_discord_payload(dict(DISCORD_EVENT, polarity_signal="bearish_usd"))
    flat = build_discord_payload(dict(DISCORD_EVENT, polarity_signal="inline", surprise=0.0))

    assert bullish["embeds"][0]["color"] == DISCORD_COLOR_USD_UP
    assert bearish["embeds"][0]["color"] == DISCORD_COLOR_USD_DOWN
    assert flat["embeds"][0]["color"] == DISCORD_COLOR_NEUTRAL


def test_discord_colour_uses_the_polarity_code_without_a_direction():
    hawkish = build_discord_payload(dict(DISCORD_EVENT, polarity_signal="higher_hawkish"))
    dovish = build_discord_payload(dict(DISCORD_EVENT, polarity_signal="higher_dovish"))

    assert hawkish["embeds"][0]["color"] == DISCORD_COLOR_USD_UP
    assert dovish["embeds"][0]["color"] == DISCORD_COLOR_USD_DOWN


def test_discord_delivery_posts_the_discord_body():
    session = FakeSession(status_code=204)
    notifier = WebhookNotifier(DISCORD_URL, session=session)
    result = notifier.send(DISCORD_EVENT)

    assert result.ok
    assert result.channel == CHANNEL_DISCORD
    assert result.status == "sent"
    assert result.http_code == 204

    body = session.calls[0]["json"]
    assert body["content"]
    assert len(body["embeds"]) == 1
    assert body["embeds"][0]["title"] == "Core CPI m/m"


def test_discord_failed_delivery_is_reported():
    session = FakeSession(status_code=429, text="rate limited")
    notifier = WebhookNotifier(DISCORD_URL, session=session)
    result = notifier.send(DISCORD_EVENT)

    assert not result.ok
    assert result.channel == CHANNEL_DISCORD
    assert result.status == "failed"
    assert result.http_code == 429
    assert "rate limited" in (result.error or "")


def test_discord_transport_error_never_escapes_the_notifier():
    class BoomSession:
        def post(self, url, json=None, data=None, timeout=None, headers=None):
            raise RuntimeError("network down")

    notifier = WebhookNotifier(DISCORD_URL, session=BoomSession())
    result = notifier.send(DISCORD_EVENT)

    assert not result.ok
    assert result.channel == CHANNEL_DISCORD
    assert result.status == "error"
    assert "network down" in (result.error or "")
