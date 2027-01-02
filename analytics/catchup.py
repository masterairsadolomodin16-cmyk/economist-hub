"""Catch-up - telling the reader what the hub missed while it was away.

A reader who gets a brief every session does not need to be told what
happened when the host was off.  But a reader who *missed* a brief needs to
know that they missed it, and why - otherwise the silence looks like a
reading that had nothing to say.

This module turns the continuity record into one message: the slots that
came due and were not delivered, the refresh gap that explains the longest
silence, and the stamp of every source now.  It is read from the delivery
log and the refresh record, never estimated.

The report is keyed by the newest slot it covers, so the same outage is
never reported twice and a later outage is reported on its own.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from analytics.continuity import (
    DEFAULT_GAP_MINUTES,
    parse_stamp,
    missed_slots,
    refresh_gaps,
)
from db.database import Database

LOGGER = logging.getLogger(__name__)

#: The prefix of the delivery key of a catch-up report.
CATCHUP_PREFIX = "catchup-"

#: Discord embed colour, as a decimal integer.
COLOR_WARN = 15158332

#: How many days of missed slots the report looks at.
DEFAULT_LOOKBACK_DAYS = 7

#: A source refreshed within this many minutes is called current.
CURRENT_MINUTES = 60


def _age_minutes(stamp: str | None, now: datetime) -> int | None:
    """How many minutes ago a stamp was, or ``None`` when there is none."""
    moment = parse_stamp(stamp)
    if moment is None:
        return None
    return max(0, int((now - moment).total_seconds() // 60))


def _age(stamp: str | None, now: datetime) -> str:
    """How long ago a stamp was, in the terminal's own shorthand."""
    minutes = _age_minutes(stamp, now)
    if minutes is None:
        return "never"
    if minutes < 1:
        return "now"
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}h"
    return f"{hours // 24}d"


def _gap_overlapping(gaps: list[dict[str, Any]], start: datetime, end: datetime):
    """The longest refresh gap that overlaps the window of the missed slots."""
    overlapping = [
        gap
        for gap in gaps
        if parse_stamp(gap["from"]) is not None
        and parse_stamp(gap["to"]) is not None
        and parse_stamp(gap["to"]) >= start
        and parse_stamp(gap["from"]) <= end
    ]
    return overlapping[0] if overlapping else None


def catch_up(
    db: Database,
    settings: Any = None,
    *,
    now: datetime | None = None,
    days: int = DEFAULT_LOOKBACK_DAYS,
    gap_minutes: int = DEFAULT_GAP_MINUTES,
) -> dict[str, Any] | None:
    """The catch-up report, or ``None`` when there is nothing new to report.

    A report is due when there are session slots that came due, were never
    delivered, and have not been reported before.

    ``settings`` is accepted for symmetry with the rest of the analytics API:
    the report reads the store and the delivery log, never the configuration.
    """
    now = now or datetime.now(timezone.utc)
    previous = db.last_event_id_with_prefix(CATCHUP_PREFIX)
    since = parse_stamp(previous[len(CATCHUP_PREFIX) :] if previous else None)

    slots = missed_slots(db, now=now, days=days, since=since)
    if not slots:
        return None

    start = parse_stamp(slots[0]["due_at"])
    end = parse_stamp(slots[-1]["due_at"])
    gap = _gap_overlapping(refresh_gaps(db, gap_minutes), start, end) if start and end else None

    fresh = db.freshness()
    sources = []
    for key, label in (("macro", "FRED"), ("market", "Market"), ("calendar", "Calendar")):
        block = fresh.get(key) or {}
        stamp = block.get("last_run") or ""
        sources.append(
            {
                "label": label,
                "age": _age(stamp, now),
                "age_minutes": _age_minutes(stamp, now),
                "refreshed_at": stamp,
            }
        )
    current = all(
        row["age_minutes"] is not None and row["age_minutes"] <= CURRENT_MINUTES
        for row in sources
    )

    return {
        "event_id": f"{CATCHUP_PREFIX}{slots[-1]['due_at']}",
        "generated_at": now.strftime("%Y-%m-%d %H:%M UTC"),
        "generated_at_iso": now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "missed": slots,
        "count": len(slots),
        "window": {
            "from": slots[0]["due_at"],
            "to": slots[-1]["due_at"],
        },
        "gap": gap,
        "current": current,
        "sources": sources,
    }


def build_body(report: dict[str, Any]) -> dict[str, Any]:
    """The Discord payload for one catch-up report."""
    missed = report.get("missed") or []
    lines = [
        f"· {row.get('label')} — brief due {row.get('local')} {row.get('zone')}".rstrip()
        for row in missed
    ]
    description = "\n".join(lines) or "No slot was recorded."

    fields: list[dict[str, Any]] = []
    gap = report.get("gap")
    if gap:
        fields.append(
            {
                "name": "The longest refresh gap",
                "value": (
                    f"{float(gap.get('minutes') or 0) / 60:.1f} hours "
                    f"({gap.get('from')} → {gap.get('to')}) "
                    "— no refresh finished in that period"
                ),
                "inline": False,
            }
        )
    stamps = " · ".join(
        f"{row.get('label')} {row.get('age')}" for row in (report.get("sources") or [])
    )
    fields.append(
        {
            "name": "The evidence now",
            "value": stamps or "no source has been refreshed yet",
            "inline": False,
        }
    )

    count = int(report.get("count") or 0)
    content = (
        f"Catch-up: {count} session brief{'s' if count != 1 else ''} were missed."
    )
    # The closing line is derived, never asserted: the readings are only
    # called current when every source says so.
    closing = (
        "the readings are current now"
        if report.get("current")
        else "the source ages are listed above"
    )
    return {
        "content": content,
        "embeds": [
            {
                "title": "What was missed",
                "description": description,
                "color": COLOR_WARN,
                "fields": fields,
                "timestamp": report.get("generated_at_iso"),
                "footer": {
                    "text": (
                        "Economist Hub · the delivery log holds no attempt for these slots · "
                        f"{closing}"
                    )
                },
            }
        ],
    }
