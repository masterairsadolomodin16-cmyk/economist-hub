"""Verify economic indicator identifiers against the official FRED catalog.

Every candidate series id is looked up on https://api.stlouisfed.org/fred/series
and the title, units, frequency, seasonal adjustment and observation window are
reported.  Ids that do not resolve are reported as INVALID so they are never
silently substituted with a different series.

Usage::

    python scripts/verify_series.py
    python scripts/verify_series.py --series CPILFESL,PSAVERT
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402
from connectors.fred_client import FredClient  # noqa: E402

#: Candidate series for the Phase-2 economic intelligence modules.
CANDIDATES = [
    # already tracked
    "M2SL", "FEDFUNDS", "DFF", "UNRATE", "CPIAUCSL", "PCEPILFE", "PCEC96",
    "GDPC1", "GCEC1", "NETEXC", "RBUSBIS", "DTWEXBGS", "DGS2", "DGS10",
    # new - inflation
    "CPILFESL", "PCEPI", "PPIACO",
    # new - consumer
    "PSAVERT", "UMCSENT", "RSXFS",
    # new - business
    "ISRATIO", "NAPMN", "INDPRO", "TCU", "DGORDER", "AMTMNO",
    # new - fiscal & trade
    "BOPGSTB", "FYFSGDA188S", "GFDEBTN",
    # new - rates, curve, financial stability
    "T10Y2Y", "T10YIE", "DFII10", "NFCI", "STLFSI4", "BAMLH0A0HYM2", "DPRIME",
    # new - activity
    "A191RL1Q225SBEA",
]


def verify(series_ids: list[str]) -> list[dict]:
    client = FredClient()
    if not client.configured:
        print("FRED_API_KEY is not configured - cannot verify against the catalog")
        return []

    rows: list[dict] = []
    for series_id in series_ids:
        meta = client.series_info(series_id)
        if not meta:
            rows.append({"series_id": series_id, "status": "INVALID"})
            continue
        rows.append(
            {
                "series_id": series_id,
                "status": "OK",
                "title": meta.get("title"),
                "units": meta.get("units"),
                "units_short": meta.get("units_short"),
                "frequency": meta.get("frequency"),
                "seasonal_adjustment": meta.get("seasonal_adjustment"),
                "observation_start": meta.get("observation_start"),
                "observation_end": meta.get("observation_end"),
                "last_updated": meta.get("last_updated"),
            }
        )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--series", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    series_ids = (
        [s.strip() for s in args.series.split(",") if s.strip()]
        if args.series
        else CANDIDATES
    )
    rows = verify(series_ids)

    if args.json:
        print(json.dumps(rows, indent=1))
        return 0

    print(f"{'SERIES':<20} {'STATUS':<8} TITLE")
    print("-" * 100)
    for row in rows:
        if row["status"] == "OK":
            print(
                f"{row['series_id']:<20} {row['status']:<8} {row['title']} "
                f"[{row['units_short'] or row['units']}, {row['frequency']}, "
                f"{row['seasonal_adjustment']}] {row['observation_start']} -> {row['observation_end']}"
            )
        else:
            print(f"{row['series_id']:<20} {row['status']:<8} NOT FOUND IN THE FRED CATALOG")

    invalid = [r["series_id"] for r in rows if r["status"] != "OK"]
    print()
    print(f"verified: {len(rows) - len(invalid)}   invalid: {len(invalid)}")
    if invalid:
        print("invalid ids (never substitute these):", ", ".join(invalid))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
