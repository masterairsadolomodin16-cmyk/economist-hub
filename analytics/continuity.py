"""Continuity - what the hub delivered, and what it could not.

A hub that only knows what it knows because it was awake to learn it has to
say so.  This module reads the evidence the platform already stores - the
delivery log and the refresh record - and reports, per channel, how much of
the last days it covered and where the gaps were.

Nothing here is inferred from a number:

* a session slot is **delivered** when the delivery log holds its key, and
  **missed** when the log does not and the slot's window has closed;
* a refresh gap is a period between two finished runs of the same mode that
  is longer than the cadence can explain - in practice, a host that was
  switched off.

The point is not to look apologetic.  It is to let a reader see, in one
line, whether the readings in front of them are the product of a hub that
never stopped watching.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from analytics.session_brief import (
    LEAD_TIME,
    SESSIONS,
    TOLERANCE,
    Session,
    brief_event_id,
    session_zone,
)
from db.database import Database

#: How many days of history the continuity record covers.
DEFAULT_WINDOW_DAYS = 14

#: A refresh gap longer than this is not a cadence - it is an outage.
DEFAULT_GAP_MINUTES = 45

#: The two verdicts the record can carry.
VERDICT_CONTINUOUS = "continuous"
VERDICT_INTERRUPTED = "interrupted"


def _slot_rows(
    session: Session, days: int, now: datetime, service_start: datetime | None
) -> list[dict[str, Any]]:
    """The session's slots over the window, oldest first.

    The window never reaches back before the channel existed: a slot that came
    due before the platform recorded anything was not missed, it simply did
    not exist yet.  The test is on the moment the slot came due, not on the
    day - a channel that opened at noon has not missed the morning's slot.
    """
    zone = session_zone(session)
    local_today = now.astimezone(zone).date()
    first_day = local_today - timedelta(days=days)
    rows: list[dict[str, Any]] = []
    for offset in range((local_today - first_day).days, -1, -1):
        day = local_today - timedelta(days=offset)
        opening = session.local_open(day).astimezone(timezone.utc)
        due = opening - LEAD_TIME
        if service_start is not None and due < service_start:
            continue
        rows.append(
            {
                "due_at": due.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "opening_at": opening.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "event_id": brief_event_id(session, opening),
                "closed": due + TOLERANCE < now,
            }
        )
    return rows


def session_coverage(
    session: Session,
    delivered: set[str],
    days: int,
    now: datetime,
    service_start: datetime | None = None,
) -> dict[str, Any]:
    """How much of one session's slots the hub actually delivered."""
    rows = _slot_rows(session, days, now, service_start)
    slots: list[dict[str, Any]] = []
    for row in rows:
        if row["event_id"] in delivered:
            status = "delivered"
        elif row["closed"]:
            status = "missed"
        else:
            status = "pending"
        slots.append(
            {
                "due_at": row["due_at"],
                "status": status,
                "event_id": row["event_id"],
            }
        )
    sent = sum(1 for slot in slots if slot["status"] == "delivered")
    missed = sum(1 for slot in slots if slot["status"] == "missed")
    pending = sum(1 for slot in slots if slot["status"] == "pending")
    return {
        "session": session.key,
        "label": session.label,
        "timezone": session.timezone,
        "slots": slots,
        "delivered": sent,
        "missed": missed,
        "pending": pending,
        "coverage": round(sent / (sent + missed), 4) if (sent + missed) else 0.0,
    }


