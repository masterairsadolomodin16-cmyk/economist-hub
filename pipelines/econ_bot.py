"""The economic bot - a live scenario reader for Discord.

The hub already knows how to read the economy: the economic condition engine
grades the United States, the USD regime engine scores the dollar on four
pillars, and the annual panel classifies each year and measures how the macro
reading reaches the dollar and gold.  What was missing was a voice.

This module is that voice.  It polls, it reads, and it posts a short scenario
update to a Discord webhook when the reading actually changes - when a new
high-impact release lands, or when the regime moves from one reading to
another.  It never repeats itself: the delivery key is a hash of the reading,
so an identical scenario cannot be sent twice, and a scenario that returns to
a state already published stays quiet.

What it posts
-------------
* the current regime - the USD regime score and its label, the economic
  condition, the direction, the cycle and the recession risk;
* the key driver - the year's classification and what is driving it;
* the USD and gold bias - the four-pillar fundamental score for the dollar and
  the macro-driven part of the fitted transmission model for gold;
* the risk caveats - what the reading does not cover.

What it is not
--------------
A **model estimate over official observations**, never a forecast of price.
The caveats travel with every message.

The bot reuses the platform's own pieces - the sync pipeline, the analytics
engine and the webhook notifier - so there is one engine and one delivery
path, not a second dashboard and a second dispatcher.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time as time_module
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

if __package__ in (None, ""):  # allow `python pipelines/econ_bot.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analytics.annual_regime import (  # noqa: E402
    annual_panel,
    market_history_by_year,
    transmission_model,
)
from analytics.catchup import build_body as build_catch_up_body  # noqa: E402
from analytics.catchup import catch_up as build_catch_up  # noqa: E402
from analytics.economic_condition import analyze_economy  # noqa: E402
from analytics.usd_regime import compute_regime  # noqa: E402
from config import Settings, get_settings  # noqa: E402
from connectors.base import install_credential_filter  # noqa: E402
from db.database import Database  # noqa: E402
from pipelines.notify import WebhookNotifier, detect_channel  # noqa: E402

LOGGER = logging.getLogger("economist_hub.bot")

#: Discord embed colours, as decimal integers.
COLOR_BULLISH = 3066993
COLOR_BEARISH = 15158332
COLOR_NEUTRAL = 15844367

#: How many delivery attempts a single alert gets, and the wait between them.
DELIVERY_ATTEMPTS = 3
DELIVERY_BACKOFF = 3.0

#: The poll interval of the watcher, in seconds.
DEFAULT_INTERVAL = 300

#: The releases the bot treats as worth a scenario update.
ALERTABLE_IMPACTS = {"high", "medium"}


# ---------------------------------------------------------------------------
# The reading
# ---------------------------------------------------------------------------
def _number(value: Any, digits: int = 2, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return "n/a"


def _market_state(db: Database) -> dict[str, Any]:
    """Where the dollar and gold stand, and how they got there."""
    quotes = {row.get("proxy_for"): row for row in db.market_quotes()}
    history = market_history_by_year(db, "DXY")
    gold_history = market_history_by_year(db, "XAUUSD")
    current_year = datetime.now(timezone.utc).year

    def _entry(proxy: str, label: str, digits: int, rows: dict[int, dict[str, float]]):
        quote = quotes.get(proxy) or {}
        year = rows.get(current_year) or {}
        return {
            "label": label,
            "value": quote.get("value"),
            "change_pct": quote.get("change_pct"),
            "as_of": quote.get("as_of"),
            "year_change_pct": _year_change(rows, current_year),
        }

    return {
        "dxy": _entry("DXY", "Dollar index", 2, history),
        "gold": _entry("XAUUSD", "Gold", 1, gold_history),
    }


def _year_change(rows: dict[int, dict[str, float]], year: int) -> float | None:
    entry = rows.get(year)
    if not entry or not entry.get("first"):
        return None
    return (entry["last"] / entry["first"] - 1.0) * 100.0


def build_reading(
    db: Database,
    settings: Settings | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The current scenario, assembled by the platform's own engine."""
    settings = settings or get_settings()
    now = now or datetime.now(timezone.utc)

    assessment = analyze_economy(db, settings)
    regime = compute_regime(db, settings)

    transmission: dict[str, Any] = {}
    year_call: dict[str, Any] = {}
    try:
        model = transmission_model(db)
        panel = annual_panel(db, settings, model=model)
        year_call = panel[-1] if panel else {}
        prediction = year_call.get("predicted") or {}
        transmission = {
            "dollar_macro_pct": (prediction.get("dollar") or {}).get("macro_pct"),
            "gold_macro_pct": (prediction.get("gold") or {}).get("macro_pct"),
        }
    except Exception as exc:  # noqa: BLE001 - the reading must not fail on the model
        LOGGER.warning("Transmission model unavailable: %s", exc)

    watch = []
    for event in db.upcoming_events(currency=settings.currency, limit=12):
        if str(event.get("impact") or "").lower() not in ALERTABLE_IMPACTS:
            continue
        watch.append(
            {
                "event_id": event.get("event_id"),
                "name": event.get("event_name"),
                "time_utc": event.get("release_time_utc"),
                "impact": event.get("impact"),
                "forecast": event.get("forecast"),
                "previous": event.get("previous"),
                "unit": event.get("unit"),
            }
        )

    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M UTC"),
        "generated_at_iso": now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "regime": {
            "score": round(float(regime.regime_score), 1),
            "label": regime.regime_label,
            "pillars": {
                name: round(float(getattr(pillar, "regime_score", 0.0)), 1)
                for name, pillar in (regime.pillars or {}).items()
            },
        },
        "condition": {
            "health_score": round(float(assessment.health_score), 1),
            "health_band": assessment.health_band,
            "condition": assessment.condition,
            "direction": assessment.direction,
            "cycle": assessment.cycle,
            "recession_risk": assessment.recession_risk,
            "confidence": round(float(assessment.confidence), 3),
        },
        "year": {
            "year": (year_call.get("metrics") or {}).get("year"),
            "regime": year_call.get("regime"),
            "label": year_call.get("label"),
            "driver": year_call.get("driver"),
            "usd_score": (year_call.get("usd") or {}).get("score"),
            "usd_bias": (year_call.get("usd") or {}).get("bias"),
            "gold_bias": (year_call.get("gold") or {}).get("bias"),
        },
        "markets": _market_state(db),
        "transmission": transmission,
        "watch": watch,
        "caveats": [
            "A model estimate over official observations, not a forecast of price.",
            "A release's direction is a reaction function - how the dollar tends "
            "to react to that print - not a price forecast.",
            "Market levels are the last stored proxies and may be behind the "
            "live market.",
        ],
    }


