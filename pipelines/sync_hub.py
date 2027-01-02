"""Near-real-time sync pipeline for the Economist Hub.

Two execution modes (plus a convenience ``market`` and ``all`` mode):

``--mode macro``
    Daily / post-release FRED sync.  Detects brand new prints and revisions
    of existing observations and refreshes the curated parquet snapshots.
    It pulls **both** the original macro series and the economic intelligence
    series (``settings.fred_macro_series`` + ``settings.fred_economic_series``).
    ``--fred-lookback-days`` shortens the window a run re-requests, which is
    what the fast scheduled refresh uses::

        python pipelines/sync_hub.py --mode macro --fred-lookback-days 30

``--mode calendar``
    Fast polling loop for the live release calendar.  Detects newly populated
    ``actual`` values on Forex Factory / Investing.com and fires a webhook for
    high impact USD releases.

Incremental sync
----------------
By default the macro sync only requests the observations of the last
``settings.fred_history_lookback_days`` days (the FRED ``observation_start``
parameter), which keeps the daily run cheap.  Revisions *inside* that window
are still detected, because the stored vintages are compared row by row.

A **full audit** of the complete history - including revisions that hit
observations older than the window - needs the full pull::

    python pipelines/sync_hub.py --mode macro --full-history

``--full-history`` overrides ``settings.fred_full_history`` for a single run.

Examples
--------
    python pipelines/sync_hub.py --mode macro
    python pipelines/sync_hub.py --mode macro --full-history
    python pipelines/sync_hub.py --mode calendar --interval 60 --iterations 0
    python pipelines/sync_hub.py --mode all --offline          # fixtures only
"""

from __future__ import annotations

import argparse
import inspect
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

if __package__ in (None, ""):  # allow `python pipelines/sync_hub.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analytics.usd_regime import compute_regime  # noqa: E402
from config import INDICATOR_REGISTRY, Settings, get_settings  # noqa: E402
from connectors.calendar import (  # noqa: E402
    ForexFactoryClient,
    InvestingClient,
    merge_events,
)
from connectors.base import install_credential_filter  # noqa: E402
from connectors.fred_client import (  # noqa: E402
    FIXTURE_SOURCE as FRED_FIXTURE_SOURCE,
)
from connectors.fred_client import SOURCE as FRED_SOURCE  # noqa: E402
from connectors.fred_client import FetchedSeries, FredClient  # noqa: E402
from connectors.fred_client import series_source as fred_series_source  # noqa: E402
from connectors.market_client import MarketClient  # noqa: E402
from connectors.market_history import MarketHistoryClient  # noqa: E402
from db.database import Database  # noqa: E402
from db.migrations import apply_migrations  # noqa: E402
from pipelines.notify import WebhookNotifier  # noqa: E402

LOGGER = logging.getLogger("economist_hub.sync")

#: Events that always trigger an alert, regardless of the impact label.
DEFAULT_ALERT_KEYWORDS = (
    "cpi",
    "nfp",
    "non-farm",
    "nonfarm",
    "fomc",
    "gdp",
    "pce",
    "retail sales",
    "ism",
    "claims",
    "unemployment",
    "payroll",
    "wages",
    "pmi",
)


# ---------------------------------------------------------------------------
@dataclass
class SyncReport:
    """Summary of one sync run."""

    mode: str
    new_observations: int = 0
    revised_observations: int = 0
    inserted_events: int = 0
    updated_events: int = 0
    newly_released: int = 0
    alerts_sent: int = 0
    revisions: list[dict[str, Any]] = field(default_factory=list)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "new_observations": self.new_observations,
            "revised_observations": self.revised_observations,
            "inserted_events": self.inserted_events,
            "updated_events": self.updated_events,
            "newly_released": self.newly_released,
            "alerts_sent": self.alerts_sent,
            "revisions": self.revisions,
            "alerts": self.alerts,
            "notes": self.notes,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


def _now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


