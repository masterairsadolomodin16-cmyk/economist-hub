"""Data quality assessment for the Economist Hub.

The module answers two questions:

1. *Is every indicator fresh, complete and correctly described?*  For every
   tracked series it reports the latest value, the change against the previous
   observation, how many days old that observation is and how many revisions
   the series collected.
2. *Is the hub itself healthy?*  The report aggregates the series picture with
   the calendar (duplicate releases), the market feeds (last quote per proxy)
   and the system status.

Design rules
------------
* **Never fabricate a value.**  A missing observation is reported as ``None``
  with the status ``MISSING`` - it is never filled with a placeholder, a
  carried-forward value or an average.
* **Never report a misleading percentage.**  ``percent_change`` is ``None``
  when the denominator is zero, and also when the base is negative: a series
  moving from ``-50`` to ``+40`` would read as ``+180 %`` although the level
  actually improved.  The absolute change is reported instead.
* **Staleness is frequency aware.**  The thresholds come from
  ``settings.data_staleness_days`` and are keyed by the observation frequency
  (daily / weekly / monthly / quarterly / annual).

Report fields
-------------
``stale_series``
    series whose newest observation is behind schedule - both ``DELAYED``
    (older than the threshold) and ``STALE`` (older than twice the
    threshold).  The per-series ``status`` tells the two apart.
``missing_series``
    series without a single observation.
``revised_series``
    series that collected more than one vintage for the same observation
    date.

Tiers
-----
==================  ==========================================================
``official``        published statistical agency data
``preliminary``     first estimate of a release
``revised``         a later vintage of a published estimate
``market``          market-derived quotes
``forecast``        consensus / forecast values
``calculated``      model outputs (regime, health score)
``simulated``       fixture / demo data
==================  ==========================================================
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from config import (
    FRED_LABELS,
    FRED_UNITS,
    PUBLICATION_CADENCE_OVERRIDES,
    get_settings,
)

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tiers
# ---------------------------------------------------------------------------
TIER_OFFICIAL = "official"  # published statistical agency data
TIER_PRELIMINARY = "preliminary"  # first estimate of a release
TIER_REVISED = "revised"  # a later vintage of a published estimate
TIER_MARKET = "market"  # market-derived quotes
TIER_FORECAST = "forecast"  # consensus / forecast values
TIER_CALCULATED = "calculated"  # model outputs (regime, health score)
TIER_SIMULATED = "simulated"  # fixture / demo data

#: Status buckets of a single series.
STATUS_HEALTHY = "HEALTHY"
STATUS_DELAYED = "DELAYED"
STATUS_STALE = "STALE"
STATUS_MISSING = "MISSING"

#: Aggregate status of the whole hub.
SYSTEM_HEALTHY = "HEALTHY"
SYSTEM_DEGRADED = "DEGRADED"
SYSTEM_DISCONNECTED = "DISCONNECTED"

#: Sources that publish official statistics.
OFFICIAL_SOURCES: frozenset[str] = frozenset(
    {
        "fred",
        "alfred",
        "bls",
        "bea",
        "census",
        "fed",
        "federal_reserve",
        "chicago_fed",
        "stl_fed",
        "treasury",
        "official",
    }
)

#: Expected number of days between two observations, per frequency.
FREQUENCY_STEP_DAYS: dict[str, float] = {
    "daily": 1.0,
    "weekly": 7.0,
    "monthly": 30.44,
    "quarterly": 91.3,
    "annual": 365.0,
}

#: A gap wider than this multiple of the expected step counts as a missing
#: observation.
MISSING_GAP_FACTOR = 1.5


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def utcnow_iso() -> str:
    """Current UTC timestamp as an ISO-8601 string ending in ``Z``."""
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def normalize_frequency(frequency: str | None) -> str:
    """Reduce a FRED frequency string to ``daily``/``weekly``/``monthly``/...

    ``"Weekly, Ending Friday"`` becomes ``"weekly"``, ``"Quarterly, End of
    Period"`` becomes ``"quarterly"``.  An unknown frequency yields
    ``"unknown"``.
    """
    text = str(frequency or "").strip().lower()
    if not text:
        return "unknown"
    for key in ("annual", "quarterly", "monthly", "weekly", "daily"):
        if key in text:
            return key
    return "unknown"


def classify_tier(source: str, has_vintage_history: bool, is_market: bool) -> str:
    """Classify one series into a data tier.

    * a market quote is always :data:`TIER_MARKET`;
    * a simulated / fixture / demo source is :data:`TIER_SIMULATED`;
    * a consensus or forecast source is :data:`TIER_FORECAST`;
    * a model output is :data:`TIER_CALCULATED`;
    * an explicitly preliminary source is :data:`TIER_PRELIMINARY`;
    * an official statistical source is :data:`TIER_OFFICIAL` - and
      :data:`TIER_REVISED` once the series carries more than one vintage for
      the same observation date (a later vintage of a published estimate).

    Anything that cannot be identified is treated as preliminary, never as
    official.
    """
    if is_market:
        return TIER_MARKET

    text = str(source or "").strip().lower()
    if any(token in text for token in ("simulat", "fixture", "demo", "sample")):
        base = TIER_SIMULATED
    elif any(token in text for token in ("forecast", "consensus")):
        base = TIER_FORECAST
    elif any(token in text for token in ("calculated", "model", "derived")):
        base = TIER_CALCULATED
    elif "prelim" in text:
        base = TIER_PRELIMINARY
    elif not text or text in OFFICIAL_SOURCES:
        base = TIER_OFFICIAL
    else:
        base = TIER_PRELIMINARY

    if has_vintage_history and base == TIER_OFFICIAL:
        return TIER_REVISED
    return base


def _percent_change(latest: float | None, previous: float | None) -> float | None:
    """Percent change, or ``None`` when it would be meaningless.

    ``None`` is returned when

    * either value is missing,
    * the denominator is zero (division by zero), or
    * the base is negative - a sign flip makes the ratio misleading
      (``-50 -> +40`` reads as ``+180 %`` although the level improved).

    The absolute change is always reported separately, so no information is
    lost.
    """
    if latest is None or previous is None:
        return None
    if abs(previous) < 1e-12:
        return None
    if previous < 0:
        return None
    return (latest - previous) / previous * 100.0


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _staleness_threshold(frequency: str, settings: Any) -> int | None:
    thresholds = getattr(settings, "data_staleness_days", None) or {}
    if not isinstance(thresholds, dict):
        return None
    value = thresholds.get(frequency)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Report structures
# ---------------------------------------------------------------------------
@dataclass
class SeriesHealth:
    """Health of a single tracked series."""

    series_id: str
    title: str
    tier: str
    category: str
    units: str
    frequency: str
    latest_value: float | None
    latest_obs_date: str | None
    previous_value: float | None
    absolute_change: float | None
    percent_change: float | None
    staleness_days: float | None
    status: str  # "HEALTHY" | "DELAYED" | "STALE" | "MISSING"
    last_sync: str | None
    revision_count: int
    missing_count: int
    note: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def is_healthy(self) -> bool:
        return self.status == STATUS_HEALTHY


@dataclass
class DataQualityReport:
    """Aggregate data-quality picture of the hub."""

    generated_at: str
    series: list[SeriesHealth]
    stale_series: list[str]
    missing_series: list[str]
    revised_series: list[str]
    calendar_events_total: int
    calendar_duplicates: int
    market_feeds: list[dict]
    system_status: str  # "HEALTHY" | "DEGRADED" | "DISCONNECTED"
    notes: list[str]

    def toDict(self) -> dict[str, Any]:  # noqa: N802 - documented public API
        """Plain-dict representation of the report."""
        return {
            "generated_at": self.generated_at,
            "series": [health.to_dict() for health in self.series],
            "stale_series": list(self.stale_series),
            "missing_series": list(self.missing_series),
            "revised_series": list(self.revised_series),
            "calendar_events_total": int(self.calendar_events_total),
            "calendar_duplicates": int(self.calendar_duplicates),
            "market_feeds": list(self.market_feeds),
            "system_status": self.system_status,
            "notes": list(self.notes),
        }

    #: Snake-case alias of :meth:`toDict`.
    def to_dict(self) -> dict[str, Any]:
        return self.toDict()


# ---------------------------------------------------------------------------
# Metadata validation
# ---------------------------------------------------------------------------
def validate_series_metadata(series_id: str, meta: dict[str, Any], settings: Any) -> dict:
    """Validate the FRED metadata of one series.

    The checks cover the series id, the title, the units, the frequency and
    the observation window.  The result is a dictionary with

    ``valid``
        ``True`` when no blocking issue was found;
    ``issues``
        blocking problems (missing title / units / frequency, unparsable or
        inverted observation dates);
    ``warnings``
        non-blocking observations (unknown series, units that differ from the
        locally configured unit, no staleness threshold for the frequency).
    """
    meta = meta or {}
    settings = settings or get_settings()
    issues: list[str] = []
    warnings: list[str] = []

    title = meta.get("title")
    units = meta.get("units") or meta.get("units_short")
    frequency_raw = meta.get("frequency")
    frequency = normalize_frequency(frequency_raw)
    observation_start = meta.get("observation_start")
    observation_end = meta.get("observation_end")

    if not series_id:
        issues.append("missing series id")

    known = series_id in FRED_LABELS
    if series_id and not known:
        warnings.append(f"{series_id} is not part of the configured FRED registry")

    if not title:
        issues.append("missing title")
    if not units:
        issues.append("missing units")
    if not frequency_raw:
        issues.append("missing frequency")
    elif frequency == "unknown":
        issues.append(f"unrecognised frequency {frequency_raw!r}")
    elif frequency not in FREQUENCY_STEP_DAYS:
        warnings.append(f"unusual frequency {frequency_raw!r}")

    expected_units = FRED_UNITS.get(series_id)
    if expected_units and units and str(expected_units).lower() != str(units).lower():
        warnings.append(f"units {units!r} differ from the configured {expected_units!r}")

    start = _parse_date(observation_start)
    end = _parse_date(observation_end)
    if observation_start and start is None:
        issues.append(f"unparsable observation_start {observation_start!r}")
    if observation_end and end is None:
        issues.append(f"unparsable observation_end {observation_end!r}")
    if start and end and start > end:
        issues.append("observation_start is after observation_end")

    threshold = _staleness_threshold(frequency, settings)
    if threshold is None:
        warnings.append(f"no staleness threshold configured for {frequency!r}")

    return {
        "series_id": series_id,
        "valid": not issues,
        "issues": issues,
        "warnings": warnings,
        "known": known,
        "title": title,
        "units": units,
        "frequency": frequency_raw,
        "frequency_normalized": frequency,
        "observation_start": observation_start,
        "observation_end": observation_end,
        "staleness_days": threshold,
        "checked_at": utcnow_iso(),
    }


# ---------------------------------------------------------------------------
# Assessment
# ---------------------------------------------------------------------------
def _series_scope(settings: Any) -> list[str]:
    """Series the hub is expected to track (macro layer + economic layer)."""
    ordered = getattr(settings, "fred_all_series", None)
    if ordered:
        return list(ordered)
    return list(getattr(settings, "fred_macro_series", []) or []) + list(
        getattr(settings, "fred_economic_series", []) or []
    )


def _indicator_meta_index(db: Any) -> dict[str, dict[str, Any]]:
    getter = getattr(db, "indicator_meta", None)
    if not callable(getter):
        return {}
    try:
        rows = getter()
    except Exception:  # noqa: BLE001 - never break the report
        return {}
    return {str(row.get("series_id")): row for row in rows or []}


def _revision_count(db: Any, series_id: str) -> int:
    try:
        row = db.conn.execute(
            "SELECT COUNT(*) AS c FROM (SELECT obs_date FROM macro_series "
            "WHERE series_id = ? GROUP BY obs_date HAVING COUNT(*) > 1)",
            (series_id,),
        ).fetchone()
    except sqlite3.Error:
        return 0
    return int(row["c"]) if row else 0


def _last_sync(db: Any, series_id: str) -> str | None:
    try:
        row = db.conn.execute(
            "SELECT MAX(fetched_at) AS last FROM macro_series WHERE series_id = ?",
            (series_id,),
        ).fetchone()
    except sqlite3.Error:
        return None
    return row["last"] if row else None


def _weekdays_in(start: date, end: date) -> int:
    """Weekdays in ``[start, end)``."""
    if end <= start:
        return 0
    weeks, _ = divmod((end - start).days, 7)
    days = weeks * 5
    current = start + timedelta(days=weeks * 7)
    while current < end:
        if current.weekday() < 5:
            days += 1
        current += timedelta(days=1)
    return days


def _business_days(start: date, end: date) -> int:
    """Weekdays strictly between two dates.

    A daily series publishes on business days, so the weekdays between two
    observations are the publications the schedule promised in between.
    """
    if end <= start:
        return 0
    return _weekdays_in(start + timedelta(days=1), end)


def _missing_count(history: list[dict[str, Any]], frequency: str) -> int:
    """Number of observation gaps wider than the expected cadence.

    A daily series publishes on business days: the gap between a Friday and
    the following Monday is the weekend, not a missing observation.  The
    engine therefore measures a daily gap in weekdays, not calendar days -
    otherwise every weekend in the history would read as a hole in the data.
    A single skipped session (a market holiday) stays inside the tolerance
    of the rule, the way a single missed monthly print does for a monthly
    series; a hole of two or more sessions is reported.
    """
    if len(history) < 2:
        return 0
    step = FREQUENCY_STEP_DAYS.get(frequency)
    missing = 0
    previous: date | None = None
    for row in history:
        current = _parse_date(row.get("obs_date"))
        if current is None:
            continue
        if previous is not None:
            if frequency == "daily":
                if _business_days(previous, current) > MISSING_GAP_FACTOR:
                    missing += 1
            elif step and (current - previous).days > step * MISSING_GAP_FACTOR:
                missing += 1
        previous = current
    return missing


def _status_for(staleness_days: float | None, threshold: int | None) -> str:
    if threshold is None:
        return STATUS_HEALTHY if staleness_days is not None else STATUS_MISSING
    if staleness_days is None:
        return STATUS_MISSING
    if staleness_days <= threshold:
        return STATUS_HEALTHY
    if staleness_days <= threshold * 2:
        return STATUS_DELAYED
    return STATUS_STALE


def assess_data_quality(db: Any, settings: Any = None) -> DataQualityReport:
    """Build the data-quality report of the hub.

    ``db`` is a :class:`db.database.Database`; ``settings`` defaults to the
    process-wide settings.  Every value is read from the database - nothing
    is estimated or filled in.
    """
    settings = settings or get_settings()
    meta_index = _indicator_meta_index(db)
    series_ids = _series_scope(settings)
    today = date.today()

    health_rows: list[SeriesHealth] = []
    stale: list[str] = []
    missing: list[str] = []
    revised: list[str] = []
    notes: list[str] = []

    for series_id in series_ids:
        try:
            history = db.macro_history(series_id)
        except Exception as exc:  # noqa: BLE001 - a broken series must not stop the report
            LOGGER.warning("Could not read the history of %s: %s", series_id, exc)
            history = []

        meta_row = meta_index.get(series_id, {})
        frequency = normalize_frequency(
            meta_row.get("frequency")
            or _series_frequency(db, series_id)
        )
        # FRED dates some series daily but releases them weekly; the
        # override states the real cadence so a series that is on schedule
        # is not reported as delayed.
        frequency = PUBLICATION_CADENCE_OVERRIDES.get(series_id, frequency)
        threshold = _staleness_threshold(frequency, settings)
        revision_count = _revision_count(db, series_id)

        latest = history[-1] if history else None
        previous = history[-2] if len(history) > 1 else None

        latest_value = float(latest["value"]) if latest and latest.get("value") is not None else None
        previous_value = (
            float(previous["value"]) if previous and previous.get("value") is not None else None
        )
        latest_obs_date = latest.get("obs_date") if latest else None

        absolute_change: float | None = None
        if latest_value is not None and previous_value is not None:
            absolute_change = latest_value - previous_value
        percent_change = _percent_change(latest_value, previous_value)

        staleness_days: float | None = None
        obs_date = _parse_date(latest_obs_date)
        if obs_date is not None:
            staleness_days = float((today - obs_date).days)

        status = _status_for(staleness_days, threshold)
        missing_count = _missing_count(history, frequency)

        tier = classify_tier(
            (latest or {}).get("source") or "fred",
            revision_count > 0,
            False,
        )
        # A persisted tier wins only when it says something the dynamic
        # classification cannot: a simulated / forecast / calculated source.
        # An official series that collected revisions stays "revised".
        registered_tier = meta_row.get("tier")
        if registered_tier and registered_tier not in (TIER_OFFICIAL, TIER_REVISED):
            tier = registered_tier
        category = meta_row.get("category") or "unclassified"

        note_parts: list[str] = []
        if status == STATUS_MISSING:
            note_parts.append("no observations stored")
        else:
            if status == STATUS_STALE:
                note_parts.append(
                    f"last observation is {int(staleness_days)} days old "
                    f"(threshold {threshold} days)"
                )
            elif status == STATUS_DELAYED:
                note_parts.append(
                    f"last observation is {int(staleness_days)} days old "
                    f"(threshold {threshold} days)"
                )
        if revision_count:
            note_parts.append(f"{revision_count} revised observation(s)")
        if missing_count:
            note_parts.append(f"{missing_count} missing observation(s)")
        if (
            latest_value is not None
            and previous_value is not None
            and percent_change is None
            and previous_value != 0
        ):
            note_parts.append(
                "percent change suppressed - negative base makes the ratio misleading"
            )

        health = SeriesHealth(
            series_id=series_id,
            title=FRED_LABELS.get(series_id, series_id),
            tier=tier,
            category=category,
            units=FRED_UNITS.get(series_id, ""),
            frequency=frequency,
            latest_value=latest_value,
            latest_obs_date=latest_obs_date,
            previous_value=previous_value,
            absolute_change=absolute_change,
            percent_change=percent_change,
            staleness_days=staleness_days,
            status=status,
            last_sync=_last_sync(db, series_id),
            revision_count=revision_count,
            missing_count=missing_count,
            note="; ".join(note_parts),
        )
        health_rows.append(health)

        if status in (STATUS_DELAYED, STATUS_STALE):
            stale.append(series_id)
        if status == STATUS_MISSING:
            missing.append(series_id)
        if revision_count:
            revised.append(series_id)

    # ---- calendar ------------------------------------------------------
    calendar_events_total = 0
    calendar_duplicates = 0
    duplicate_groups = 0
    try:
        row = db.conn.execute("SELECT COUNT(*) AS c FROM calendar_events").fetchone()
        calendar_events_total = int(row["c"]) if row else 0
        rows = db.conn.execute(
            "SELECT event_key, COUNT(DISTINCT event_id) AS n FROM calendar_events "
            "WHERE event_key IS NOT NULL AND event_key != '' "
            "GROUP BY event_key HAVING n > 1"
        ).fetchall()
        duplicate_groups = len(rows)
        calendar_duplicates = sum(int(r["n"]) - 1 for r in rows)
    except sqlite3.Error:
        pass

    # ---- market ---------------------------------------------------------
    try:
        market_feeds = list(db.market_quotes())
    except Exception:  # noqa: BLE001
        market_feeds = []

    # ---- system status --------------------------------------------------
    if not health_rows and not calendar_events_total and not market_feeds:
        system_status = SYSTEM_DISCONNECTED
    elif missing or stale or calendar_duplicates:
        system_status = SYSTEM_DEGRADED
    else:
        system_status = SYSTEM_HEALTHY

    if missing:
        notes.append(f"{len(missing)} series have no observations: {', '.join(missing[:8])}")
    if stale:
        notes.append(f"{len(stale)} series are behind schedule: {', '.join(stale[:8])}")
    if revised:
        notes.append(f"{len(revised)} series carry revised vintages")
    if duplicate_groups:
        notes.append(
            f"{calendar_duplicates} duplicate calendar row(s) in {duplicate_groups} event_key group(s)"
        )
    if not market_feeds:
        notes.append("no market quotes stored")
    if system_status == SYSTEM_DISCONNECTED:
        notes.append("no data at all - the hub is disconnected from every source")

    return DataQualityReport(
        generated_at=utcnow_iso(),
        series=health_rows,
        stale_series=stale,
        missing_series=missing,
        revised_series=revised,
        calendar_events_total=calendar_events_total,
        calendar_duplicates=calendar_duplicates,
        market_feeds=market_feeds,
        system_status=system_status,
        notes=notes,
    )


def _series_frequency(db: Any, series_id: str) -> str | None:
    """Frequency of a series as recorded in ``series_meta``."""
    try:
        row = db.conn.execute(
            "SELECT frequency FROM series_meta WHERE series_id = ?", (series_id,)
        ).fetchone()
    except sqlite3.Error:
        return None
    return row["frequency"] if row else None