def parse_stamp(stamp: str | None) -> datetime | None:
    """An ISO-8601 stamp as an aware datetime."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None


def missed_slots(
    db: Database,
    *,
    now: datetime | None = None,
    days: int = DEFAULT_WINDOW_DAYS,
    since: datetime | None = None,
) -> list[dict[str, Any]]:
    """The session slots that came due, were not delivered, and are new.

    ``since`` is the moment of the last catch-up report: the slots before it
    have already been told about, so they are not repeated.

    The window never reaches back before the channel existed - a slot that
    came due before the platform had reached the reader was not missed, it
    simply did not exist yet.  A platform with no delivery record and no
    refresh record has no history at all, so it missed nothing.
    """
    now = now or datetime.now(timezone.utc)
    delivered = db.delivered_event_ids()
    channel_start = parse_stamp(db.channel_start()) or parse_stamp(db.service_start())
    if channel_start is None:
        return []
    slots: list[dict[str, Any]] = []
    for session in SESSIONS.values():
        coverage = session_coverage(session, delivered, days, now, channel_start)
        zone = session_zone(session)
        for slot in coverage["slots"]:
            if slot["status"] != "missed":
                continue
            due = parse_stamp(slot["due_at"])
            if due is None:
                continue
            if since is not None and due <= since:
                continue
            local = due.astimezone(zone)
            slots.append(
                {
                    "session": session.key,
                    "label": session.label,
                    "due_at": slot["due_at"],
                    "local": local.strftime("%d %b %H:%M"),
                    "zone": local.tzname() or session.timezone,
                    "event_id": slot["event_id"],
                }
            )
    slots.sort(key=lambda row: row["due_at"])
    return slots


def refresh_gaps(
    db: Database, threshold_minutes: int = DEFAULT_GAP_MINUTES
) -> list[dict[str, Any]]:
    """Periods between two finished refreshes that the cadence cannot explain."""
    gaps: list[dict[str, Any]] = []
    for mode, runs in db.sync_runs_by_mode().items():
        stamps = sorted(
            datetime.fromisoformat(row["finished_at"].replace("Z", "+00:00"))
            for row in runs
            if row.get("finished_at")
        )
        for previous, current in zip(stamps, stamps[1:]):
            minutes = (current - previous).total_seconds() / 60.0
            if minutes < threshold_minutes:
                continue
            gaps.append(
                {
                    "mode": mode,
                    "minutes": round(minutes, 1),
                    "from": previous.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "to": current.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )
    gaps.sort(key=lambda gap: gap["minutes"], reverse=True)
    return gaps


def continuity(
    db: Database,
    settings: Any = None,
    *,
    days: int = DEFAULT_WINDOW_DAYS,
    now: datetime | None = None,
    gap_minutes: int = DEFAULT_GAP_MINUTES,
) -> dict[str, Any]:
    """The continuity record: the coverage, the gaps and the verdict."""
    now = now or datetime.now(timezone.utc)
    delivered = db.delivered_event_ids()
    start_stamp = db.service_start()
    service_start = (
        datetime.fromisoformat(start_stamp.replace("Z", "+00:00"))
        if start_stamp
        else None
    )
    # The channel itself starts later than the platform: the refresh record
    # begins with the first sync, the delivery record with the first attempt
    # to reach the reader.  A slot that came due before the channel existed
    # was not missed.
    channel_start = db.channel_start() or start_stamp
    channel_start_dt = (
        datetime.fromisoformat(channel_start.replace("Z", "+00:00"))
        if channel_start
        else None
    )

    sessions = [
        session_coverage(session, delivered, days, now, channel_start_dt)
        for session in SESSIONS.values()
    ]
    total_delivered = sum(row["delivered"] for row in sessions)
    total_missed = sum(row["missed"] for row in sessions)
    total_pending = sum(row["pending"] for row in sessions)
    gaps = refresh_gaps(db, gap_minutes)
    unfinished = db.unfinished_run_count()

    verdict = VERDICT_CONTINUOUS if not total_missed and not gaps else VERDICT_INTERRUPTED

    notes: list[str] = []
    if total_missed:
        notes.append(
            f"{total_missed} of {total_delivered + total_missed} session briefs were missed - "
            "the channel was not delivering when the slot came due."
        )
    if gaps:
        longest = gaps[0]
        notes.append(
            f"The longest refresh gap was {longest['minutes'] / 60:.1f} hours "
            f"({longest['from']} to {longest['to']}) - the host was off."
        )
    if unfinished:
        notes.append(
            f"{unfinished} refresh runs started and never finished - the host was "
            "switched off in the middle of them."
        )
    if not notes:
        notes.append(
            f"Every slot of the last {days} days was covered and no refresh gap opened."
        )

    return {
        "checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": days,
        "service_start": service_start.strftime("%Y-%m-%dT%H:%M:%SZ") if service_start else "",
        "channel_start": channel_start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        if channel_start_dt
        else "",
        "verdict": verdict,
        "delivered": total_delivered,
        "missed": total_missed,
        "pending": total_pending,
        "unfinished_runs": unfinished,
        "coverage": (
            round(total_delivered / (total_delivered + total_missed), 4)
            if (total_delivered + total_missed)
            else 0.0
        ),
        "sessions": sessions,
        "gaps": gaps[:10],
        "notes": notes,
    }