# ---------------------------------------------------------------------------
# Macro layer
# ---------------------------------------------------------------------------
def _series_source(
    client: Any,
    observations: Sequence[dict[str, Any]],
    *,
    declared: str = FRED_SOURCE,
    declared_fixture: bool = False,
) -> str:
    """The source label stored for a fetched series.

    The label has to tell the truth about where the numbers came from: a
    series served from the bundled fixture is stored as ``fred-fixture``, a
    live pull as ``fred``.  The client marks the observations it took from
    the fixture, so a per-series fallback (no API key, an offline run) is
    disclosed even when the client as a whole is live.
    """
    if declared_fixture:
        return FRED_FIXTURE_SOURCE
    return fred_series_source(
        observations,
        offline=bool(getattr(client, "offline", False)),
        configured=bool(getattr(client, "configured", True)),
        default=declared or FRED_SOURCE,
    )


def _normalise_fetched(client: Any, fetched: Sequence[Any]) -> list[FetchedSeries]:
    """Rebuild the fetched series with a source label that tells the truth."""
    results: list[FetchedSeries] = []
    for series in fetched:
        observations = list(getattr(series, "observations", []) or [])
        source = _series_source(
            client,
            observations,
            declared=str(getattr(series, "source", "") or FRED_SOURCE),
            declared_fixture=bool(getattr(series, "from_fixture", False)),
        )
        results.append(
            FetchedSeries(
                series_id=series.series_id,
                observations=observations,
                meta=getattr(series, "meta", {}) or {},
                source=source,
                from_fixture=source == FRED_FIXTURE_SOURCE,
            )
        )
    return results


def _fetch_series(
    client: Any,
    series_ids: Sequence[str],
    *,
    observation_start: str | None = None,
) -> list[Any]:
    """Fetch the requested series, honouring the incremental window.

    ``FredClient.fetch_many`` always pulls the complete history, so when the
    client exposes the lower level ``observations``/``series_info`` API the
    series are pulled one by one with the FRED ``observation_start`` filter
    applied.  A client that does not support the filter (a test double, for
    example) falls back to ``fetch_many``.
    """
    observations_api = getattr(client, "observations", None)
    meta_api = getattr(client, "series_info", None)
    if not callable(observations_api) or not callable(meta_api):
        return _normalise_fetched(client, list(client.fetch_many(series_ids)))

    try:
        parameters = inspect.signature(observations_api).parameters
    except (TypeError, ValueError):  # pragma: no cover - builtins only
        parameters = {}
    if "observation_start" not in parameters:
        return _normalise_fetched(client, list(client.fetch_many(series_ids)))

    results: list[Any] = []
    for series_id in series_ids:
        try:
            observations = observations_api(series_id, observation_start=observation_start)
            meta = meta_api(series_id) or {}
        except Exception as exc:  # noqa: BLE001 - one bad series must not stop the run
            LOGGER.warning("[fred] %s failed: %s", series_id, exc)
            continue
        if not observations:
            # Not a fault: a series that publishes less often than the window
            # (quarterly GDP, annual debt) simply has nothing inside it.  The
            # stored observations of that series stay as they are.
            LOGGER.info(
                "[fred] %s has no observation inside the window (it publishes less often)",
                series_id,
            )
            continue
        source = _series_source(client, observations)
        results.append(
            FetchedSeries(
                series_id=series_id,
                observations=list(observations),
                meta=meta,
                source=source,
                from_fixture=source == FRED_FIXTURE_SOURCE,
            )
        )
    return results


def _persist_indicator_meta(db: Database, series_id: str) -> None:
    """Store what a series *is* (tier / category / polarity / source)."""
    entry = INDICATOR_REGISTRY.get(series_id)
    if not entry:
        return
    db.upsert_indicator_meta(
        series_id,
        entry.get("tier", "official"),
        entry.get("category", "unclassified"),
        entry.get("polarity", "neutral"),
        source_url=f"https://fred.stlouisfed.org/series/{series_id}",
        note=entry.get("note") or None,
    )


