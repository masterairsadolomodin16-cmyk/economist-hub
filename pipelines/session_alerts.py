"""The session briefs - a USD condition note before each trading session.

The hub can brief the reader twice a day: an hour before the **Tokyo** session
opens the Asia day, and an hour before the **New York** session opens the US
day.  Each brief carries the economic condition of the dollar - the health
reading, the regime, the scarcity read - where the dollar stands against the
majors, and what the day's releases could do to it.

What it is
----------
A **model estimate over stored observations**, sent an hour before a session
opens.  The health reading is this platform's own analytical framework; the
market levels are the last stored proxies; the release list is the stored
calendar.  A release's direction is a reaction function - how the dollar tends
to react to that print - and never a forecast of price.  The brief says so, in
its own notes, every time.

How it runs
-----------
``python -m pipelines.session_alerts --session newyork`` sends one brief now.
``python -m pipelines.session_alerts --watch`` waits for the next due slot and
sends it, then waits for the one after that, for as long as it runs.  Each
brief carries a delivery key, so a brief is never sent twice for the same
session - the same guard the release alerts use.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time as time_module
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

if __package__ in (None, ""):  # allow `python pipelines/session_alerts.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analytics.session_brief import (  # noqa: E402
    LEAD_TIME,
    SESSIONS,
    TOLERANCE,
    Session,
    brief_event_id,
    build_session_brief,
    local_stamp,
    next_open,
    next_slot,
    slot_due,
    summarise,
)
from config import Settings, get_settings  # noqa: E402
from connectors.base import install_credential_filter  # noqa: E402
from db.database import Database  # noqa: E402
from pipelines.notify import WebhookNotifier, detect_channel  # noqa: E402

LOGGER = logging.getLogger("economist_hub.sessions")

#: Discord embed colours, as decimal integers.
COLOR_BULLISH = 3066993
COLOR_BEARISH = 15158332
COLOR_NEUTRAL = 15844367

#: How many digits each market proxy is quoted with.
MARKET_DIGITS = {
    "DXY": 2,
    "UUP": 2,
    "EURUSD": 4,
    "GBPUSD": 4,
    "USDJPY": 3,
    "XAUUSD": 1,
    "UST2Y": 2,
    "UST10Y": 3,
}


# ---------------------------------------------------------------------------
# The body
# ---------------------------------------------------------------------------
def _colour(brief: dict[str, Any]) -> int:
    """The colour of the brief: the dollar's lean."""
    regime = str((brief.get("usd") or {}).get("regime_label") or "").upper()
    if "BULLISH" in regime:
        return COLOR_BULLISH
    if "BEARISH" in regime:
        return COLOR_BEARISH
    return COLOR_NEUTRAL


def _number(value: Any, decimals: int = 2, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{decimals}f}{suffix}"
    except (TypeError, ValueError):
        return "n/a"


def _market_line(brief: dict[str, Any]) -> str:
    """Where the dollar stands, as one line."""
    parts: list[str] = []
    for row in brief.get("markets") or []:
        proxy = row.get("proxy")
        value = _number(row.get("value"), MARKET_DIGITS.get(proxy, 2))
        change = row.get("change_pct")
        try:
            pct = float(change) if change is not None else None
        except (TypeError, ValueError):
            pct = None
        if pct is None:
            parts.append(f"{row.get('label')} {value}")
            continue
        if pct > 0:
            mark, text = "▲", f"+{pct:.2f}%"
        elif pct < 0:
            mark, text = "▼", f"{pct:.2f}%"
        else:
            mark, text = "", "0.00%"
        parts.append(f"{row.get('label')} {value} {mark} {text}".strip())
    return " · ".join(parts)


