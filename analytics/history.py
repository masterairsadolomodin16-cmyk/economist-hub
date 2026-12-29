"""Recomputed history - the readings as they stood on a past date.

The hub stores one economic assessment per run, so the assessment log holds a
single point on a fresh database and the history charts have nothing to draw.
The *readings*, however, are computable from the stored observations: the same
engine, fed only the data that existed on a given day, produces the reading as
of that day.  This module does that and returns an honest, labelled series.

What the series is, and what it is not
--------------------------------------
Every point is a **model estimate over stored observations**: the hub's own
analytical framework, applied to the data as it stood on that date.  It is not
an official history, it is not a revision of the data, and it is never written
back over the stored observations.  The series carries that label so the
interface can say it.

Why it is worth computing
-------------------------
The alternative - plotting the stored assessment log - shows one dot on a
fresh database, which reads as "no data" when in fact the database holds
decades of observations.  Recomputing turns the stored history into the line
the terminal is supposed to show, and it is the same engine, so the history and
the live reading agree by construction.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Sequence

from config import Settings, get_settings
from db.database import Database
from analytics.economic_condition import (
    DIMENSION_INDICATORS,
    DIMENSION_KEYS,
    EconomyAssessment,
    analyze_economy,
)

LOGGER = logging.getLogger(__name__)

#: How many observations the engine reads per indicator, by default.  It is
#: the engine's own trailing window; the recomputation never shortens it.
DEFAULT_WINDOW_DAYS = 400

#: How many observations of each series are kept for the recomputation.  The
#: longest window the engine reads is 120 observations, so 400 leaves a wide
#: margin - and it keeps the daily series (26 000 rows) from being walked for
#: every date of the series.
KEEP_OBSERVATIONS = 400


# ---------------------------------------------------------------------------
# The evidence the engine reads
# ---------------------------------------------------------------------------
def engine_series_ids() -> list[str]:
    """Every stored series the condition engine reads."""
    ids: list[str] = []
    for indicators in DIMENSION_INDICATORS.values():
        for indicator in indicators:
            if indicator.series_id and indicator.series_id not in ids:
                ids.append(indicator.series_id)
    return ids


def load_cache(
    db: Database,
    series_ids: Sequence[str] | None = None,
    *,
    trim: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    """Read the engine's evidence once, so a series of dates is cheap."""
    wanted = list(series_ids) if series_ids else engine_series_ids()
    cache: dict[str, list[dict[str, Any]]] = {}
    for series_id in wanted:
        try:
            rows = db.macro_history(series_id)
        except Exception as exc:  # noqa: BLE001 - one missing series must not stop the rest
            LOGGER.warning("Could not read %s for the history: %s", series_id, exc)
            rows = []
        if trim:
            rows = rows[-KEEP_OBSERVATIONS:]
        cache[series_id] = rows
    return cache


# ---------------------------------------------------------------------------
# The memo
# ---------------------------------------------------------------------------
#: The recomputed series, keyed by the database, the window, the step and the
#: newest observation in the store.  A new observation changes the last point,
#: so the stamp is part of the key and the series is never served stale.
_MEMO: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
_MEMO_LIMIT = 8


def _memo_key(
    db: Database, start: date, months: int, end: date
) -> tuple[Any, ...]:
    try:
        stamp = db.latest_observation_date()
    except Exception:  # noqa: BLE001 - the memo still works without a stamp
        stamp = None
    return (
        str(getattr(db, "path", "")),
        start.isoformat(),
        int(months),
        end.isoformat(),
        stamp,
    )