def sync_macro(
    db: Database,
    settings: Settings,
    *,
    client: FredClient | None = None,
    export: bool = True,
    full_history: bool | None = None,
    observation_start: str | None = None,
) -> SyncReport:
    """Pull the FRED series and persist new prints / revisions.

    The macro layer covers the original macro series *and* the economic
    intelligence series.  Unless ``full_history`` is requested only the last
    ``settings.fred_history_lookback_days`` days of observations are pulled -
    revisions inside that window are still detected, a full audit of the
    complete history needs ``--full-history``.
    """
    report = SyncReport(mode="macro", started_at=_now())
    client = client or FredClient(settings=settings)

    series_ids = list(settings.fred_all_series)
    pull_all = settings.fred_full_history if full_history is None else bool(full_history)
    if observation_start is not None:
        window_start: str | None = observation_start
    elif pull_all:
        window_start = None
    else:
        window_start = (
            datetime.now(timezone.utc).date()
            - timedelta(days=int(settings.fred_history_lookback_days))
        ).isoformat()
    report.notes.append(
        "Full history pull - every observation is re-requested"
        if window_start is None
        else f"Incremental pull from {window_start} (use --full-history for a full audit)"
    )

    started = time.perf_counter()
    try:
        fetched = _fetch_series(client, series_ids, observation_start=window_start)
        status = "ok"
        message = f"pulled {len(fetched)}/{len(series_ids)} series"
        retries = 0
    except Exception as exc:  # noqa: BLE001 - a failing feed must not stop the run
        LOGGER.exception("Macro sync failed")
        fetched, status, message = [], "error", str(exc)
        # The connector exhausted its retry budget before giving up.
        retries = int(settings.http_retries)
    duration_ms = (time.perf_counter() - started) * 1000.0

    for series in fetched:
        result = db.upsert_macro_observations(
            series.series_id,
            series.observations,
            source=series.source,
        )
        report.new_observations += result.new_observations
        report.revised_observations += result.revised_observations
        report.revisions.extend(result.revisions)
        if series.meta:
            try:
                db.upsert_series_meta(series.series_id, series.meta)
            except Exception as exc:  # noqa: BLE001
                LOGGER.warning("Could not store metadata for %s: %s", series.series_id, exc)

        try:
            _persist_indicator_meta(db, series.series_id)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Could not store indicator meta for %s: %s", series.series_id, exc)

        if result.revisions:
            for revision in result.revisions:
                LOGGER.info(
                    "Revision %s %s: %.4f -> %.4f (vintage %s)",
                    revision["series_id"],
                    revision["obs_date"],
                    revision["old_value"],
                    revision["new_value"],
                    revision["vintage_date"],
                )

    missing = [s for s in series_ids if s not in {f.series_id for f in fetched}]
    if missing:
        # A series with nothing inside the window is not a failure: it simply
        # publishes less often than the window (quarterly GDP, annual debt).
        # Its stored observations stay as they are.
        report.notes.append(
            "No observation inside the window (these publish less often): "
            f"{', '.join(missing)}"
        )

    # The registry is persisted for every tracked series, not only for the
    # ones that answered - a series that has not reported yet still has a
    # tier, a category and a polarity.
    for series_id in missing:
        try:
            _persist_indicator_meta(db, series_id)
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Could not store indicator meta for %s: %s", series_id, exc)

    db.log_system_event(
        "fred",
        "sync_macro",
        status,
        message=message,
        duration_ms=duration_ms,
        retry_count=retries,
    )

    if export:
        report.notes.extend(export_curated(db, settings))

    report.finished_at = _now()
    return report


# ---------------------------------------------------------------------------
# Market proxy layer
# ---------------------------------------------------------------------------
def _fetch_market_quotes(client: Any) -> tuple[list[Any], list[str]]:
    """Fetch the market quotes and the proxies that have no value at all.

    A proxy that neither the live feed nor the bundled fixture answers is
    reported, never invented.
    """
    fetch_result = getattr(client, "fetch_result", None)
    if callable(fetch_result):
        result = fetch_result()
        return list(result.quotes), list(result.missing_proxies)
    return list(client.fetch_quotes()), []


def sync_market(
    db: Database,
    settings: Settings,
    *,
    client: MarketClient | None = None,
) -> SyncReport:
    """Refresh the fast market proxies (DXY, UUP, EURUSD, USDJPY, GBPUSD, XAUUSD, 2Y, 10Y)."""
    report = SyncReport(mode="market", started_at=_now())
    client = client or MarketClient(settings=settings)

    started = time.perf_counter()
    try:
        quotes, missing_proxies = _fetch_market_quotes(client)
        status = "ok"
        message = f"{len(quotes)} quotes"
        retries = 0
    except Exception as exc:  # noqa: BLE001 - a failing feed must not stop the run
        LOGGER.exception("Market sync failed")
        quotes, missing_proxies = [], []
        status, message = "error", str(exc)
        retries = int(settings.http_retries)
    duration_ms = (time.perf_counter() - started) * 1000.0

    for quote in quotes:
        MarketClient.with_change(quote)
    db.upsert_market_quotes([q.to_dict() for q in quotes])
    report.notes.append(f"Market quotes refreshed: {len(quotes)}")

    fixture_quotes = [q for q in quotes if bool(getattr(q, "from_fixture", False))]
    if fixture_quotes:
        report.notes.append(
            f"{len(fixture_quotes)} quote(s) came from the bundled fixture, not from a live feed"
        )
    if missing_proxies:
        report.notes.append(
            f"{len(missing_proxies)} market proxies have no value "
            f"(no live quote, no bundled fixture): {', '.join(missing_proxies)}"
        )

    db.log_system_event(
        "market",
        "sync_market",
        status,
        message=message,
        duration_ms=duration_ms,
        retry_count=retries,
    )

    report.finished_at = _now()
    return report