def _watch_lines(brief: dict[str, Any]) -> list[str]:
    """One line per release the reader should watch."""
    lines: list[str] = []
    for row in brief.get("watch") or []:
        numbers = []
        if row.get("forecast") is not None:
            numbers.append(f"forecast {_number(row['forecast'], 2, row.get('unit') or '')}")
        if row.get("previous") is not None:
            numbers.append(f"previous {_number(row['previous'], 2, row.get('unit') or '')}")
        detail = ", ".join(numbers)
        lines.append(
            f"**{row.get('time_utc_short') or '—'} {row.get('name')}** "
            f"({row.get('impact') or '—'}) — {row.get('direction')}, {row.get('effect')}"
            + (f" · {detail}" if detail else "")
        )
    return lines


def _released_lines(brief: dict[str, Any]) -> list[str]:
    """One line per release that has already landed."""
    lines: list[str] = []
    for row in brief.get("released") or []:
        lines.append(
            f"**{row.get('name')}** — actual {_number(row.get('actual'))} "
            f"vs forecast {_number(row.get('forecast'))} · "
            f"{row.get('direction') or 'no directional read'}"
        )
    return lines


def build_body(brief: dict[str, Any]) -> dict[str, Any]:
    """The brief as a Discord body: a content line and two embeds."""
    condition = brief.get("condition") or {}
    usd = brief.get("usd") or {}
    scarcity = brief.get("scarcity") or {}

    content = (
        f"{brief.get('label')} opens {brief.get('opens_local')} "
        f"({brief.get('opens_at', '')[:16].replace('T', ' ')} UTC) — "
        f"USD {condition.get('condition')} · health {condition.get('health_score')} "
        f"({condition.get('health_band')}) · {condition.get('direction')} · "
        f"regime {usd.get('regime_score')} {usd.get('regime_label')}"
    )

    condition_embed = {
        "title": f"USD condition · {brief.get('label')}",
        "description": (
            f"**{condition.get('condition')}** · health {condition.get('health_score')}/100 "
            f"({condition.get('health_band')}) · {condition.get('direction')} "
            f"(momentum {condition.get('momentum')})\n"
            f"Cycle {condition.get('cycle')} · recession risk {condition.get('recession_risk')} "
            f"· coverage {round(float(condition.get('confidence') or 0) * 100)}%\n\n"
            f"{_market_line(brief)}"
        ),
        "color": _colour(brief),
        "fields": [
            {"name": "Health", "value": f"{condition.get('health_score')} ({condition.get('health_band')})", "inline": True},
            {"name": "Condition", "value": str(condition.get("condition") or "n/a"), "inline": True},
            {"name": "Direction", "value": str(condition.get("direction") or "n/a"), "inline": True},
            {"name": "Cycle", "value": str(condition.get("cycle") or "n/a"), "inline": True},
            {"name": "Recession risk", "value": str(condition.get("recession_risk") or "n/a"), "inline": True},
            {"name": "USD regime", "value": f"{usd.get('regime_score')} {usd.get('regime_label')}", "inline": True},
            {"name": "USD bias", "value": str(usd.get("bias") or "n/a"), "inline": True},
            {
                "name": "USD scarcity",
                "value": (
                    f"{scarcity.get('verdict')} — liquidity {scarcity.get('scarcity_index')} "
                    f"vs fundamentals {scarcity.get('fundamentals_index')} "
                    f"(gap {scarcity.get('gap')})"
                ),
                "inline": True,
            },
        ],
        "timestamp": brief.get("generated_at_iso"),
        "footer": {
            "text": (
                f"Economist Hub · {brief.get('data', {}).get('series')} series · "
                f"{brief.get('data', {}).get('observations') or 0:,} observations · "
                "a model estimate over stored observations, not a forecast"
            )
        },
    }

    watch_lines = _watch_lines(brief)
    watch_embed = {
        "title": "What to watch",
        "description": (
            "\n".join(watch_lines)
            if watch_lines
            else "No high-impact release is stored for the next 24 hours."
        ),
        "color": COLOR_NEUTRAL,
        "footer": {
            "text": (
                "A release's direction is a reaction function - how the dollar tends to "
                "react to that print - not a forecast of price."
            )
        },
    }

    embeds = [condition_embed]
    if watch_lines:
        embeds.append(watch_embed)
    released_lines = _released_lines(brief)
    if released_lines:
        embeds.append(
            {
                "title": "What has already landed",
                "description": "\n".join(released_lines),
                "color": COLOR_NEUTRAL,
            }
        )
    return {"content": content, "embeds": embeds}


