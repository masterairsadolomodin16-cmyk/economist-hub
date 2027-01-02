"""SQLite persistence for macro observations, calendar events and market quotes.

Design notes
------------
* ``macro_series`` is keyed by ``(series_id, obs_date, vintage_date,
  revision_seq)``.  A revised print is therefore *added* as a new row instead
  of overwriting history, which keeps the revision trail auditable - including
  a revision FRED publishes on the very day of the original print, which
  shares the vintage date and is numbered by ``revision_seq``.
* ``calendar_events`` is keyed by a stable ``event_id`` produced by the
  calendar merge stage, so the same USD event coming from Forex Factory and
  Investing.com collapses into a single row.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = "1"


#: A refresh that has been running for longer than this is not a refresh that
#: is still working - it is a refresh whose host died in the middle of it.
STUCK_RUN_MINUTES = 30


def utcnow_iso() -> str:
    """Current UTC timestamp as an ISO-8601 string ending in ``Z``."""
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


@dataclass
class MacroUpsertResult:
    """Outcome of writing one batch of macro observations."""

    new_observations: int = 0
    revised_observations: int = 0
    unchanged_observations: int = 0
    revisions: list[dict[str, Any]] = field(default_factory=list)

    @property
    def total(self) -> int:
        return (
            self.new_observations
            + self.revised_observations
            + self.unchanged_observations
        )


@dataclass
class EventUpsertResult:
    """Outcome of writing one batch of calendar events."""

    inserted: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    newly_released: list[dict[str, Any]] = field(default_factory=list)
    inserted_with_actual: list[dict[str, Any]] = field(default_factory=list)
    merged_sources: list[str] = field(default_factory=list)


class Database:
    """Thin, dependency-free wrapper around the hub SQLite database."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        self._migrations_applied = False

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------
    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.path, timeout=30.0)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Schema
    # ------------------------------------------------------------------
    def init_schema(self) -> None:
        """Create the schema, then bring the database up to date.

        ``schema.sql`` describes the database a fresh install gets.
        ``db/migrations/*.sql`` carries the changes an *existing* database
        needs - a column added to a table, a new vintage key on the macro
        series.  Running both here means a database is always in the shape
        the code expects, whichever process opens it.
        """
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        self.conn.executescript(sql)
        self.conn.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (SCHEMA_VERSION,),
        )
        self.conn.commit()
        if not self._migrations_applied:
            # Imported here: the migration runner only needs the object it is
            # given, and this keeps the two modules independent of import
            # order.
            from db.migrations import apply_migrations

            apply_migrations(self)
            self._migrations_applied = True

    # ------------------------------------------------------------------
    # Macro series
    # ------------------------------------------------------------------
    def upsert_macro_observations(
        self,
        series_id: str,
        observations: Iterable[dict[str, Any]],
        *,
        source: str = "fred",
        vintage_date: str | None = None,
    ) -> MacroUpsertResult:
        """Persist observations, tracking new prints and revisions.

        Each observation is a mapping with ``obs_date`` (ISO date) and
        ``value`` (float or ``None``).  ``vintage_date`` defaults to today,
        which is how FRED exposes the current real-time vintage.

        A print that differs from the stored one is **added**, never written
        over.  It gets its own row: a later vintage when the revision arrived
        on a later day, and the next ``revision_seq`` under the same vintage
        when it arrived on the same day - FRED does republish an observation
        on the day it first published it, and that print must survive.
        """
        result = MacroUpsertResult()
        fetched_at = utcnow_iso()
        default_vintage = vintage_date or fetched_at[:10]
        rows = list(observations)

        # One read of the whole series: the current print of every observation
        # date, and the sequence number already used under each vintage.
        prints: dict[str, tuple[float, str, int]] = {}
        seqs: dict[tuple[str, str], int] = {}
        for row in self.conn.execute(
            "SELECT obs_date, value, vintage_date, revision_seq FROM macro_series "
            "WHERE series_id = ? ORDER BY obs_date ASC, vintage_date ASC, revision_seq ASC",
            (series_id,),
        ):
            obs_date = str(row["obs_date"])
            vintage = str(row["vintage_date"])
            seq = int(row["revision_seq"] or 0)
            seqs[(obs_date, vintage)] = max(seqs.get((obs_date, vintage), -1), seq)
            if row["value"] is None:
                continue
            known = prints.get(obs_date)
            if known is None or (vintage, seq) > (known[1], known[2]):
                prints[obs_date] = (float(row["value"]), vintage, seq)

        for obs in rows:
            obs_date = obs.get("obs_date")
            if not obs_date:
                continue
            value = obs.get("value")
            if value is None:
                continue
            value = float(value)
            vintage = obs.get("vintage_date") or default_vintage

            known = prints.get(obs_date)
            if known is None:
                result.new_observations += 1
            elif abs(known[0] - value) > 1e-12:
                result.revised_observations += 1
                result.revisions.append(
                    {
                        "series_id": series_id,
                        "obs_date": obs_date,
                        "old_value": known[0],
                        "new_value": value,
                        "old_vintage_date": known[1],
                        "vintage_date": vintage,
                    }
                )
            else:
                # Value unchanged: keep the original vintage row so the
                # database does not duplicate unchanged history every day.
                result.unchanged_observations += 1
                continue

            # The revised print takes the next free sequence number under its
            # vintage: 0 for a vintage that is new, 1, 2, ... for a revision
            # that lands on a day the store already knows.  Nothing is ever
            # overwritten.
            seq = seqs.get((obs_date, vintage), -1) + 1
            seqs[(obs_date, vintage)] = seq
            self.conn.execute(
                "INSERT INTO macro_series "
                "(series_id, obs_date, value, vintage_date, fetched_at, source, revision_seq) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(series_id, obs_date, vintage_date, revision_seq) DO UPDATE SET "
                "value = excluded.value, fetched_at = excluded.fetched_at, "
                "source = excluded.source",
                (series_id, obs_date, value, vintage, fetched_at, source, seq),
            )
            if known is None or (vintage, seq) > (known[1], known[2]):
                prints[obs_date] = (value, vintage, seq)

        self.conn.commit()
        return result

    def upsert_series_meta(self, series_id: str, meta: dict[str, Any]) -> None:
        payload = {
            "title": meta.get("title"),
            "units": meta.get("units"),
            "units_short": meta.get("units_short"),
            "frequency": meta.get("frequency"),
            "frequency_short": meta.get("frequency_short"),
            "seasonal_adjustment": meta.get("seasonal_adjustment"),
            "observation_start": meta.get("observation_start"),
            "observation_end": meta.get("observation_end"),
            "last_updated": meta.get("last_updated"),
        }
        self.conn.execute(
            "INSERT INTO series_meta "
            "(series_id, title, units, units_short, frequency, frequency_short, "
            " seasonal_adjustment, observation_start, observation_end, last_updated, updated_at) "
            "VALUES (:series_id, :title, :units, :units_short, :frequency, :frequency_short, "
            " :seasonal_adjustment, :observation_start, :observation_end, :last_updated, :updated_at) "
            "ON CONFLICT(series_id) DO UPDATE SET "
            "title = excluded.title, units = excluded.units, units_short = excluded.units_short, "
            "frequency = excluded.frequency, frequency_short = excluded.frequency_short, "
            "seasonal_adjustment = excluded.seasonal_adjustment, "
            "observation_start = excluded.observation_start, "
            "observation_end = excluded.observation_end, "
            "last_updated = excluded.last_updated, updated_at = excluded.updated_at",
            {"series_id": series_id, **payload, "updated_at": utcnow_iso()},
        )
        self.conn.commit()

    def latest_observation(self, series_id: str) -> dict[str, Any] | None:
        """Latest non-null value for a series (newest observation date)."""
        row = self.conn.execute(
            "SELECT series_id, obs_date, value, vintage_date, fetched_at, source, revision_seq "
            "FROM macro_series WHERE series_id = ? AND value IS NOT NULL "
            "ORDER BY obs_date DESC, vintage_date DESC, revision_seq DESC LIMIT 1",
            (series_id,),
        ).fetchone()
        return dict(row) if row else None

    def macro_history(
        self, series_id: str, limit: int | None = None, newest_first: bool = False
    ) -> list[dict[str, Any]]:
        """Observation history for a series, one row per observation date.

        Only the newest print of each observation is returned so the series
        reads like a classic time series, while the raw vintage history stays
        available in ``macro_series`` itself.

        "Newest" means the highest vintage and, inside one vintage, the
        highest revision sequence - which is how a revision published on the
        day of the original print replaces it in the reading without erasing
        it from the store.
        """
        sql = (
            "SELECT series_id, obs_date, value, vintage_date, fetched_at, source, revision_seq "
            "FROM ("
            "  SELECT *, ROW_NUMBER() OVER ("
            "     PARTITION BY obs_date ORDER BY vintage_date DESC, revision_seq DESC"
            "  ) AS print_rank"
            "  FROM macro_series WHERE series_id = ? AND value IS NOT NULL"
            ") WHERE print_rank = 1 ORDER BY obs_date "
        )
        params: list[Any] = [series_id]
        if newest_first:
            sql = sql.replace("ORDER BY obs_date ", "ORDER BY obs_date DESC ")
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def macro_vintages(self, series_id: str, obs_date: str) -> list[dict[str, Any]]:
        """Every print of one observation date, oldest first.

        This is the revision trail: the original print and every revision of
        it, each with the vintage it arrived under.
        """
        rows = self.conn.execute(
            "SELECT obs_date, value, vintage_date, fetched_at, revision_seq "
            "FROM macro_series "
            "WHERE series_id = ? AND obs_date = ? ORDER BY vintage_date, revision_seq",
            (series_id, obs_date),
        ).fetchall()
        return [dict(row) for row in rows]

    def latest_observation_date(self) -> str | None:
        """The newest observation date in the store, or ``None``.

        It is the stamp of the data itself, so a cached reading can tell a fresh
        database from one that has taken new observations since the cache was
        filled.
        """
        row = self.conn.execute(
            "SELECT MAX(obs_date) FROM macro_series WHERE value IS NOT NULL"
        ).fetchone()
        return row[0] if row and row[0] else None

    def all_macro_series_ids(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT series_id FROM macro_series ORDER BY series_id"
        ).fetchall()
        return [row["series_id"] for row in rows]

    # ------------------------------------------------------------------
    # Calendar events
    # ------------------------------------------------------------------
    def upsert_calendar_events(
        self, events: Sequence[dict[str, Any]]
    ) -> EventUpsertResult:
        """Insert or update calendar events, detecting newly printed actuals."""
        result = EventUpsertResult()
        now = utcnow_iso()

        for event in events:
            event_id = event.get("event_id")
            if not event_id:
                continue

            existing = self.conn.execute(
                "SELECT actual, release_time_utc, impact, forecast FROM calendar_events "
                "WHERE event_id = ?",
                (event_id,),
            ).fetchone()

            if existing is None:
                result.inserted.append(event_id)
                if event.get("actual") is not None:
                    result.inserted_with_actual.append(
                        {
                            "event_id": event_id,
                            "event_name": event.get("event_name"),
                            "currency": event.get("currency"),
                            "impact": event.get("impact"),
                            "release_time_utc": event.get("release_time_utc"),
                            "actual": event.get("actual"),
                            "forecast": event.get("forecast"),
                            "previous": event.get("previous"),
                            "surprise": event.get("surprise"),
                            "surprise_pct": event.get("surprise_pct"),
                            "polarity_signal": event.get("polarity_signal"),
                        }
                    )
            else:
                result.updated.append(event_id)
                old_actual = existing["actual"]
                new_actual = event.get("actual")
                if new_actual is not None and old_actual is None:
                    result.newly_released.append(
                        {
                            "event_id": event_id,
                            "event_name": event.get("event_name"),
                            "currency": event.get("currency"),
                            "impact": event.get("impact"),
                            "release_time_utc": event.get("release_time_utc"),
                            "actual": new_actual,
                            "forecast": event.get("forecast"),
                            "previous": event.get("previous"),
                            "surprise": event.get("surprise"),
                            "surprise_pct": event.get("surprise_pct"),
                            "polarity_signal": event.get("polarity_signal"),
                        }
                    )

            merged = event.get("merged_sources") or [event.get("source")]
            merged_json = json.dumps(sorted({s for s in merged if s}))

            self.conn.execute(
                """
                INSERT INTO calendar_events (
                    event_id, source, event_name, currency, impact, impact_rank,
                    release_time_utc, actual, forecast, previous, surprise, surprise_pct,
                    polarity_signal, status, updated_at, source_event_id, event_key,
                    unit, merged_sources, raw_actual, raw_forecast, raw_previous
                ) VALUES (
                    :event_id, :source, :event_name, :currency, :impact, :impact_rank,
                    :release_time_utc, :actual, :forecast, :previous, :surprise, :surprise_pct,
                    :polarity_signal, :status, :updated_at, :source_event_id, :event_key,
                    :unit, :merged_sources, :raw_actual, :raw_forecast, :raw_previous
                )
                ON CONFLICT(event_id) DO UPDATE SET
                    source = excluded.source,
                    event_name = excluded.event_name,
                    currency = excluded.currency,
                    impact = excluded.impact,
                    impact_rank = excluded.impact_rank,
                    release_time_utc = excluded.release_time_utc,
                    actual = COALESCE(excluded.actual, calendar_events.actual),
                    forecast = COALESCE(excluded.forecast, calendar_events.forecast),
                    previous = COALESCE(excluded.previous, calendar_events.previous),
                    surprise = COALESCE(excluded.surprise, calendar_events.surprise),
                    surprise_pct = COALESCE(excluded.surprise_pct, calendar_events.surprise_pct),
                    polarity_signal = COALESCE(excluded.polarity_signal, calendar_events.polarity_signal),
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    source_event_id = excluded.source_event_id,
                    event_key = excluded.event_key,
                    unit = excluded.unit,
                    merged_sources = excluded.merged_sources,
                    raw_actual = COALESCE(excluded.raw_actual, calendar_events.raw_actual),
                    raw_forecast = COALESCE(excluded.raw_forecast, calendar_events.raw_forecast),
                    raw_previous = COALESCE(excluded.raw_previous, calendar_events.raw_previous)
                """,
                {
                    "event_id": event_id,
                    "source": event.get("source", "unknown"),
                    "event_name": event.get("event_name", ""),
                    "currency": event.get("currency", ""),
                    "impact": event.get("impact"),
                    "impact_rank": event.get("impact_rank"),
                    "release_time_utc": event.get("release_time_utc", ""),
                    "actual": event.get("actual"),
                    "forecast": event.get("forecast"),
                    "previous": event.get("previous"),
                    "surprise": event.get("surprise"),
                    "surprise_pct": event.get("surprise_pct"),
                    "polarity_signal": event.get("polarity_signal"),
                    "status": event.get("status", "upcoming"),
                    "updated_at": now,
                    "source_event_id": event.get("source_event_id"),
                    "event_key": event.get("event_key"),
                    "unit": event.get("unit"),
                    "merged_sources": merged_json,
                    "raw_actual": event.get("raw_actual"),
                    "raw_forecast": event.get("raw_forecast"),
                    "raw_previous": event.get("raw_previous"),
                },
            )

            if len(result.merged_sources) < len(
                [s for s in merged if s]
            ) or existing is None:
                if len(merged) > 1:
                    result.merged_sources.append(event_id)

        self.conn.commit()
        return result

    def get_calendar_event(self, event_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM calendar_events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return dict(row) if row else None

    def calendar_events(
        self,
        *,
        currency: str | None = None,
        status: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM calendar_events WHERE 1 = 1"
        params: list[Any] = []
        if currency:
            sql += " AND currency = ?"
            params.append(currency.upper())
        if status:
            sql += " AND status = ?"
            params.append(status)
        if since:
            sql += " AND release_time_utc >= ?"
            params.append(since)
        if until:
            sql += " AND release_time_utc <= ?"
            params.append(until)
        sql += " ORDER BY release_time_utc ASC"
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def upcoming_events(
        self, currency: str | None = None, now: str | None = None, limit: int = 25
    ) -> list[dict[str, Any]]:
        return self.calendar_events(
            currency=currency, status="upcoming", since=now or utcnow_iso(), limit=limit
        )

    def released_events(
        self, currency: str | None = None, now: str | None = None, limit: int = 25
    ) -> list[dict[str, Any]]:
        rows = self.calendar_events(currency=currency, status="released", limit=None)
        cutoff = now or utcnow_iso()
        released = [row for row in rows if row["release_time_utc"] <= cutoff]
        released.sort(key=lambda r: r["release_time_utc"], reverse=True)
        return released[:limit]

    # ------------------------------------------------------------------
    # Market quotes
    # ------------------------------------------------------------------
    def upsert_market_quotes(self, quotes: Iterable[dict[str, Any]]) -> int:
        count = 0
        now = utcnow_iso()
        for quote in quotes:
            symbol = quote.get("symbol")
            if not symbol:
                continue
            self.conn.execute(
                """
                INSERT INTO market_quotes (
                    symbol, name, proxy_for, value, prev_close, change, change_pct,
                    as_of, source, updated_at
                ) VALUES (
                    :symbol, :name, :proxy_for, :value, :prev_close, :change, :change_pct,
                    :as_of, :source, :updated_at
                )
                ON CONFLICT(symbol) DO UPDATE SET
                    name = excluded.name, proxy_for = excluded.proxy_for,
                    value = excluded.value, prev_close = excluded.prev_close,
                    change = excluded.change, change_pct = excluded.change_pct,
                    as_of = excluded.as_of, source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                {
                    "symbol": symbol,
                    "name": quote.get("name"),
                    "proxy_for": quote.get("proxy_for"),
                    "value": quote.get("value"),
                    "prev_close": quote.get("prev_close"),
                    "change": quote.get("change"),
                    "change_pct": quote.get("change_pct"),
                    "as_of": quote.get("as_of"),
                    "source": quote.get("source"),
                    "updated_at": now,
                },
            )
            count += 1
        self.conn.commit()
        return count

    def market_quotes(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM market_quotes ORDER BY proxy_for, symbol"
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # Market history - the daily close of each proxy, kept so the annual
    # and transmission analysis can measure what the dollar and gold did.
    # ------------------------------------------------------------------
    def upsert_market_history(self, points: Iterable[dict[str, Any]]) -> int:
        """Store daily closes for the market proxies."""
        count = 0
        for point in points or []:
            symbol = point.get("symbol")
            obs_date = point.get("obs_date")
            value = point.get("value")
            if not symbol or not obs_date or value is None:
                continue
            try:
                self.conn.execute(
                    "INSERT INTO market_history (symbol, proxy_for, obs_date, value, source) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(symbol, obs_date) DO UPDATE SET "
                    "value = excluded.value, source = excluded.source",
                    (
                        symbol,
                        point.get("proxy_for") or symbol,
                        obs_date,
                        float(value),
                        point.get("source"),
                    ),
                )
                count += 1
            except sqlite3.Error:
                continue
        self.conn.commit()
        return count

    def market_history(
        self,
        proxy_for: str | None = None,
        since: str | None = None,
        until: str | None = None,
    ) -> list[dict[str, Any]]:
        """The stored daily closes, oldest first."""
        sql = "SELECT * FROM market_history WHERE 1 = 1"
        params: list[Any] = []
        if proxy_for:
            sql += " AND proxy_for = ?"
            params.append(proxy_for.upper())
        if since:
            sql += " AND obs_date >= ?"
            params.append(since)
        if until:
            sql += " AND obs_date <= ?"
            params.append(until)
        sql += " ORDER BY obs_date ASC"
        try:
            rows = self.conn.execute(sql, params).fetchall()
        except sqlite3.Error:
            return []
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    # Economic intelligence (assessments, regime, system events, metadata)
    #
    # Every method below is defensive: a database that has not been migrated
    # yet simply reports "nothing stored" instead of raising.
    # ------------------------------------------------------------------
    def upsert_economic_assessment(self, assessment: dict[str, Any]) -> int:
        """Insert or replace one economic assessment (keyed by ``generated_at``)."""
        payload = assessment or {}
        generated_at = payload.get("generated_at") or utcnow_iso()
        try:
            cur = self.conn.execute(
                "INSERT INTO economic_assessments (generated_at, health_score, health_band, "
                "condition, direction, cycle, recession_risk, usd_bias, confidence, payload) "
                "VALUES (:generated_at, :health_score, :health_band, :condition, :direction, "
                ":cycle, :recession_risk, :usd_bias, :confidence, :payload) "
                "ON CONFLICT(generated_at) DO UPDATE SET "
                "health_score = excluded.health_score, health_band = excluded.health_band, "
                "condition = excluded.condition, direction = excluded.direction, "
                "cycle = excluded.cycle, recession_risk = excluded.recession_risk, "
                "usd_bias = excluded.usd_bias, confidence = excluded.confidence, "
                "payload = excluded.payload",
                {
                    "generated_at": generated_at,
                    "health_score": payload.get("health_score"),
                    "health_band": payload.get("health_band"),
                    "condition": payload.get("condition"),
                    "direction": payload.get("direction"),
                    "cycle": payload.get("cycle"),
                    "recession_risk": payload.get("recession_risk"),
                    "usd_bias": payload.get("usd_bias"),
                    "confidence": payload.get("confidence"),
                    "payload": json.dumps(payload, default=str),
                },
            )
            self.conn.commit()
            return int(cur.lastrowid or 0)
        except sqlite3.Error:
            return 0

    def latest_economic_assessment(self) -> dict[str, Any] | None:
        """The most recent economic assessment, or ``None``."""
        try:
            row = self.conn.execute(
                "SELECT * FROM economic_assessments "
                "ORDER BY generated_at DESC, id DESC LIMIT 1"
            ).fetchone()
        except sqlite3.Error:
            return None
        return dict(row) if row else None

    def economic_assessment_history(self, limit: int = 50) -> list[dict[str, Any]]:
        """Assessments, newest first."""
        try:
            rows = self.conn.execute(
                "SELECT * FROM economic_assessments "
                "ORDER BY generated_at DESC, id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        except sqlite3.Error:
            return []
        return [dict(row) for row in rows]

    def record_regime(self, regime: dict[str, Any]) -> int:
        """Store one regime snapshot."""
        payload = regime or {}
        try:
            cur = self.conn.execute(
                "INSERT INTO regime_history (recorded_at, regime_score, regime_label, "
                "composite, confidence, coverage, payload) "
                "VALUES (:recorded_at, :regime_score, :regime_label, :composite, "
                ":confidence, :coverage, :payload)",
                {
                    "recorded_at": payload.get("recorded_at")
                    or payload.get("generated_at")
                    or utcnow_iso(),
                    "regime_score": payload.get("regime_score"),
                    "regime_label": payload.get("regime_label"),
                    "composite": payload.get("composite"),
                    "confidence": payload.get("confidence"),
                    "coverage": payload.get("coverage"),
                    "payload": json.dumps(payload, default=str),
                },
            )
            self.conn.commit()
            return int(cur.lastrowid or 0)
        except sqlite3.Error:
            return 0

    def regime_history(self, limit: int = 100) -> list[dict[str, Any]]:
        """Regime snapshots, newest first."""
        try:
            rows = self.conn.execute(
                "SELECT * FROM regime_history ORDER BY recorded_at DESC, id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        except sqlite3.Error:
            return []
        return [dict(row) for row in rows]

    def log_system_event(
        self,
        component: str,
        operation: str,
        status: str,
        message: str = "",
        duration_ms: float | None = None,
        retry_count: int = 0,
    ) -> int:
        """Record the outcome of one connector operation."""
        try:
            cur = self.conn.execute(
                "INSERT INTO system_events (created_at, component, operation, status, "
                "message, duration_ms, retry_count) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    utcnow_iso(),
                    component,
                    operation,
                    status,
                    message,
                    duration_ms,
                    int(retry_count),
                ),
            )
            self.conn.commit()
            return int(cur.lastrowid or 0)
        except sqlite3.Error:
            return 0

    def system_events(self, limit: int = 100) -> list[dict[str, Any]]:
        """System events, newest first."""
        try:
            rows = self.conn.execute(
                "SELECT * FROM system_events ORDER BY id DESC LIMIT ?", (int(limit),)
            ).fetchall()
        except sqlite3.Error:
            return []
        return [dict(row) for row in rows]

    def upsert_indicator_meta(
        self,
        series_id: str,
        tier: str,
        category: str,
        polarity: str,
        source_url: str | None = None,
        note: str | None = None,
    ) -> None:
        """Store what a series *is* (tier, category, polarity, source)."""
        try:
            self.conn.execute(
                "INSERT INTO indicator_meta (series_id, tier, category, polarity, "
                "source_url, verified_at, note) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(series_id) DO UPDATE SET "
                "tier = excluded.tier, category = excluded.category, "
                "polarity = excluded.polarity, source_url = excluded.source_url, "
                "verified_at = excluded.verified_at, note = excluded.note",
                (
                    series_id,
                    tier,
                    category,
                    polarity,
                    source_url,
                    utcnow_iso(),
                    note,
                ),
            )
            self.conn.commit()
        except sqlite3.Error:
            pass

    def indicator_meta(self, series_id: str | None = None) -> list[dict[str, Any]]:
        """Indicator metadata, optionally filtered by series."""
        try:
            if series_id:
                rows = self.conn.execute(
                    "SELECT * FROM indicator_meta WHERE series_id = ?", (series_id,)
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM indicator_meta ORDER BY series_id"
                ).fetchall()
        except sqlite3.Error:
            return []
        return [dict(row) for row in rows]

    def has_webhook_for(self, event_id: str | None) -> bool:
        """``True`` when a release was already delivered successfully.

        Used to prevent duplicate alerts: the calendar merge can publish more
        than one ``event_id`` for the same release, and a successful delivery
        must only be sent once.
        """
        if not event_id:
            return False
        try:
            row = self.conn.execute(
                "SELECT COUNT(*) AS c FROM webhook_log WHERE event_id = ? "
                "AND status IN ('sent', 'ok', 'success', 'delivered')",
                (event_id,),
            ).fetchone()
        except sqlite3.Error:
            return False
        return bool(row and int(row["c"]) > 0)

    # ------------------------------------------------------------------
    # Run bookkeeping
    # ------------------------------------------------------------------
    def start_sync_run(self, mode: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO sync_runs (mode, started_at, status) VALUES (?, ?, 'running')",
            (mode, utcnow_iso()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def finish_sync_run(self, run_id: int, status: str, details: dict[str, Any]) -> None:
        self.conn.execute(
            "UPDATE sync_runs SET finished_at = ?, status = ?, "
            "new_observations = ?, revised_observations = ?, inserted_events = ?, "
            "updated_events = ?, newly_released = ?, alerts_sent = ?, details = ? "
            "WHERE run_id = ?",
            (
                utcnow_iso(),
                status,
                int(details.get("new_observations", 0)),
                int(details.get("revised_observations", 0)),
                int(details.get("inserted_events", 0)),
                int(details.get("updated_events", 0)),
                int(details.get("newly_released", 0)),
                int(details.get("alerts_sent", 0)),
                json.dumps(details, default=str),
                run_id,
            ),
        )
        self.conn.commit()

    def recent_sync_runs(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM sync_runs ORDER BY run_id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    def sync_runs_by_mode(self) -> dict[str, list[dict[str, Any]]]:
        """Every finished run of every mode, oldest first.

        The continuity record reads this to find the periods between two
        refreshes that the cadence cannot explain.
        """
        rows = self.conn.execute(
            "SELECT mode, started_at, finished_at, status FROM sync_runs "
            "WHERE finished_at IS NOT NULL ORDER BY run_id ASC"
        ).fetchall()
        by_mode: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_mode.setdefault(str(row["mode"]), []).append(dict(row))
        return by_mode

    def delivered_event_ids(self) -> set[str]:
        """The keys of the deliveries that went out successfully.

        The continuity record compares these against the slots that were due:
        a slot with no key here was missed.
        """
        rows = self.conn.execute(
            "SELECT DISTINCT event_id FROM webhook_log WHERE status = 'sent'"
        ).fetchall()
        return {str(row["event_id"]) for row in rows if row["event_id"]}

    def channel_start(self) -> str | None:
        """When the platform first tried to reach the reader.

        The delivery record starts later than the refresh record: the hub
        synced for a while before it had somewhere to send anything.  A slot
        that came due before the first attempt was not missed - the channel
        did not exist yet.
        """
        row = self.conn.execute(
            "SELECT MIN(created_at) AS s FROM webhook_log"
        ).fetchone()
        return str(row["s"]) if row and row["s"] else None

    def unfinished_run_count(self) -> int:
        """How many refresh runs started and never finished.

        A run without a finish means the host was switched off in the middle
        of it.  It says nothing about the data - only about the host.
        """
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM sync_runs WHERE finished_at IS NULL"
        ).fetchone()
        return int(row["c"]) if row else 0

    def last_event_id_with_prefix(self, prefix: str) -> str | None:
        """The newest delivered key that starts with ``prefix``.

        The catch-up report uses it to find out what it has already told the
        reader about, so the same outage is never reported twice.
        """
        rows = self.conn.execute(
            "SELECT event_id FROM webhook_log "
            "WHERE status IN ('sent', 'ok', 'success', 'delivered') "
            "AND event_id LIKE ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (f"{prefix}%",),
        ).fetchall()
        if rows and rows[0]["event_id"]:
            return str(rows[0]["event_id"])
        return None

    def service_start(self) -> str | None:
        """When the platform first recorded anything.

        The continuity record starts its window here: a slot that came due
        before the hub existed was never missed, it simply did not exist.
        """
        stamps: list[str] = []
        for sql in (
            "SELECT MIN(started_at) AS s FROM sync_runs",
            "SELECT MIN(created_at) AS s FROM webhook_log",
        ):
            row = self.conn.execute(sql).fetchone()
            if row and row["s"]:
                stamps.append(str(row["s"]))
        return min(stamps) if stamps else None

    def log_webhook(
        self,
        *,
        event_id: str | None,
        event_name: str | None,
        channel: str,
        payload: str,
        status: str,
        http_code: int | None = None,
        error: str | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO webhook_log (event_id, event_name, channel, payload, status, "
            "http_code, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event_id,
                event_name,
                channel,
                payload,
                status,
                http_code,
                error,
                utcnow_iso(),
            ),
        )
        self.conn.commit()

    def recent_webhooks(self, limit: int = 10) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM webhook_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        def _count(table: str) -> int:
            row = self.conn.execute(f"SELECT COUNT(*) AS c FROM {table}").fetchone()
            return int(row["c"])

        last = self.conn.execute(
            "SELECT mode, finished_at, status FROM sync_runs ORDER BY run_id DESC LIMIT 1"
        ).fetchone()
        return {
            "macro_observations": _count("macro_series"),
            "series": len(self.all_macro_series_ids()),
            "calendar_events": _count("calendar_events"),
            "market_quotes": _count("market_quotes"),
            "last_sync": dict(last) if last else None,
        }

    # ------------------------------------------------------------------
    def freshness(self) -> dict[str, Any]:
        """When each source was last refreshed, and how current it is.

        The terminal has to answer "is this still true today?" without the
        reader having to trust the screen.  This is the evidence: the last
        run of every sync mode, the newest observation stored for the macro
        series, the market quotes and the daily market history, and the next
        release still to come.

        The market stamp is deliberately the **least** fresh quote of the set,
        not the freshest: a screen that shows four proxies is only as fresh
        as its stalest one.
        """
        runs: dict[str, dict[str, Any]] = {}
        finished: dict[str, dict[str, Any]] = {}
        for row in self.conn.execute(
            "SELECT mode, started_at, finished_at, status FROM sync_runs ORDER BY run_id DESC"
        ).fetchall():
            record = dict(row)
            mode = str(record["mode"])
            runs.setdefault(mode, record)
            # A run that never finished says nothing about the freshness of the
            # data - it only says the host died mid-pull.  The stamp comes from
            # the newest run that *did* finish.
            if record.get("finished_at"):
                finished.setdefault(mode, record)

        def _scalar(sql: str) -> Any:
            row = self.conn.execute(sql).fetchone()
            return row[0] if row and row[0] is not None else None

        quotes = self.conn.execute(
            "SELECT symbol, name, proxy_for, value, as_of, updated_at FROM market_quotes"
        ).fetchall()
        quote_rows = [dict(row) for row in quotes]
        oldest_quote = min(
            (row["as_of"] for row in quote_rows if row.get("as_of")),
            default=None,
        )

        upcoming = self.conn.execute(
            "SELECT COUNT(*) AS c FROM calendar_events WHERE status = 'upcoming'"
        ).fetchone()

        macro_run = finished.get("macro") or {}
        market_run = finished.get("market") or {}
        calendar_run = finished.get("calendar") or {}
        # A combined run ("all") covers every source, so it is the stamp for
        # each of them when a source has no run of its own.
        combined = finished.get("all") or {}
        macro_run = macro_run or combined
        market_run = market_run or combined
        calendar_run = calendar_run or combined
        # The bot refreshes the market inside its own cycle, so the quotes
        # carry the stamp of that refresh; a market run on its own is the
        # other way the market is refreshed.  The later of the two is the
        # truth.
        quote_refreshed = _scalar("SELECT MAX(updated_at) FROM market_quotes")
        market_refreshed = max(
            [stamp for stamp in (market_run.get("finished_at"), quote_refreshed) if stamp],
            default="",
        )
        newest_vintage = _scalar("SELECT MAX(vintage_date) FROM macro_series")
        # A run that started and never finished is the host dying mid-pull.
        # It is evidence about the *host*, not about the data, and the
        # continuity record is where it belongs - but the count belongs here
        # too, because a reader looking at a stale screen deserves to know
        # that some refreshes died on the way.
        unfinished = _scalar(
            "SELECT COUNT(*) FROM sync_runs WHERE finished_at IS NULL"
        )
        def _run_state(mode: str) -> str:
            """What the newest run of this mode is doing.

            A run that is still working and a run whose host died in the
            middle of it look the same in the log - both say ``running``.
            The difference is the clock: a refresh that has been going for
            half an hour is not working, it is orphaned.
            """
            run = runs.get(mode) or {}
            status = str(run.get("status") or "")
            if status != "running":
                return status
            started = str(run.get("started_at") or "")
            if started:
                try:
                    began = datetime.fromisoformat(started.replace("Z", "+00:00"))
                except ValueError:
                    return status
                if (datetime.now(timezone.utc) - began) > timedelta(
                    minutes=STUCK_RUN_MINUTES
                ):
                    return "stuck"
            return status

        stamp = {
            "macro": {
                "last_run": macro_run.get("finished_at") or "",
                "last_run_status": macro_run.get("status") or "",
                "run_state": _run_state("macro"),
                "newest_observation": _scalar("SELECT MAX(obs_date) FROM macro_series"),
                "newest_vintage": newest_vintage,
                "last_fetched": _scalar("SELECT MAX(fetched_at) FROM macro_series"),
                "observations": _scalar("SELECT COUNT(*) FROM macro_series"),
                "series": len(self.all_macro_series_ids()),
            },
            "market": {
                "last_run": market_refreshed,
                "last_run_status": market_run.get("status") or "",
                "run_state": _run_state("market"),
                "oldest_quote_as_of": oldest_quote or "",
                "newest_close": _scalar("SELECT MAX(obs_date) FROM market_history"),
                "quotes": quote_rows,
            },
            "calendar": {
                "last_run": calendar_run.get("finished_at") or "",
                "last_run_status": calendar_run.get("status") or "",
                "run_state": _run_state("calendar"),
                "events": _scalar("SELECT COUNT(*) FROM calendar_events"),
                "upcoming": int(upcoming["c"]) if upcoming else 0,
            },
        }

        def _provenance(table: str, column: str) -> dict[str, int]:
            """How many rows each source label holds.

            A source label that says it is a fixture is a source label the
            reader can act on: the numbers behind it are simulated, not
            observed.
            """
            rows = self.conn.execute(
                f"SELECT {column} AS label, COUNT(*) AS n FROM {table} "
                f"GROUP BY {column} ORDER BY n DESC"
            ).fetchall()
            return {str(row["label"]): int(row["n"]) for row in rows}

        # The fingerprint changes when the *stored evidence* changes - a new
        # print, a revision, a new close, a new calendar event - and not when
        # a sync merely re-verifies what is already there.  The screen uses
        # it to decide whether anything on it needs repainting.
        #
        # The digest is deliberately cheap: the macro part counts the prints
        # and the revisions the syncs have recorded (a revision is a new row
        # beside the print it replaced, so the stored dates and the count of
        # observations alone would not show that a number moved), the market
        # part digests the quoted values and the daily closes.  No scan of the
        # observation table is needed.
        macro_counts = self.conn.execute(
            "SELECT COALESCE(SUM(new_observations), 0) AS n, "
            "COALESCE(SUM(revised_observations), 0) AS r FROM sync_runs"
        ).fetchone()
        quote_values = [
            [row["symbol"], row["value"]]
            for row in self.conn.execute(
                "SELECT symbol, value FROM market_quotes ORDER BY symbol"
            )
        ]
        closes = [
            [row["symbol"], row["obs_date"], row["value"]]
            for row in self.conn.execute(
                "SELECT m.symbol AS symbol, m.obs_date AS obs_date, m.value AS value "
                "FROM market_history m "
                "JOIN (SELECT symbol, MAX(obs_date) AS d FROM market_history "
                "      GROUP BY symbol) t "
                "  ON t.symbol = m.symbol AND t.d = m.obs_date "
                "ORDER BY m.symbol"
            )
        ]
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "macro": [
                        stamp["macro"]["newest_observation"],
                        stamp["macro"]["newest_vintage"],
                        stamp["macro"]["observations"],
                        int(macro_counts["n"]) if macro_counts else 0,
                        int(macro_counts["r"]) if macro_counts else 0,
                    ],
                    "market": [
                        stamp["market"]["oldest_quote_as_of"],
                        stamp["market"]["newest_close"],
                        quote_values,
                        closes,
                    ],
                    "calendar": [
                        stamp["calendar"]["events"],
                        stamp["calendar"]["upcoming"],
                    ],
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:16]
        return {
            "checked_at": utcnow_iso(),
            "fingerprint": fingerprint,
            "unfinished_runs": int(unfinished or 0),
            "provenance": {
                "macro": _provenance("macro_series", "source"),
                "market": _provenance("market_quotes", "source"),
                "calendar": _provenance("calendar_events", "source"),
            },
            **stamp,
            "modes": runs,
            "finished_modes": finished,
        }