def sync_history(
    db: Database,
    settings: Settings,
    *,
    client: MarketHistoryClient | None = None,
    years: int = 12,
    since: str | None = None,
) -> SyncReport:
    """Refresh the daily history of the market proxies.

    The market sync keeps the *latest* quote of each proxy; this keeps every
    daily close, so the annual and transmission analysis can measure what the
    dollar and gold did.  A routine run asks only for the recent window
    (``since``); a backfill asks for the whole ``years`` window.
    """
    report = SyncReport(mode="history", started_at=_now())
    client = client or MarketHistoryClient(settings=settings)

    started = time.perf_counter()
    try:
        window_start = None
        if since:
            window_start = datetime.fromisoformat(since).date()
        points = client.fetch(years=years, since=window_start)
        status = "ok"
        message = f"{len(points)} daily closes"
        retries = 0
    except Exception as exc:  # noqa: BLE001 - a failing feed must not stop the run
        LOGGER.exception("Market history sync failed")
        points, status, message = [], "error", str(exc)
        retries = int(settings.http_retries)
    duration_ms = (time.perf_counter() - started) * 1000.0

    stored = db.upsert_market_history(points)
    report.notes.append(f"Market history refreshed: {stored} point(s) stored")
    report.new_observations += stored

    db.log_system_event(
        "market",
        "sync_history",
        status,
        message=message,
        duration_ms=duration_ms,
        retry_count=retries,
    )

    report.finished_at = _now()
    return report


# ---------------------------------------------------------------------------
# Calendar layer
# ---------------------------------------------------------------------------
def _is_alertable(
    event: dict[str, Any],
    settings: Settings,
    keywords: Sequence[str],
) -> bool:
    """High impact (or keyword matched) USD release -> send an alert."""
    if (event.get("currency") or "").upper() != settings.currency.upper():
        return False
    impact = (event.get("impact") or "").strip().lower()
    if impact == "high":
        return True
    name = str(event.get("event_name") or "").lower()
    return any(keyword in name for keyword in keywords)


def _webhook_allowed(url: str | None, settings: Settings) -> bool:
    """``True`` when the webhook URL uses an allowed scheme."""
    if not url:
        return False
    scheme = url.split("://", 1)[0].strip().lower() if "://" in url else ""
    allowed = {str(item).strip().lower() for item in settings.webhook_allowed_schemes}
    return bool(scheme) and scheme in allowed


