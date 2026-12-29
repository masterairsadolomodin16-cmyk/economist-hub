"""Outbound webhook alerts.

The payload is a plain JSON document so it drops straight into n8n, and the
dispatcher also understands the Telegram, Pushover and Discord APIs natively.
Discord gets its own body shape (``content`` + ``embeds``) because its
webhook API rejects the flat payload the other channels expect.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from connectors.calendar.surprise import (
    DIRECTION_BEARISH,
    DIRECTION_BULLISH,
    POLARITY_HIGHER_DOVISH,
    POLARITY_HIGHER_HAWKISH,
)

LOGGER = logging.getLogger(__name__)

CHANNEL_GENERIC = "generic"
CHANNEL_TELEGRAM = "telegram"
CHANNEL_PUSHOVER = "pushover"
CHANNEL_DISCORD = "discord"

#: Discord embed colours - decimal integers, the form the API expects.
DISCORD_COLOR_USD_UP = 3066993  # green  - USD positive surprise
DISCORD_COLOR_USD_DOWN = 15158332  # red    - USD negative surprise
DISCORD_COLOR_NEUTRAL = 15844367  # amber  - no directional surprise

#: Discord API limits - anything longer is rejected.
DISCORD_CONTENT_MAX = 2000
DISCORD_TITLE_MAX = 256
DISCORD_DESCRIPTION_MAX = 4096

#: Outcome of :func:`_usd_direction`.
DIRECTION_UP = "up"
DIRECTION_DOWN = "down"
DIRECTION_NONE = "none"


@dataclass
class WebhookResult:
    """Outcome of a single webhook delivery attempt."""

    ok: bool
    channel: str
    status: str = "sent"
    http_code: int | None = None
    error: str | None = None


def _is_discord_webhook(url: str) -> bool:
    """``True`` when the URL points at the Discord webhook API.

    Discord serves webhooks from ``discord.com`` (and the legacy
    ``discordapp.com``) under ``/api/webhooks/<id>/<token>``.  Host *and*
    path have to match so a generic receiver that merely mentions Discord in
    its query string is not mis-detected.
    """
    try:
        parts = urlsplit((url or "").strip())
        host = (parts.hostname or "").lower()
        path = (parts.path or "").lower()
    except ValueError:
        return False
    return host in {"discord.com", "discordapp.com"} and "/api/webhooks/" in path


def detect_channel(url: str) -> str:
    """Identify the target service from the webhook URL."""
    lowered = (url or "").lower()
    if "api.telegram.org" in lowered:
        return CHANNEL_TELEGRAM
    if "api.pushover.net" in lowered:
        return CHANNEL_PUSHOVER
    if _is_discord_webhook(url):
        return CHANNEL_DISCORD
    return CHANNEL_GENERIC


def format_title(event: dict[str, Any]) -> str:
    """One-line human readable summary of a release."""
    actual = event.get("actual")
    forecast = event.get("forecast")
    previous = event.get("previous")
    surprise = event.get("surprise")
    bias = event.get("polarity_signal") or "inline"

    def _fmt(value: Any) -> str:
        if value is None:
            return "n/a"
        try:
            return f"{float(value):+.2f}"
        except (TypeError, ValueError):
            return str(value)

    parts = [
        str(event.get("event_name") or "event"),
        f"Actual {_fmt(actual)}",
        f"Forecast {_fmt(forecast)}",
        f"Previous {_fmt(previous)}",
    ]
    if surprise is not None:
        parts.append(f"Surprise {_fmt(surprise)}")
    parts.append(f"USD bias: {bias}")
    return " | ".join(parts)


def build_payload(event: dict[str, Any]) -> dict[str, Any]:
    """n8n friendly JSON payload for a released event."""
    return {
        "event": event.get("event_name"),
        "currency": event.get("currency"),
        "impact": event.get("impact"),
        "release_time_utc": event.get("release_time_utc"),
        "actual": event.get("actual"),
        "forecast": event.get("forecast"),
        "previous": event.get("previous"),
        "surprise": event.get("surprise"),
        "surprise_pct": event.get("surprise_pct"),
        "bias": event.get("polarity_signal"),
        "status": event.get("status"),
        "source": event.get("source"),
        "event_id": event.get("event_id"),
        "title": format_title(event),
        "timestamp": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
    }


def _as_float(value: Any) -> float | None:
    """Best effort float conversion - ``None`` when the value is not numeric."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _usd_direction(event: dict[str, Any]) -> str:
    """Directional USD read of a release - ``up``, ``down`` or ``none``.

    The rule mirrors ``connectors.calendar.surprise``:

    * ``polarity_signal`` carries the USD *direction* the surprise engine
      computed - ``bullish_usd`` (USD positive) or ``bearish_usd`` (USD
      negative).  Those are taken as they are.
    * A *polarity* code (``higher_hawkish`` / ``higher_dovish``) is combined
      with the sign of the surprise: a higher-than-expected print is bullish
      for the USD under ``higher_hawkish`` and bearish under
      ``higher_dovish`` - the same inversion the surprise engine applies.
    * Everything else - no signal at all, an ``inline`` print, a neutral
      indicator or a missing surprise - is reported as ``none`` and rendered
      in amber.
    """
    signal = str(event.get("polarity_signal") or event.get("bias") or "").strip().lower()
    if signal == DIRECTION_BULLISH:
        return DIRECTION_UP
    if signal == DIRECTION_BEARISH:
        return DIRECTION_DOWN
    if signal in {POLARITY_HIGHER_HAWKISH, POLARITY_HIGHER_DOVISH}:
        value = _as_float(event.get("surprise"))
        if value is None or value == 0.0:
            return DIRECTION_NONE
        hawkish = signal == POLARITY_HIGHER_HAWKISH
        upside = value > 0.0 if hawkish else value < 0.0
        return DIRECTION_UP if upside else DIRECTION_DOWN
    return DIRECTION_NONE


