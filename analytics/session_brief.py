"""The session brief - what the dollar's condition is before a session opens.

Two sessions matter for the dollar: **Tokyo**, which opens the Asia day, and
**New York**, which opens the US day.  An hour before each opens, the hub can
say three things:

1. **What the US economy reads like** - the health score, the condition, the
   direction, the cycle and the recession risk, the USD regime and the scarcity
   read.
2. **Where the dollar stands** - the stored market proxies: the dollar index,
   the majors, gold and the two ends of the curve.
3. **What could move it** - the day's releases, each with the direction the
   hub's own polarity rules give, and what has already landed and done.

The brief is a *model estimate* over stored observations, like everything the
hub prints.  The health reading is the hub's own analytical framework; the
market levels are the last stored proxies; the release list is the stored
calendar.  A release's direction is a **reaction function**, not a forecast of
price: it says how the dollar tends to respond to that print, not where it
will trade afterwards.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any, Sequence

from analytics.economic_condition import analyze_economy, report_score
from analytics.usd_regime import compute_regime
from analytics.usd_scarcity import compute_scarcity
from config import Settings, get_settings
from connectors.calendar.surprise import (
    POLARITY_HIGHER_DOVISH,
    POLARITY_HIGHER_HAWKISH,
    POLARITY_NEUTRAL,
    POLARITY_UNKNOWN,
    polarity_for,
)
from db.database import Database

LOGGER = logging.getLogger(__name__)

#: How long before a session opens the brief is sent.
LEAD_TIME = timedelta(hours=1)

#: How long after its slot a brief may still be sent.  A watcher that wakes a
#: few minutes late, or a scheduled task that runs every five minutes, must
#: still catch the brief it was meant to send rather than skip it.
TOLERANCE = timedelta(minutes=30)

#: The market proxies the brief quotes, with the labels it shows them under.
MARKET_LABELS = {
    "DXY": "Dollar index",
    "UUP": "Dollar ETF",
    "EURUSD": "EUR/USD",
    "GBPUSD": "GBP/USD",
    "USDJPY": "USD/JPY",
    "XAUUSD": "Gold",
    "UST2Y": "2-year yield",
    "UST10Y": "10-year yield",
}


@dataclass(frozen=True)
class Session:
    """One trading session the hub briefs the reader before."""

    key: str
    label: str
    timezone: str
    #: The local time the session opens.
    opens_at: time
    #: The local time the session closes.
    closes_at: time

    def local_open(self, day: Any) -> datetime:
        """The session's open on a local date, as an aware local datetime."""
        return datetime.combine(day, self.opens_at, tzinfo=_zone(self.timezone))


#: The two sessions the hub briefs.
SESSIONS: dict[str, Session] = {
    "tokyo": Session(
        key="tokyo",
        label="Tokyo session",
        timezone="Asia/Tokyo",
        opens_at=time(9, 0),
        closes_at=time(18, 0),
    ),
    "newyork": Session(
        key="newyork",
        label="New York session",
        timezone="America/New_York",
        opens_at=time(9, 30),
        closes_at=time(17, 0),
    ),
}


def _zone(name: str):
    """The timezone, with a fixed-offset fallback if the tz data is missing."""
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - a missing tz database must not break the brief
        LOGGER.warning("The timezone database is not available - using UTC as %s", name)
        return timezone.utc


# ---------------------------------------------------------------------------
# The clock
# ---------------------------------------------------------------------------
def session_open_utc(session: Session, on: datetime) -> datetime:
    """The session's open on the day ``on`` falls in, in UTC."""
    local_day = on.astimezone(_zone(session.timezone)).date()
    return session.local_open(local_day).astimezone(timezone.utc)


def next_open(session: Session, now: datetime) -> datetime:
    """The next time the session opens after ``now``.

    The local date decides the opening, so a daylight-saving change cannot
    drift the schedule: the Tokyo session opens at 00:00 UTC all year, and
    the New York session opens an hour earlier in the summer than in the
    winter.
    """
    zone = _zone(session.timezone)
    local_day = now.astimezone(zone).date()
    opening = session.local_open(local_day).astimezone(timezone.utc)
    if opening > now:
        return opening
    return session.local_open(local_day + timedelta(days=1)).astimezone(timezone.utc)


def session_slots(
    session: Session, now: datetime, *, lead_time: timedelta = LEAD_TIME
) -> list[datetime]:
    """The session's two due times around ``now``.

    The first is the slot for the local day ``now`` falls in - the one that
    just passed, or the one that is still coming.  The second is tomorrow's.
    """
    zone = _zone(session.timezone)
    local_day = now.astimezone(zone).date()
    return [
        session.local_open(local_day).astimezone(timezone.utc) - lead_time,
        session.local_open(local_day + timedelta(days=1)).astimezone(timezone.utc)
        - lead_time,
    ]