# ---------------------------------------------------------------------------
# The delivery
# ---------------------------------------------------------------------------
def send_brief(
    db: Database,
    settings: Settings,
    *,
    session: Session,
    now: datetime | None = None,
    notifier: WebhookNotifier | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Build the brief for a session and send it.

    Unless ``force`` is set the brief only goes out when the session's slot is
    due - an hour before the session opens, and for half an hour after that.
    A scheduled task that runs every few minutes therefore sends exactly one
    brief per session, and never a stale one.
    """
    now = now or datetime.now(timezone.utc)
    due, slot = slot_due(session, now)
    if not due and not force and not dry_run:
        return {
            "event_id": None,
            "session": session.key,
            "status": "not-due",
            "next_due": slot.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "channel": None,
            "http_code": None,
            "error": None,
        }

    opening = slot + LEAD_TIME
    brief = build_session_brief(
        db, settings, session=session, now=now, opening=opening
    )
    body = build_body(brief)
    event_id = brief_event_id(session, opening)

    if dry_run:
        return {
            "event_id": event_id,
            "session": session.key,
            "status": "dry-run",
            "channel": detect_channel(settings.webhook_url or ""),
            "http_code": None,
            "error": None,
            "body": body,
            "summary": summarise(brief),
        }

    if db.has_webhook_for(event_id):
        # The brief for this session has already gone out.
        return {
            "event_id": event_id,
            "session": session.key,
            "status": "duplicate-skipped",
            "channel": None,
            "http_code": None,
            "error": None,
            "summary": summarise(brief),
        }

    notifier = notifier if notifier is not None else WebhookNotifier(
        settings.webhook_url, timeout=settings.webhook_timeout, db=db
    )
    result = notifier.send_payload(
        body, event_id=event_id, event_name=f"{session.label} brief"
    )
    return {
        "event_id": event_id,
        "session": session.key,
        "status": result.status,
        "channel": result.channel,
        "http_code": result.http_code,
        "error": result.error,
        "summary": summarise(brief),
    }


def send_due(
    db: Database,
    settings: Settings,
    *,
    now: datetime | None = None,
    notifier: WebhookNotifier | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Send the brief whose slot is due - the next one, if it is due now."""
    now = now or datetime.now(timezone.utc)
    session, due = next_slot(now)
    if due > now:
        return {
            "event_id": None,
            "session": session.key,
            "status": "not-due",
            "next_due": due.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "channel": None,
            "http_code": None,
            "error": None,
        }
    return send_brief(
        db, settings, session=session, now=now, notifier=notifier, dry_run=dry_run
    )


# ---------------------------------------------------------------------------
# The watcher
# ---------------------------------------------------------------------------
def watch(
    settings: Settings | None = None,
    *,
    iterations: int = 0,
    dry_run: bool = False,
    poll_seconds: int = 30,
) -> int:
    """Wait for each due slot and send its brief.

    ``iterations`` of zero means "keep going"; any other number stops after
    that many briefs, which is what a test or a one-off run wants.
    """
    settings = settings or get_settings()
    sent = 0
    handled: datetime | None = None
    while iterations <= 0 or sent < iterations:
        db = Database(settings.db_path)
        try:
            db.init_schema()
            now = datetime.now(timezone.utc)
            session, due = next_slot(now, after=handled)
            wait = (due - now).total_seconds()
            if wait > 0:
                LOGGER.info(
                    "next brief: %s at %s (in %.0f s)",
                    session.label,
                    due.strftime("%Y-%m-%d %H:%M UTC"),
                    wait,
                )
                time_module.sleep(min(wait, poll_seconds * 60))
                continue
            result = send_brief(db, settings, session=session, now=now, dry_run=dry_run)
            handled = due
            LOGGER.info(
                "brief for the %s session: %s (%s)",
                session.key,
                result["status"],
                result.get("summary") or "",
            )
            sent += 1
        finally:
            db.close()
        if iterations <= 0 or sent < iterations:
            time_module.sleep(poll_seconds)
    return sent


# ---------------------------------------------------------------------------
# The schedule
# ---------------------------------------------------------------------------
def schedule(now: datetime | None = None) -> list[dict[str, Any]]:
    """When the next briefs are due - both sessions, in UTC and in their own
    timezone."""
    now = now or datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    for session in SESSIONS.values():
        due, slot = slot_due(session, now)
        opening = next_open(session, now)
        rows.append(
            {
                "session": session.key,
                "label": session.label,
                "timezone": session.timezone,
                "opens_utc": opening.strftime("%Y-%m-%d %H:%M UTC"),
                "opens_local": local_stamp(opening, session.timezone),
                "due_utc": slot.strftime("%Y-%m-%d %H:%M UTC"),
                "due_local": local_stamp(slot, session.timezone),
                "is_due": due,
            }
        )
    return rows


def print_schedule(now: datetime | None = None) -> None:
    """Print the brief schedule."""
    now = now or datetime.now(timezone.utc)
    print(f"now: {now.strftime('%Y-%m-%d %H:%M UTC')} ({now.astimezone().strftime('%Y-%m-%d %H:%M')} local)")
    print("")
    for row in schedule(now):
        print(f"{row['label']} ({row['timezone']})")
        print(f"    opens  {row['opens_local']}  = {row['opens_utc']}")
        print(
            f"    brief  {row['due_local']}  = {row['due_utc']}"
            + ("  <- due now" if row["is_due"] else "")
        )
    print("")


# ---------------------------------------------------------------------------
# The entry point
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="session_alerts",
        description="Send the USD condition brief before the Tokyo and New York sessions.",
    )
    parser.add_argument(
        "--session",
        choices=[*SESSIONS, "auto"],
        default="auto",
        help=(
            "which session to brief. The brief only goes out when the session "
            "is an hour away, so a scheduled task can run this as often as it "
            "likes (default: the next session that is due)"
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="send the brief now, even if the session is not an hour away",
    )
    parser.add_argument(
        "--times",
        action="store_true",
        help="print when the next briefs are due and exit",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="keep running and send every brief as it falls due",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=0,
        help="stop after this many briefs (0 = never stop)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="build the brief and print it without sending anything",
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

    if args.times:
        print_schedule()
        return 0

    if args.watch:
        watch(settings, iterations=args.iterations, dry_run=args.dry_run)
        return 0

    db = Database(settings.db_path)
    try:
        db.init_schema()
        if args.session == "auto":
            result = send_due(db, settings, dry_run=args.dry_run)
        else:
            result = send_brief(
                db,
                settings,
                session=SESSIONS[args.session],
                dry_run=args.dry_run,
                force=args.force,
            )
    finally:
        db.close()

    if args.dry_run:
        body = result.get("body") or {}
        print(f"--- {result.get('session')} ---")
        print(body.get("content", ""))
        for embed in body.get("embeds") or []:
            print(f"\n[{embed.get('title')}]")
            print(embed.get("description", ""))
            for field in embed.get("fields") or []:
                print(f"  {field.get('name')}: {field.get('value')}")
        return 0

    print(
        f"{result.get('session')}: {result.get('status')}"
        + (f" (HTTP {result.get('http_code')})" if result.get("http_code") else "")
        + (f" - {result.get('error')}" if result.get("error") else "")
        + (f" - next due {result.get('next_due')}" if result.get("next_due") else "")
    )
    return 0 if result.get("status") in {"sent", "not-due", "dry-run"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
