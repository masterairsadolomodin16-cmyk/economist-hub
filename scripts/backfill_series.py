"""Backfill one or more FRED series into the hub database.

The daily sync (``pipelines/sync_hub.py``) refreshes the series the hub
already tracks.  When a *new* series is added to ``config.ECONOMIC_SERIES``
the hub needs its whole history before the trailing-window readings - the
z-scores, the regime lookback, the charts - have anything to work with, and
an incremental pull would only ever leave the last few observations behind.

This script pulls the named series through the ordinary FRED connector and
persists them with the ordinary database writer, so a backfilled series is
indistinguishable from a synced one: same observations, same vintage
handling, same indicator metadata.

Usage::

    python scripts/backfill_series.py --series PAYEMS
    python scripts/backfill_series.py --series PAYEMS,ICSA --window 365
    python scripts/backfill_series.py --series PAYEMS --offline
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402
from db.database import Database  # noqa: E402
from connectors.fred_client import FredClient  # noqa: E402
from pipelines.sync_hub import _persist_indicator_meta  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="backfill_series",
        description="Pull the full history of one or more FRED series into the hub.",
    )
    parser.add_argument(
        "--series",
        required=True,
        help="Comma separated FRED series ids (e.g. PAYEMS).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="Path to the SQLite database (default: the configured one).",
    )
    parser.add_argument(
        "--window",
        type=int,
        default=None,
        help=(
            "Only pull the last N days of observations.  Omit it to pull the "
            "complete history, which is what a newly tracked series needs."
        ),
    )
    parser.add_argument(
        "--offline",
        "--fixtures",
        dest="offline",
        action="store_true",
        help="Use the bundled fixtures only - never touch the network.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    db_path = Path(args.db) if args.db else settings.db_path
    series_ids = [item.strip().upper() for item in args.series.split(",") if item.strip()]
    if not series_ids:
        print("no series requested")
        return 2

    observation_start = None
    if args.window is not None:
        observation_start = (
            date.today() - timedelta(days=int(args.window))
        ).isoformat()

    client = FredClient(settings=settings, offline=True) if args.offline else FredClient(settings=settings)
    if not client.configured and not args.offline:
        print("FRED_API_KEY is not configured - cannot backfill from the network")
        return 2

    db = Database(db_path)
    db.init_schema()

    failures = 0
    for series_id in series_ids:
        fetched = client.fetch_series(
            series_id,
            observation_start=observation_start,
            with_meta=True,
        )
        if not fetched or not fetched.observations:
            print(f"{series_id:<16} FAILED  no observations returned")
            failures += 1
            continue

        result = db.upsert_macro_observations(
            series_id,
            fetched.observations,
            source=fetched.source,
        )
        if fetched.meta:
            db.upsert_series_meta(series_id, fetched.meta)
        _persist_indicator_meta(db, series_id)

        dates = [obs["obs_date"] for obs in fetched.observations if obs.get("obs_date")]
        print(
            f"{series_id:<16} ok      {len(fetched.observations):>5} observations "
            f"({min(dates)} -> {max(dates)}) "
            f"+{result.new_observations} new, {result.revised_observations} revised"
        )

    db.close()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