def sync_calendar(
    db: Database,
    settings: Settings,
    *,
    clients: Sequence[Any] | None = None,
    notifier: WebhookNotifier | None = None,
    alert_window_hours: int = 24,
    dry_run: bool = False,
) -> SyncReport:
    """Poll the release calendar and alert on newly printed high impact data."""
    report = SyncReport(mode="calendar", started_at=_now())
    started = time.perf_counter()
    clients = list(clients or [
        ForexFactoryClient(settings=settings),
        InvestingClient(settings=settings),
    ])

    raw_events: list[Any] = []
    failed_providers = 0
    for client in clients:
        try:
            events = client.fetch_events(currencies=[settings.currency])
        except Exception as exc:  # noqa: BLE001 - one provider must not break the run
            failed_providers += 1
            LOGGER.warning("[%s] failed: %s", getattr(client, "name", client), exc)
            continue
        LOGGER.info("[%s] fetched %s USD events", getattr(client, "name", client), len(events))
        raw_events.extend(events)

    if not raw_events:
        report.notes.append("No calendar events returned by any provider.")
        db.log_system_event(
            "calendar",
            "sync_calendar",
            "empty",
            message="no events returned by any provider",
            duration_ms=(time.perf_counter() - started) * 1000.0,
            retry_count=failed_providers,
        )
        report.finished_at = _now()
        return report

    merged = merge_events(raw_events, tolerance_minutes=settings.dedupe_tolerance_minutes)
    payloads = [m.to_dict() for m in merged]
    result = db.upsert_calendar_events(payloads)

    report.inserted_events = len(result.inserted)
    report.updated_events = len(result.updated)

    # 1) events whose actual was empty and is now populated
    candidates: dict[str, dict[str, Any]] = {
        event["event_id"]: event for event in result.newly_released if event.get("event_id")
    }
    # 2) events seen for the very first time that already carry an actual
    #    (covers a provider correcting the release timestamp)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=alert_window_hours)
    for event in result.inserted_with_actual:
        event_id = event.get("event_id")
        if not event_id or event_id in candidates:
            continue
        try:
            stamp = datetime.fromisoformat(str(event["release_time_utc"]).replace("Z", "+00:00"))
        except (KeyError, TypeError, ValueError):
            continue
        if stamp >= cutoff:
            candidates[event_id] = event

    report.newly_released = len(candidates)

    keywords = tuple(k.lower() for k in settings.high_impact_keywords) or DEFAULT_ALERT_KEYWORDS
    notifier = notifier if notifier is not None else WebhookNotifier(settings.webhook_url)

    webhook_blocked = bool(settings.webhook_url) and not _webhook_allowed(
        settings.webhook_url, settings
    )
    if webhook_blocked:
        report.notes.append(
            f"Webhook URL scheme is not in settings.webhook_allowed_schemes "
            f"({settings.webhook_allowed_schemes}) - no alert is sent"
        )

    for event in candidates.values():
        if not _is_alertable(event, settings, keywords):
            continue
        event.setdefault("source", "merged")
        LOGGER.info(
            "New release: %s | actual=%s forecast=%s surprise=%s bias=%s",
            event.get("event_name"),
            event.get("actual"),
            event.get("forecast"),
            event.get("surprise"),
            event.get("polarity_signal"),
        )
        event_id = event.get("event_id")
        if event_id and db.has_webhook_for(event_id):
            # Duplicate prevention: a successful delivery is recorded once.
            report.alerts.append(
                {
                    "event_id": event_id,
                    "event_name": event.get("event_name"),
                    "status": "duplicate-skipped",
                    "channel": None,
                    "http_code": None,
                    "error": None,
                }
            )
            report.notes.append(f"Skipped duplicate alert for {event_id}")
            continue
        if dry_run:
            report.alerts.append({**event, "status": "dry-run"})
            continue
        if webhook_blocked:
            report.alerts.append(
                {
                    "event_id": event_id,
                    "event_name": event.get("event_name"),
                    "status": "blocked-scheme",
                    "channel": None,
                    "http_code": None,
                    "error": "webhook scheme not allowed",
                }
            )
            continue
        result_sent = notifier.send(event)
        report.alerts.append(
            {
                "event_id": event.get("event_id"),
                "event_name": event.get("event_name"),
                "status": result_sent.status,
                "channel": result_sent.channel,
                "http_code": result_sent.http_code,
                "error": result_sent.error,
            }
        )
        if result_sent.ok:
            report.alerts_sent += 1

    db.log_system_event(
        "calendar",
        "sync_calendar",
        "ok",
        message=(
            f"{report.inserted_events} inserted, {report.updated_events} updated, "
            f"{report.newly_released} released, {report.alerts_sent} alerts sent"
        ),
        duration_ms=(time.perf_counter() - started) * 1000.0,
        retry_count=failed_providers,
    )

    report.finished_at = _now()
    return report