def signature(reading: dict[str, Any]) -> str:
    """A short hash of the reading, used as the delivery key.

    Only the **discrete** parts of the reading take part - the regime label,
    the condition band, the direction, the year's class and the two biases.
    A price that moves by a cent must not produce a new alert, but a reading
    that moves from "moderately bullish" to "strongly bullish" must.  The two
    transmission numbers are bucketed into five-point bands for the same
    reason: a model revision that moves the gold bias by half a point is not
    a new scenario.
    """
    transmission = reading.get("transmission") or {}

    def _bucket(value: Any) -> Any:
        if value is None:
            return "n/a"
        try:
            return int(round(float(value) / 5.0))
        except (TypeError, ValueError):
            return "n/a"

    parts = [
        str(reading.get("regime", {}).get("label")),
        str(reading.get("condition", {}).get("health_band")),
        str(reading.get("condition", {}).get("direction")),
        str(reading.get("year", {}).get("regime")),
        str(reading.get("year", {}).get("usd_bias")),
        str(reading.get("year", {}).get("gold_bias")),
        str(_bucket(transmission.get("dollar_macro_pct"))),
        str(_bucket(transmission.get("gold_macro_pct"))),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12]
    return digest


# ---------------------------------------------------------------------------
# The body
# ---------------------------------------------------------------------------
def _colour(reading: dict[str, Any]) -> int:
    score = float(reading.get("regime", {}).get("score") or 0.0)
    if score >= 25:
        return COLOR_BULLISH
    if score <= -25:
        return COLOR_BEARISH
    return COLOR_NEUTRAL


def _market_line(reading: dict[str, Any]) -> str:
    markets = reading.get("markets") or {}
    parts: list[str] = []
    for key, digits in (("dxy", 2), ("gold", 1)):
        entry = markets.get(key) or {}
        value = _number(entry.get("value"), digits)
        change = entry.get("change_pct")
        arrow = ""
        text = ""
        if change is not None:
            try:
                pct = float(change)
                if pct > 0:
                    arrow, text = "▲", f"{pct:+.2f}%"
                elif pct < 0:
                    arrow, text = "▼", f"{pct:+.2f}%"
                else:
                    text = "0.00%"
            except (TypeError, ValueError):
                text = ""
        parts.append(f"{entry.get('label')} {value} {arrow} {text}".strip())
    return " · ".join(parts)