# ---------------------------------------------------------------------------
# The dates
# ---------------------------------------------------------------------------
def month_ends(start: date, end: date, months: int = 1) -> list[date]:
    """The last day of every ``months``-th month between ``start`` and ``end``.

    The month end is the point at which the monthly evidence of that month is
    complete, which is why it is the sampling date and not the first.
    """
    if end < start:
        return []
    step = max(1, int(months))
    dates: list[date] = []
    year, month = start.year, start.month
    while True:
        month += step
        year += (month - 1) // 12
        month = ((month - 1) % 12) + 1
        candidate = _month_end(year, month)
        if candidate > end:
            break
        if candidate >= start:
            dates.append(candidate)
    if not dates or dates[-1] != end:
        dates.append(end)
    return dates


def _month_end(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _window_start(end: date, days: int) -> date:
    return end - timedelta(days=int(days))


# ---------------------------------------------------------------------------
# The recomputation
# ---------------------------------------------------------------------------
def _point(assessment: EconomyAssessment, as_of: date) -> dict[str, Any]:
    """One dated point of the recomputed series."""
    dimensions: dict[str, float | None] = {}
    for key in DIMENSION_KEYS:
        dimension = assessment.dimensions.get(key)
        dimensions[key] = round(dimension.score, 1) if dimension is not None else None
    return {
        "date": as_of.isoformat(),
        "score": round(assessment.health_score, 1),
        "band": assessment.health_band,
        "condition": assessment.condition,
        "direction": assessment.direction,
        "cycle": assessment.cycle,
        "recession_risk": assessment.recession_risk,
        "confidence": assessment.reported_confidence,
        "dimensions": dimensions,
    }


def health_score_series(
    db: Database,
    settings: Settings | None = None,
    *,
    start: date | None = None,
    end: date | None = None,
    months: int = 1,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> list[dict[str, Any]]:
    """The health score and the eight dimensions, recomputed month by month.

    ``window_days`` is how far back the series reaches; ``months`` is the
    sampling step (1 = monthly, 3 = quarterly).
    """
    settings = settings or get_settings()
    last = end or date.today()
    first = start or _window_start(last, window_days)
    dates = month_ends(first, last, months)
    if not dates:
        return []

    key = _memo_key(db, first, months, last)
    memoised = _MEMO.get(key)
    if memoised is not None:
        return [dict(point) for point in memoised]

    cache = load_cache(db)
    points: list[dict[str, Any]] = []
    for as_of in dates:
        try:
            assessment = analyze_economy(
                db, settings, as_of=as_of, history_cache=cache
            )
        except Exception as exc:  # noqa: BLE001 - one bad date must not lose the series
            LOGGER.warning("Could not recompute the reading for %s: %s", as_of, exc)
            continue
        points.append(_point(assessment, as_of))

    if len(_MEMO) >= _MEMO_LIMIT:
        _MEMO.pop(next(iter(_MEMO)))
    _MEMO[key] = points
    return [dict(point) for point in points]


def dimension_series(
    db: Database,
    settings: Settings | None = None,
    *,
    start: date | None = None,
    end: date | None = None,
    months: int = 1,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> dict[str, list[dict[str, Any]]]:
    """The eight dimension series, recomputed over the same window.

    Returned as one list per dimension, each carrying the dimension's own
    score and the dimension's name.
    """
    points = health_score_series(
        db, settings, start=start, end=end, months=months, window_days=window_days
    )
    series: dict[str, list[dict[str, Any]]] = {
        key: [] for key in DIMENSION_KEYS
    }
    for point in points:
        for key in DIMENSION_KEYS:
            value = point["dimensions"].get(key)
            if value is None:
                continue
            series[key].append({"date": point["date"], "value": value})
    return series


def describe(points: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The label the interface shows above a recomputed series."""
    if not points:
        return {
            "method": "recomputed",
            "points": 0,
            "first": None,
            "last": None,
            "note": "No points could be recomputed from the stored observations.",
        }
    return {
        "method": "recomputed",
        "points": len(points),
        "first": points[0]["date"],
        "last": points[-1]["date"],
        "note": (
            "Model estimate over stored observations - the hub's framework "
            "re-applied to the data as it stood on each date. Not an official "
            "history."
        ),
    }