def slot_due(
    session: Session,
    now: datetime,
    *,
    lead_time: timedelta = LEAD_TIME,
    tolerance: timedelta = TOLERANCE,
) -> tuple[bool, datetime]:
    """Whether the session's brief is due now, and which slot it belongs to.

    A slot stays due for ``tolerance`` after its time, so a brief that is a
    little late is still worth sending; after that it is stale and the
    reader gets the next one instead.
    """
    slots = session_slots(session, now, lead_time=lead_time)
    for due in slots:
        if due <= now <= due + tolerance:
            return True, due
    # Not due: the next slot is the earliest one still to come.
    future = [due for due in slots if due > now]
    return False, min(future) if future else max(slots)


def next_slot(
    now: datetime,
    *,
    lead_time: timedelta = LEAD_TIME,
    tolerance: timedelta = TOLERANCE,
    after: datetime | None = None,
) -> tuple[Session, datetime]:
    """The session whose brief is due - or the next one to come due.

    When two sessions are due at once the earlier one wins, and the order of
    the sessions is the order they open in.  ``after`` skips the slots that
    have already been dealt with, so a watcher does not keep re-reading the
    brief it has just sent.
    """
    due_now: list[tuple[datetime, Session]] = []
    upcoming: list[tuple[datetime, Session]] = []
    for session in SESSIONS.values():
        for due in session_slots(session, now, lead_time=lead_time):
            if after is not None and due <= after:
                continue
            if due <= now <= due + tolerance:
                due_now.append((due, session))
            elif due > now:
                upcoming.append((due, session))
    if due_now:
        due_now.sort(key=lambda item: item[0])
        return due_now[0][1], due_now[0][0]
    upcoming.sort(key=lambda item: item[0])
    return upcoming[0][1], upcoming[0][0]


def local_stamp(moment: datetime, tz_name: str) -> str:
    """A timestamp in a session's own timezone, for the brief."""
    local = moment.astimezone(_zone(tz_name))
    return local.strftime("%H:%M %Z")


# ---------------------------------------------------------------------------
# The brief
# ---------------------------------------------------------------------------
def _release_effect(event_name: str) -> tuple[str, str]:
    """The USD direction of a release, and how it reads.

    The first half is the reaction function; the second half says which way
    around the forecast the print has to fall.
    """
    polarity = polarity_for(event_name)
    if polarity == POLARITY_HIGHER_HAWKISH:
        return (
            "USD-positive",
            "above the forecast is USD-positive, below it is USD-negative",
        )
    if polarity == POLARITY_HIGHER_DOVISH:
        return (
            "USD-negative",
            "above the forecast is USD-negative, below it is USD-positive",
        )
    if polarity == POLARITY_NEUTRAL:
        return ("no clear directional read", "the dollar's reaction is not mechanical")
    return ("unclassified", "no directional rule covers this release")


def _watch_row(event: dict[str, Any]) -> dict[str, Any]:
    """One release in the brief's watch list."""
    name = str(event.get("event_name") or "")
    direction, effect = _release_effect(name)
    stamp = str(event.get("release_time_utc") or "")
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        when = None
    return {
        "event_id": event.get("event_id"),
        "name": name,
        "time_utc": stamp,
        "time_utc_short": when.strftime("%H:%M UTC") if when else "",
        "impact": event.get("impact"),
        "forecast": event.get("forecast"),
        "previous": event.get("previous"),
        "unit": event.get("unit"),
        "direction": direction,
        "effect": effect,
        "source": event.get("source"),
    }


def _market_rows(db: Database) -> list[dict[str, Any]]:
    """The stored market proxies, in the order the brief shows them."""
    quotes = {row.get("proxy_for"): row for row in db.market_quotes()}
    rows: list[dict[str, Any]] = []
    for proxy, label in MARKET_LABELS.items():
        quote = quotes.get(proxy)
        if not quote:
            continue
        rows.append(
            {
                "proxy": proxy,
                "label": label,
                "value": quote.get("value"),
                "change_pct": quote.get("change_pct"),
                "as_of": quote.get("as_of"),
                "source": quote.get("source"),
            }
        )
    return rows


#: How the stored ``polarity_signal`` reads in the brief.
DIRECTION_LABELS = {
    "bullish_usd": "USD-positive",
    "bearish_usd": "USD-negative",
    "inline": "no directional read",
    "neutral_surprise": "a neutral surprise",
    "pending": "still pending",
}


def _released_direction(signal: Any) -> str:
    """The stored direction of a release, said in words."""
    key = str(signal or "").strip().lower()
    return DIRECTION_LABELS.get(key, key.replace("_", " ") or "no directional read")