def _watch_lines(reading: dict[str, Any]) -> list[str]:
    from connectors.calendar.surprise import (
        POLARITY_HIGHER_DOVISH,
        POLARITY_HIGHER_HAWKISH,
        POLARITY_NEUTRAL,
        polarity_for,
    )

    lines: list[str] = []
    for row in reading.get("watch") or []:
        name = str(row.get("name") or "")
        stamp = str(row.get("time_utc") or "")
        when = stamp[11:16] + " UTC" if len(stamp) >= 16 else "—"
        polarity = polarity_for(name)
        if polarity == POLARITY_HIGHER_HAWKISH:
            direction = "USD-positive above the forecast, USD-negative below"
        elif polarity == POLARITY_HIGHER_DOVISH:
            direction = "USD-negative above the forecast, USD-positive below"
        elif polarity == POLARITY_NEUTRAL:
            direction = "no mechanical directional read"
        else:
            direction = "no directional rule covers this release"
        numbers = []
        if row.get("forecast") is not None:
            numbers.append(f"forecast {_number(row.get('forecast'), 2, row.get('unit') or '')}")
        if row.get("previous") is not None:
            numbers.append(f"previous {_number(row.get('previous'), 2, row.get('unit') or '')}")
        detail = f" · {', '.join(numbers)}" if numbers else ""
        lines.append(f"**{when} {name}** ({row.get('impact') or '—'}) — {direction}{detail}")
    return lines


def build_body(reading: dict[str, Any], *, title: str = "USD scenario update") -> dict[str, Any]:
    """The reading as a Discord body: one content line and two embeds."""
    condition = reading.get("condition") or {}
    regime = reading.get("regime") or {}
    year = reading.get("year") or {}
    transmission = reading.get("transmission") or {}

    content = (
        f"{title} · regime {regime.get('label')} ({regime.get('score')}) · "
        f"{condition.get('condition')} · health {condition.get('health_score')} "
        f"({condition.get('health_band')}) · {condition.get('direction')} · "
        f"{year.get('usd_bias')} · {year.get('gold_bias')}"
    )

    condition_embed = {
        "title": f"Current regime · {title}",
        "description": (
            f"**{regime.get('label')}** ({regime.get('score')}) · "
            f"{condition.get('condition')} · health {condition.get('health_score')}/100 "
            f"({condition.get('health_band')}) · {condition.get('direction')}\n"
            f"Cycle {condition.get('cycle')} · recession risk "
            f"{condition.get('recession_risk')} · coverage "
            f"{round(float(condition.get('confidence') or 0) * 100)}%\n\n"
            f"{_market_line(reading)}"
        ),
        "color": _colour(reading),
        "fields": [
            {"name": "Regime", "value": str(regime.get("label") or "n/a"), "inline": True},
            {"name": "Condition", "value": str(condition.get("condition") or "n/a"), "inline": True},
            {"name": "Direction", "value": str(condition.get("direction") or "n/a"), "inline": True},
            {"name": "Cycle", "value": str(condition.get("cycle") or "n/a"), "inline": True},
            {"name": "Recession risk", "value": str(condition.get("recession_risk") or "n/a"), "inline": True},
            {"name": "Year class", "value": str(year.get("regime") or "n/a"), "inline": True},
            {"name": "USD bias", "value": str(year.get("usd_bias") or "n/a"), "inline": True},
            {"name": "Gold bias", "value": str(year.get("gold_bias") or "n/a"), "inline": True},
        ],
        "timestamp": reading.get("generated_at_iso"),
        "footer": {"text": f"Economist Hub · {title} · generated {reading.get('generated_at')}"},
    }

    driver_lines = [str(year.get("driver") or "The readings do not separate.")]
    transmission_bits = []
    if transmission.get("dollar_macro_pct") is not None:
        transmission_bits.append(
            f"the macro drivers imply {float(transmission['dollar_macro_pct']):+.1f}% "
            "for the dollar"
        )
    if transmission.get("gold_macro_pct") is not None:
        transmission_bits.append(
            f"{float(transmission['gold_macro_pct']):+.1f}% for gold"
        )
    if transmission_bits:
        driver_lines.append("Macro transmission: " + " and ".join(transmission_bits) + ".")

    watch_lines = _watch_lines(reading)
    embeds = [condition_embed]
    embeds.append(
        {
            "title": "Key driver and risk caveats",
            "description": "\n".join(driver_lines)
            + "\n\n"
            + "\n".join(f"· {caveat}" for caveat in reading.get("caveats") or []),
            "color": COLOR_NEUTRAL,
        }
    )
    if watch_lines:
        embeds.append(
            {
                "title": "What could move it",
                "description": "\n".join(watch_lines),
                "color": COLOR_NEUTRAL,
                "footer": {
                    "text": (
                        "A release's direction is a reaction function - how the "
                        "dollar tends to react to that print - not a forecast of price."
                    )
                },
            }
        )
    return {"content": content, "embeds": embeds}