# ---------------------------------------------------------------------------
# Curated export
# ---------------------------------------------------------------------------
def export_curated(db: Database, settings: Settings) -> list[str]:
    """Write curated parquet (CSV fallback) snapshots to ``data/curated``."""
    notes: list[str] = []
    settings.curated_dir.mkdir(parents=True, exist_ok=True)

    try:
        import pandas as pd
    except Exception as exc:  # noqa: BLE001
        return [f"pandas unavailable, curated export skipped ({exc})"]

    frames: list[tuple[str, Any]] = []
    macro = pd.read_sql_query("SELECT * FROM macro_series", db.conn)
    frames.append(("macro_series", macro))
    calendar = pd.read_sql_query("SELECT * FROM calendar_events", db.conn)
    frames.append(("calendar_events", calendar))
    quotes = pd.read_sql_query("SELECT * FROM market_quotes", db.conn)
    frames.append(("market_quotes", quotes))

    for name, frame in frames:
        target = settings.curated_dir / f"{name}.parquet"
        try:
            frame.to_parquet(target, index=False)
            notes.append(f"exported {name} -> {target.name} ({len(frame)} rows)")
        except Exception:  # noqa: BLE001 - pyarrow may be missing
            csv_target = settings.curated_dir / f"{name}.csv"
            frame.to_csv(csv_target, index=False)
            notes.append(f"exported {name} -> {csv_target.name} ({len(frame)} rows)")
    return notes


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sync_hub",
        description="Synchronise the Economist Hub (FRED macro series + live release calendar).",
    )
    parser.add_argument(
        "--mode",
        choices=["macro", "calendar", "market", "history", "all"],
        default="calendar",
        help="What to synchronise (default: calendar).",
    )
    parser.add_argument(
        "--history-years",
        type=int,
        default=12,
        help=(
            "How many years of daily market history to pull in --mode history "
            "(the routine refresh asks only for the recent window)."
        ),
    )
    parser.add_argument(
        "--history-since",
        default=None,
        help="ISO date: only pull market history from this date on.",
    )
    parser.add_argument("--db", default=None, help="Path to the SQLite database.")
    parser.add_argument(
        "--offline",
        "--fixtures",
        dest="offline",
        action="store_true",
        help="Use the bundled fixtures only - never touch the network.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Detect releases but never send a webhook.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=0,
        help="Poll interval in seconds (0 = run once and exit).",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=0,
        help="Number of poll iterations (0 = run forever).",
    )
    parser.add_argument(
        "--webhook-url",
        default=None,
        help="Override WEBHOOK_URL for this run.",
    )
    parser.add_argument(
        "--alert-window-hours",
        type=int,
        default=24,
        help="Alert window for events seen for the first time (hours).",
    )
    parser.add_argument(
        "--export-parquet",
        dest="export_parquet",
        action="store_true",
        default=None,
        help="Write curated parquet snapshots.",
    )
    parser.add_argument(
        "--no-export-parquet",
        dest="export_parquet",
        action="store_false",
        help="Skip the curated parquet export.",
    )
    parser.add_argument("--lookback-days", type=int, default=None)
    parser.add_argument(
        "--fred-lookback-days",
        type=int,
        default=None,
        help=(
            "How many days of FRED history a --mode macro run re-requests.  A "
            "short window (30 days) is the fast refresh: it is small, it "
            "finds every new print and every revision of the recent past, and "
            "it is what the scheduled refresh uses.  Omit it to use the "
            "configured window (FRED_HISTORY_LOOKBACK_DAYS)."
        ),
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help=(
            "The scheduled refresh: pull the macro series on the short window "
            "(FRED_FAST_LOOKBACK_DAYS, 30 days by default) instead of the "
            "configured one.  It finds every new print and every recent "
            "revision at a fraction of the traffic."
        ),
    )
    parser.add_argument(
        "--full-history",
        dest="full_history",
        action="store_true",
        default=None,
        help="Pull the complete FRED history (needed for a full revision audit).",
    )
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--log-file", default=None)
    return parser


def setup_logging(verbose: bool, log_file: str | None = None) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        handlers=handlers,
        force=True,
    )
    # A verbose run prints the whole request URL, and the FRED key travels in
    # it as a query parameter: keep it out of the console and the log file.
    install_credential_filter()


def _apply_overrides(settings: Settings, args: argparse.Namespace) -> Settings:
    from dataclasses import replace

    changes: dict[str, Any] = {}
    if args.db:
        changes["db_path"] = Path(args.db).resolve()
    if args.offline:
        changes["offline"] = True
    if args.webhook_url:
        changes["webhook_url"] = args.webhook_url
    if args.lookback_days is not None:
        changes["sync_lookback_days"] = args.lookback_days
    if args.fred_lookback_days is not None:
        changes["fred_history_lookback_days"] = args.fred_lookback_days
    elif args.fast:
        changes["fred_history_lookback_days"] = settings.fred_fast_lookback_days
    if args.full_history:
        changes["fred_full_history"] = True
    if args.export_parquet is not None:
        changes["export_parquet"] = args.export_parquet
    return replace(settings, **changes) if changes else settings