def _discord_color(direction: str) -> int:
    """Embed colour for a USD direction - green up, red down, amber flat."""
    if direction == DIRECTION_UP:
        return DISCORD_COLOR_USD_UP
    if direction == DIRECTION_DOWN:
        return DISCORD_COLOR_USD_DOWN
    return DISCORD_COLOR_NEUTRAL


def _discord_field_value(value: Any, suffix: str = "") -> str:
    """Render one Discord field value.

    Discord rejects empty field values, so a missing number becomes ``n/a``
    instead of ``None`` and every value comes out as a non-empty string.
    """
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return str(value)
    number = _as_float(value)
    if number is not None:
        return f"{number:+.2f}{suffix}"
    text = str(value).strip()
    return text if text else "n/a"


def _discord_timestamp(event: dict[str, Any]) -> str:
    """ISO-8601 timestamp for the embed (Discord wants millisecond precision)."""
    stamp: datetime | None = None
    raw = event.get("release_time_utc")
    if raw:
        try:
            stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            stamp = None
    if stamp is None:
        stamp = datetime.now(timezone.utc)
    elif stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def build_discord_payload(event: dict[str, Any]) -> dict[str, Any]:
    """Build the Discord webhook body for a released event.

    Discord does not accept the hub's flat n8n payload, so the event is
    re-rendered into the ``{"content": ..., "embeds": [...]}`` shape the
    Discord webhook API expects: one short plain-text line (event name and
    USD bias) plus a single embed carrying the numbers of the release.
    """
    name = str(event.get("event_name") or "event")
    direction = _usd_direction(event)
    label = {DIRECTION_UP: "bullish", DIRECTION_DOWN: "bearish"}.get(direction, "neutral")
    content = f"{name} - USD {label}"
    if len(content) > DISCORD_CONTENT_MAX:
        content = content[: DISCORD_CONTENT_MAX - 1] + "\u2026"

    embed = {
        "title": name[:DISCORD_TITLE_MAX],
        "description": format_title(event)[:DISCORD_DESCRIPTION_MAX],
        "color": _discord_color(direction),
        "fields": [
            {
                "name": "Currency",
                "value": _discord_field_value(event.get("currency")),
                "inline": True,
            },
            {
                "name": "Impact",
                "value": _discord_field_value(event.get("impact")),
                "inline": True,
            },
            {"name": "Actual", "value": _discord_field_value(event.get("actual")), "inline": True},
            {
                "name": "Forecast",
                "value": _discord_field_value(event.get("forecast")),
                "inline": True,
            },
            {
                "name": "Previous",
                "value": _discord_field_value(event.get("previous")),
                "inline": True,
            },
            {
                "name": "Surprise",
                "value": _discord_field_value(event.get("surprise")),
                "inline": True,
            },
            {
                "name": "Surprise %",
                "value": _discord_field_value(event.get("surprise_pct"), suffix="%"),
                "inline": True,
            },
            {
                "name": "Event ID",
                "value": _discord_field_value(event.get("event_id")),
                "inline": True,
            },
        ],
        "timestamp": _discord_timestamp(event),
        "footer": {"text": f"Source: {event.get('source') or 'economist hub'}"},
    }
    return {"content": content, "embeds": [embed]}