# ---------------------------------------------------------------------------
# The delivery
# ---------------------------------------------------------------------------
def _deliver(
    notifier: WebhookNotifier,
    body: dict[str, Any],
    *,
    event_id: str,
    event_name: str,
) -> dict[str, Any]:
    """Send one alert, with retries and a backoff between them."""
    last: Any = None
    for attempt in range(1, DELIVERY_ATTEMPTS + 1):
        last = notifier.send_payload(body, event_id=event_id, event_name=event_name)
        if last.ok:
            return {"status": last.status, "http_code": last.http_code, "error": last.error}
        if attempt < DELIVERY_ATTEMPTS:
            LOGGER.warning(
                "Delivery attempt %s/%s failed (%s): %s",
                attempt,
                DELIVERY_ATTEMPTS,
                last.http_code,
                last.error,
            )
            time_module.sleep(DELIVERY_BACKOFF * attempt)
    return {"status": last.status, "http_code": last.http_code, "error": last.error}


# ---------------------------------------------------------------------------
# The catch-up
# ---------------------------------------------------------------------------
def _catch_up_report(
    db: Database,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """The catch-up report, or ``None`` when there is nothing new to report.

    The report is read from the delivery log and the refresh record - never
    estimated - and it is wrapped so that a failure in the continuity record
    can never stop the scenario update.
    """
    try:
        return build_catch_up(db, settings, now=now)
    except Exception as exc:  # noqa: BLE001 - the digest must not break the bot
        LOGGER.warning("Catch-up report unavailable: %s", exc)
        return None


def _catch_up_preview(
    db: Database,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """What the catch-up digest would say, without sending anything.

    The dry run shows the digest exactly as it would go out, so the missed
    briefs, the reason for the silence and the current stamps can be read
    before anything reaches the channel.
    """
    report = _catch_up_report(db, settings, now=now)
    if not report:
        return None
    return {
        "event_id": report["event_id"],
        "status": "dry-run",
        "count": report["count"],
        "missed": report["missed"],
        "body": build_catch_up_body(report),
        "report": report,
    }


def _send_catch_up(
    db: Database,
    settings: Settings,
    notifier: WebhookNotifier,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Send the catch-up digest when there are missed briefs to report.

    The digest is keyed by the newest slot it covers, so the same outage is
    never reported twice and a later outage is reported on its own.  It goes
    out *before* the scenario update: a reader who missed a brief needs to
    know that they missed it before the new reading lands on top of it.
    """
    report = _catch_up_report(db, settings, now=now)
    if not report:
        return None

    event_id = report["event_id"]
    if db.has_webhook_for(event_id):
        return {
            "event_id": event_id,
            "status": "duplicate-skipped",
            "count": report["count"],
            "http_code": None,
            "error": None,
        }

    body = build_catch_up_body(report)
    result = _deliver(
        notifier, body, event_id=event_id, event_name="Catch-up digest"
    )
    if result.get("status") == "sent" and not db.has_webhook_for(event_id):
        # The notifier was not holding the store, so the delivery never
        # reached the log - and the log is the only thing that stops the
        # next cycle from reporting the same outage again.
        db.log_webhook(
            event_id=event_id,
            event_name="Catch-up digest",
            channel=detect_channel(
                settings.discord_webhook_url or settings.webhook_url or ""
            ),
            payload=json.dumps(body, default=str),
            status="sent",
            http_code=result.get("http_code"),
        )
    return {
        "event_id": event_id,
        "count": report["count"],
        "missed": report["missed"],
        **result,
    }


def refresh_market(db: Database, settings: Settings) -> dict[str, Any]:
    """Refresh the market proxies the reading quotes.

    The bot calls the platform's own sync functions rather than fetching
    prices itself, so there is one fetch path and one store.  The calendar
    and the macro series are refreshed by their own syncs - the calendar
    sync is also what fires the release alerts - and the bot reads them from
    the same store.
    """
    from pipelines.sync_hub import sync_history, sync_market

    quotes = sync_market(db, settings)
    since = (datetime.now(timezone.utc).date() - timedelta(days=30)).isoformat()
    history = sync_history(db, settings, years=0, since=since)
    return {"quotes": list(quotes.notes), "history": list(history.notes)}


def run_once(
    db: Database,
    settings: Settings,
    *,
    notifier: WebhookNotifier | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
    refresh: bool = True,
) -> dict[str, Any]:
    """One cycle: read the scenario, and post it if it has changed."""
    if refresh and not dry_run:
        try:
            refresh_market(db, settings)
        except Exception as exc:  # noqa: BLE001 - a stale price is better than no alert
            LOGGER.warning("Market refresh failed: %s", exc)

    reading = build_reading(db, settings, now=now)
    key = signature(reading)
    event_id = f"econbot-regime-{key}"

    if dry_run:
        return {
            "event_id": event_id,
            "status": "dry-run",
            "channel": detect_channel(settings.discord_webhook_url or settings.webhook_url or ""),
            "http_code": None,
            "error": None,
            "body": build_body(reading),
            "reading": reading,
            "catch_up": _catch_up_preview(db, settings, now=now),
        }

    url = settings.discord_webhook_url or settings.webhook_url
    notifier = notifier if notifier is not None else WebhookNotifier(
        url, timeout=settings.webhook_timeout, db=db
    )

    # The catch-up comes first: a reader who missed a brief needs to know
    # that they missed it before the scenario lands on top of it.
    catch_up_result = _send_catch_up(db, settings, notifier, now=now)

    if db.has_webhook_for(event_id):
        return {
            "event_id": event_id,
            "status": "unchanged",
            "channel": None,
            "http_code": None,
            "error": None,
            "catch_up": catch_up_result,
        }

    result = _deliver(
        notifier,
        build_body(reading),
        event_id=event_id,
        event_name="USD scenario update",
    )
    return {"event_id": event_id, **result, "reading": reading, "catch_up": catch_up_result}


def watch(
    settings: Settings | None = None,
    *,
    interval: int = DEFAULT_INTERVAL,
    iterations: int = 0,
    dry_run: bool = False,
) -> int:
    """Keep reading and posting.

    ``iterations`` of zero means "keep going"; any other number stops after
    that many cycles.
    """
    settings = settings or get_settings()
    cycles = 0
    while iterations <= 0 or cycles < iterations:
        db = Database(settings.db_path)
        try:
            db.init_schema()
            result = run_once(db, settings, dry_run=dry_run)
            LOGGER.info(
                "scenario %s (%s)", result.get("status"), result.get("event_id")
            )
        except Exception as exc:  # noqa: BLE001 - the bot must survive a bad cycle
            LOGGER.exception("Bot cycle failed: %s", exc)
        finally:
            db.close()
        cycles += 1
        if iterations <= 0 or cycles < iterations:
            time_module.sleep(interval)
    return cycles


# ---------------------------------------------------------------------------
# The entry point
# ---------------------------------------------------------------------------
def _print_body(body: dict[str, Any]) -> None:
    """Print one Discord body the way the channel would receive it."""
    print(body.get("content", ""))
    for embed in body.get("embeds") or []:
        print(f"\n[{embed.get('title')}]")
        print(embed.get("description", ""))
        for field in embed.get("fields") or []:
            print(f"  {field.get('name')}: {field.get('value')}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="econ_bot",
        description="Post live USD economic scenario updates to a Discord webhook.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="run a single cycle and exit (default)",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="keep polling and posting as the reading changes",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_INTERVAL,
        help="the poll interval in seconds (default: %s)" % DEFAULT_INTERVAL,
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=0,
        help="stop after this many cycles (0 = never stop)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="build the alert and print it without sending anything",
    )
    parser.add_argument("--verbose", action="store_true", help="log every step")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s | %(message)s",
    )
    install_credential_filter()
    settings = get_settings()

    if args.watch:
        watch(settings, interval=args.interval, iterations=args.iterations, dry_run=args.dry_run)
        return 0

    db = Database(settings.db_path)
    try:
        db.init_schema()
        result = run_once(db, settings, dry_run=args.dry_run)
    finally:
        db.close()

    if args.dry_run:
        # The digest goes out first, so it is shown first: the dry run must
        # read exactly as the cycle would send it.
        catch_up = result.get("catch_up") or {}
        if catch_up.get("body"):
            _print_body(catch_up["body"])
        _print_body(result.get("body") or {})
        return 0

    print(
        f"{result.get('status')}"
        + (f" (HTTP {result.get('http_code')})" if result.get("http_code") else "")
        + (f" - {result.get('error')}" if result.get("error") else "")
        + (f" [{result.get('event_id')}]" if result.get("event_id") else "")
    )
    return 0 if result.get("status") in {"sent", "unchanged", "dry-run"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