def _run_once(
    db: Database,
    settings: Settings,
    args: argparse.Namespace,
    mode: str,
) -> list[SyncReport]:
    reports: list[SyncReport] = []
    notifier = WebhookNotifier(
        settings.webhook_url, timeout=settings.webhook_timeout, db=db
    )

    if mode in {"macro", "all"}:
        # The curated export is performed once at the end of the run so the
        # snapshot contains calendar and market data as well.
        reports.append(sync_macro(db, settings, export=False))
    if mode in {"market", "all"}:
        reports.append(sync_market(db, settings))
    if mode == "history":
        reports.append(
            sync_history(
                db,
                settings,
                years=args.history_years,
                since=args.history_since,
            )
        )
    if mode in {"calendar", "all"}:
        reports.append(
            sync_calendar(
                db,
                settings,
                notifier=notifier,
                alert_window_hours=args.alert_window_hours,
                dry_run=args.dry_run,
            )
        )
    return reports


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose, args.log_file)

    settings = _apply_overrides(get_settings(), args)
    settings.ensure_dirs()

    db = Database(settings.db_path)
    db.init_schema()
    applied = apply_migrations(db)
    if applied:
        LOGGER.info("Applied migrations: %s", ", ".join(applied))

    modes = ["macro", "market", "calendar"] if args.mode == "all" else [args.mode]
    iterations = args.iterations if args.interval > 0 else 1
    iteration = 0

    try:
        while True:
            iteration += 1
            LOGGER.info(
                "=== sync start | mode=%s | iteration %s | offline=%s | db=%s ===",
                args.mode,
                iteration,
                settings.offline,
                settings.db_path,
            )
            run_id = db.start_sync_run(args.mode)
            all_reports: list[SyncReport] = []
            try:
                for mode in modes:
                    all_reports.extend(_run_once(db, settings, args, mode))
            except Exception as exc:  # noqa: BLE001 - keep the loop alive
                LOGGER.exception("Sync failed: %s", exc)
                db.finish_sync_run(run_id, "error", {"error": str(exc)})
                if args.interval <= 0:
                    return 1
            else:
                summary = {
                    "new_observations": sum(r.new_observations for r in all_reports),
                    "revised_observations": sum(r.revised_observations for r in all_reports),
                    "inserted_events": sum(r.inserted_events for r in all_reports),
                    "updated_events": sum(r.updated_events for r in all_reports),
                    "newly_released": sum(r.newly_released for r in all_reports),
                    "alerts_sent": sum(r.alerts_sent for r in all_reports),
                    "reports": [r.to_dict() for r in all_reports],
                }
                if settings.export_parquet:
                    summary["export"] = export_curated(db, settings)
                db.finish_sync_run(run_id, "ok", summary)
                LOGGER.info("Sync summary: %s", json.dumps(summary, default=str)[:2000])

            if args.interval <= 0 or (args.iterations and iteration >= args.iterations):
                break
            time.sleep(args.interval)

        try:
            regime = compute_regime(db, settings)
            LOGGER.info("USD regime: %s", regime.summary())
            # Persist the scorecard so the regime history (and the transition
            # detection of the next run) has a baseline to compare against.
            db.record_regime(regime.to_dict())
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Regime computation failed: %s", exc)

        # The economic assessment is stored so the health-score history and
        # the "previous score" comparison have a baseline.  It is regenerated
        # when the macro layer actually changed - a run that moved nothing
        # must not add a duplicate row.
        macro_changed = any(
            report.new_observations or report.revised_observations
            for report in all_reports
            if report.mode == "macro"
        )
        try:
            from analytics.economic_condition import run_assessment  # noqa: PLC0415

            has_history = bool(db.economic_assessment_history(limit=1))
            assessment = run_assessment(
                db, settings, persist=(macro_changed or not has_history)
            )
            LOGGER.info(
                "Economic condition: %s (%.1f/100, %s)",
                assessment.condition,
                assessment.health_score,
                assessment.direction,
            )
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("Economic assessment failed: %s", exc)
    finally:
        db.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