def build_session_brief(
    db: Database,
    settings: Settings | None = None,
    *,
    session: Session | None = None,
    now: datetime | None = None,
    opening: datetime | None = None,
    look_ahead_hours: int = 24,
) -> dict[str, Any]:
    """The brief for a session: the condition, the markets and what to watch.

    ``opening`` is the session opening the brief is about.  It defaults to the
    next one, which is right for a brief that is being prepared ahead of time.
    """
    settings = settings or get_settings()
    now = now or datetime.now(timezone.utc)
    session = session or SESSIONS["newyork"]

    assessment = analyze_economy(db, settings)
    regime = compute_regime(db, settings)
    scarcity = compute_scarcity(db, settings, regime=regime)

    opening = opening or next_open(session, now)
    zone = _zone(session.timezone)
    local_day = opening.astimezone(zone).date()
    closing = datetime.combine(local_day, session.closes_at, tzinfo=zone).astimezone(
        timezone.utc
    )

    window_end = now + timedelta(hours=look_ahead_hours)
    # The window is anchored to the moment the brief is *about*, not to the
    # wall clock: a runner that wakes a little late must still see the
    # releases that are due, and a brief prepared for a session must not
    # depend on what time it happens to be when it is built.
    since = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    until = window_end.strftime("%Y-%m-%dT%H:%M:%SZ")
    upcoming = [
        event
        for event in db.upcoming_events(
            currency=settings.currency,
            now=since,
            limit=60,
        )
        if str(event.get("release_time_utc") or "") <= until
    ]
    watch = [
        _watch_row(event)
        for event in upcoming
        if str(event.get("impact") or "").lower() in {"high", "medium"}
    ][:8]

    released = [
        {
            "name": row.get("event_name"),
            "time_utc": row.get("release_time_utc"),
            "actual": row.get("actual"),
            "forecast": row.get("forecast"),
            "surprise": row.get("surprise"),
            "direction": _released_direction(row.get("polarity_signal")),
            "signal": row.get("polarity_signal"),
            "impact": row.get("impact"),
        }
        for row in db.released_events(currency=settings.currency, limit=4)
    ]

    stats = db.stats()
    return {
        "session": session.key,
        "label": session.label,
        "timezone": session.timezone,
        "local_date": local_day.isoformat(),
        "opens_at": opening.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "opens_local": local_stamp(opening, session.timezone),
        "closes_local": local_stamp(closing, session.timezone),
        "due_at": (opening - LEAD_TIME).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lead_time_hours": int(LEAD_TIME.total_seconds() // 3600),
        "generated_at": now.strftime("%Y-%m-%d %H:%M UTC"),
        "generated_at_iso": now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "condition": {
            "health_score": report_score(assessment.health_score),
            "health_band": assessment.health_band,
            "condition": assessment.condition,
            "direction": assessment.direction,
            "momentum": round(float(assessment.momentum), 1),
            "cycle": assessment.cycle,
            "recession_risk": assessment.recession_risk,
            "confidence": round(float(assessment.confidence), 3),
        },
        "usd": {
            "regime_score": round(float(regime.regime_score), 1),
            "regime_label": regime.regime_label,
            "bias": assessment.usd_bias,
            "contributions": dict(assessment.usd_contributions or {}),
        },
        "scarcity": {
            "verdict": scarcity.verdict,
            "scarcity_index": round(float(scarcity.scarcity_index), 1),
            "fundamentals_index": round(float(scarcity.fundamentals_index), 1),
            "gap": round(float(scarcity.gap), 1),
            "implication": scarcity.implication,
        },
        "markets": _market_rows(db),
        "watch": watch,
        "released": released,
        "risks": [
            {
                "title": risk.get("title"),
                "severity": risk.get("severity"),
                "detail": risk.get("detail"),
                "indicators": list(risk.get("indicators") or []),
            }
            for risk in (assessment.risks or [])
        ][:3],
        "data": {
            "series": stats.get("series"),
            "observations": stats.get("macro_observations"),
            "events": stats.get("calendar_events"),
        },
        "notes": [
            "This brief is a model estimate over stored observations, not "
            "official statistics: the health reading, the regime and the "
            "scarcity read are this platform's own analytical framework.",
            "A release's direction is a reaction function - how the dollar "
            "tends to react to that print - not a forecast of price.",
            "Market levels are the last stored proxies and may be behind the "
            "live market.",
        ],
    }


def brief_event_id(session: Session, opening: datetime) -> str:
    """The delivery key of a brief, so it is never sent twice.

    The key carries the session and the *local* date it opens on, so the
    Tokyo session of 30 December and the New York session of 30 December are
    two different briefs, and neither is ever sent twice.
    """
    local_date = opening.astimezone(_zone(session.timezone)).date()
    return f"session-{session.key}-{local_date.isoformat()}"


def summarise(brief: dict[str, Any]) -> str:
    """One line: what the reader needs before the session opens."""
    condition = brief.get("condition") or {}
    usd = brief.get("usd") or {}
    scarcity = brief.get("scarcity") or {}
    return (
        f"USD {condition.get('condition')} · health {condition.get('health_score')} "
        f"({condition.get('health_band')}) · {condition.get('direction')} · "
        f"regime {usd.get('regime_score')} {usd.get('regime_label')} · "
        f"bias {usd.get('bias')} · scarcity {scarcity.get('verdict')} "
        f"({scarcity.get('scarcity_index')} vs {scarcity.get('fundamentals_index')})"
    )
