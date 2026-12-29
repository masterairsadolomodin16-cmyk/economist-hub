"""Inspect the live Economist Hub state.

Usage::

    python scripts/inspect_state.py

Prints the database tables, row counts, per-series coverage, the last sync runs
and the current data-quality picture.  Used by the Phase-2 validation pass and
by the final acceptance report.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402


def main() -> int:
    settings = get_settings()
    db_path = Path(sys.argv[1]) if len(sys.argv) > 1 else settings.db_path
    if not db_path.exists():
        print(f"no database at {db_path}")
        return 1

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    tables = [
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
    ]
    print("TABLES:", ", ".join(tables))
    print()

    for table in tables:
        try:
            count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            print(f"{table}: {count} rows")
        except sqlite3.Error as exc:  # pragma: no cover
            print(f"{table}: {exc}")

    print()
    print("--- macro_series coverage ---")
    for row in conn.execute(
        "SELECT series_id, COUNT(*) n, MIN(obs_date) first_obs, MAX(obs_date) last_obs, "
        "COUNT(DISTINCT vintage_date) vintages FROM macro_series "
        "GROUP BY series_id ORDER BY series_id"
    ):
        print(
            f"  {row['series_id']:<12} n={row['n']:<6} {row['first_obs']} -> {row['last_obs']}"
            f"  vintages={row['vintages']}"
        )

    print()
    print("--- revisions stored (same obs_date, >1 vintage) ---")
    revisions = conn.execute(
        "SELECT series_id, COUNT(*) n FROM macro_series GROUP BY series_id, obs_date "
        "HAVING COUNT(*) > 1"
    ).fetchall()
    print(f"  observations with multiple vintages: {len(revisions)}")

    print()
    print("--- series_meta ---")
    for row in conn.execute("SELECT series_id, title, units, frequency FROM series_meta"):
        print(f"  {row['series_id']:<12} {row['title']} | {row['units']} | {row['frequency']}")

    print()
    print("--- calendar_events by status/impact ---")
    for row in conn.execute(
        "SELECT status, impact, COUNT(*) n FROM calendar_events GROUP BY status, impact"
    ):
        print(f"  {row['status']:<9} {str(row['impact']):<8} {row['n']}")

    print()
    print("--- market_quotes ---")
    for row in conn.execute(
        "SELECT proxy_for, symbol, value, prev_close, as_of, source FROM market_quotes"
    ):
        print(f"  {row['proxy_for']:<8} {row['symbol']:<12} {row['value']} src={row['source']}")

    print()
    print("--- last sync runs ---")
    for row in conn.execute(
        "SELECT mode, started_at, finished_at, status, new_observations, revised_observations, "
        "inserted_events, newly_released, alerts_sent FROM sync_runs ORDER BY run_id DESC LIMIT 8"
    ):
        print(
            f"  {row['mode']:<9} {row['started_at']} {row['status']:<8} "
            f"new={row['new_observations']} rev={row['revised_observations']} "
            f"ins={row['inserted_events']} rel={row['newly_released']} alerts={row['alerts_sent']}"
        )

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