class WebhookNotifier:
    """Sends release alerts to the configured webhook endpoint."""

    def __init__(
        self,
        url: str | None = None,
        *,
        timeout: float = 10.0,
        session: requests.Session | None = None,
        db: Any = None,
    ) -> None:
        self.url = url or os.environ.get("WEBHOOK_URL") or None
        self.timeout = timeout
        self.session = session or requests.Session()
        self.db = db

    # ------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(self.url)

    # ------------------------------------------------------------------
    def send(self, event: dict[str, Any]) -> WebhookResult:
        """Send one release alert."""
        if not self.enabled:
            return WebhookResult(ok=False, channel="none", status="disabled")

        payload = build_payload(event)
        channel = detect_channel(self.url or "")
        try:
            if channel == CHANNEL_TELEGRAM:
                result = self._send_telegram(payload)
            elif channel == CHANNEL_PUSHOVER:
                result = self._send_pushover(payload)
            elif channel == CHANNEL_DISCORD:
                result = self._send_discord(build_discord_payload(event))
            else:
                result = self._send_generic(payload)
        except Exception as exc:  # noqa: BLE001 - alerting must never break the sync
            LOGGER.warning("Webhook delivery failed: %s", exc)
            result = WebhookResult(ok=False, channel=channel, status="error", error=str(exc))

        self._log(event, payload, result)
        return result

    # ------------------------------------------------------------------
    def send_payload(
        self,
        body: dict[str, Any],
        *,
        event_id: str | None = None,
        event_name: str | None = None,
    ) -> WebhookResult:
        """Send a pre-built body.

        A session brief is not a release event, so it cannot be expressed as
        one - it carries its own fields and its own narrative.  The body is
        shaped for the channel: Discord takes the ``content`` line and the
        ``embeds`` as they are, Telegram and Pushover take the content line as
        their message, and a generic receiver takes the whole document.
        """
        if not self.enabled:
            return WebhookResult(ok=False, channel="none", status="disabled")

        channel = detect_channel(self.url or "")
        content = str(body.get("content") or body.get("title") or "")
        try:
            if channel == CHANNEL_TELEGRAM:
                result = self._send_telegram({"title": content})
            elif channel == CHANNEL_PUSHOVER:
                result = self._send_pushover({"title": content})
            elif channel == CHANNEL_DISCORD:
                result = self._send_discord(body)
            else:
                result = self._send_generic(body)
        except Exception as exc:  # noqa: BLE001 - alerting must never break the run
            LOGGER.warning("Webhook delivery failed: %s", exc)
            result = WebhookResult(ok=False, channel=channel, status="error", error=str(exc))

        self._log(
            {"event_id": event_id, "event_name": event_name},
            body,
            result,
        )
        return result

    # ------------------------------------------------------------------
    def _send_generic(self, payload: dict[str, Any]) -> WebhookResult:
        response = self.session.post(
            self.url, json=payload, timeout=self.timeout, headers={"Content-Type": "application/json"}
        )
        ok = 200 <= response.status_code < 300
        return WebhookResult(
            ok=ok,
            channel=CHANNEL_GENERIC,
            status="sent" if ok else "failed",
            http_code=response.status_code,
            error=None if ok else response.text[:300],
        )

    def _send_telegram(self, payload: dict[str, Any]) -> WebhookResult:
        chat_id = os.environ.get("TELEGRAM_CHAT_ID")
        if not chat_id:
            return WebhookResult(
                ok=False,
                channel=CHANNEL_TELEGRAM,
                status="error",
                error="TELEGRAM_CHAT_ID is not configured",
            )
        body = {"chat_id": chat_id, "text": payload.get("title"), "disable_web_page_preview": True}
        response = self.session.post(self.url, json=body, timeout=self.timeout)
        ok = 200 <= response.status_code < 300
        return WebhookResult(
            ok=ok,
            channel=CHANNEL_TELEGRAM,
            status="sent" if ok else "failed",
            http_code=response.status_code,
            error=None if ok else response.text[:300],
        )

    def _send_discord(self, payload: dict[str, Any]) -> WebhookResult:
        """Post the Discord body (``content`` + ``embeds``) to the webhook.

        Discord answers ``204 No Content`` on success and ``429`` when the
        webhook is rate limited.  The generic ``2xx`` rule covers the former,
        the latter is reported as a failed delivery.
        """
        response = self.session.post(
            self.url, json=payload, timeout=self.timeout, headers={"Content-Type": "application/json"}
        )
        ok = 200 <= response.status_code < 300
        return WebhookResult(
            ok=ok,
            channel=CHANNEL_DISCORD,
            status="sent" if ok else "failed",
            http_code=response.status_code,
            error=None if ok else response.text[:300],
        )

    def _send_pushover(self, payload: dict[str, Any]) -> WebhookResult:
        token = os.environ.get("PUSHOVER_TOKEN")
        user = os.environ.get("PUSHOVER_USER")
        if not token or not user:
            return WebhookResult(
                ok=False,
                channel=CHANNEL_PUSHOVER,
                status="error",
                error="PUSHOVER_TOKEN / PUSHOVER_USER are not configured",
            )
        body = {"token": token, "user": user, "message": payload.get("title")}
        response = self.session.post(self.url, data=body, timeout=self.timeout)
        ok = 200 <= response.status_code < 300
        return WebhookResult(
            ok=ok,
            channel=CHANNEL_PUSHOVER,
            status="sent" if ok else "failed",
            http_code=response.status_code,
            error=None if ok else response.text[:300],
        )

    # ------------------------------------------------------------------
    def _log(self, event: dict[str, Any], payload: dict[str, Any], result: WebhookResult) -> None:
        if self.db is None:
            return
        try:
            self.db.log_webhook(
                event_id=event.get("event_id"),
                event_name=event.get("event_name"),
                channel=result.channel,
                payload=json.dumps(payload, default=str),
                status=result.status,
                http_code=result.http_code,
                error=result.error,
            )
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Could not persist webhook log: %s", exc)
