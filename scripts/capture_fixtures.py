"""Capture offline fixtures from the live sources.

The repository ships JSON fixtures so the whole hub (surprise engine, regime
engine, dashboard, tests) can be exercised without any API key.  Run this
script whenever you want to refresh them::

    python scripts/capture_fixtures.py --fred --market
    python scripts/capture_fixtures.py --calendar
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402
from connectors.calendar import ForexFactoryClient, InvestingClient  # noqa: E402
from connectors.fred_client import FredClient  # noqa: E402
from connectors.market_client import MarketClient  # noqa: E402

#: How many observations to keep per series (keeps the repo small).
KEEP_OBSERVATIONS = {
    "DGS2": 120,
    "DGS10": 120,
    "DFF": 120,
    "FEDFUNDS": 120,
    # Weekly series need a longer window: the financial stability dimension
    # reads the high-yield spread and the claims series over a 52 week path.
    "ICSA": 260,
    "BAMLH0A0HYM2": 260,
    "STLFSI4": 260,
    "NFCI": 260,
    "T10Y2Y": 260,
    "DFII10": 260,
    "T10YIE": 260,
}
DEFAULT_KEEP = 90


def capture_fred(settings, series_ids=None) -> list[Path]:
    client = FredClient(settings=settings)
    out_dir = settings.fixtures_dir / "fred"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    for series_id in series_ids or settings.fred_all_series:
        payload = client.http.get_json(
            f"{client.base_url}/series/observations",
            params={
                "series_id": series_id,
                "api_key": client.api_key,
                "file_type": "json",
                "sort_order": "asc",
            },
        )
        if not isinstance(payload, dict):
            print(f"  ! {series_id}: no payload")
            continue
        keep = KEEP_OBSERVATIONS.get(series_id, DEFAULT_KEEP)
        observations = payload.get("observations", [])[-keep:]
        document = {
            "realtime_start": payload.get("realtime_start"),
            "realtime_end": payload.get("realtime_end"),
            "observations": [
                {"date": obs.get("date"), "value": obs.get("value")} for obs in observations
            ],
        }
        target = out_dir / f"{series_id}.json"
        target.write_text(json.dumps(document, indent=1), encoding="utf-8")
        written.append(target)
        print(f"  ✓ {series_id}: {len(observations)} observations -> {target.name}")
    return written


def capture_market(settings) -> list[Path]:
    client = MarketClient(settings=settings)
    quotes = client.fetch_quotes()
    for quote in quotes:
        MarketClient.with_change(quote)
    payload = {"quotes": [q.to_dict() for q in quotes]}
    out_dir = settings.fixtures_dir / "market"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "quotes.json"
    target.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"  ✓ {len(quotes)} quotes -> {target.name}")
    return [target]


def capture_calendar(settings) -> list[Path]:
    out_dir = settings.fixtures_dir / "calendar"
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    ff = ForexFactoryClient(settings=settings)
    payload = ff.http.get_json(settings.ff_feed_urls[0])
    if isinstance(payload, list):
        target = out_dir / "forexfactory_week.json"
        target.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        written.append(target)
        print(f"  ✓ forexfactory: {len(payload)} events")

    investing = InvestingClient(settings=settings)
    if settings.investing_api_url:
        data = investing.http.get_json(settings.investing_api_url)
        if data:
            target = out_dir / "investing_week.json"
            target.write_text(json.dumps(data, indent=1), encoding="utf-8")
            written.append(target)
            print(f"  ✓ investing: {len(data)} events")
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture offline fixtures.")
    parser.add_argument("--fred", action="store_true")
    parser.add_argument("--market", action="store_true")
    parser.add_argument("--calendar", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    settings.ensure_dirs()
    do_all = args.all or not (args.fred or args.market or args.calendar)

    if args.fred or do_all:
        print("FRED:")
        capture_fred(settings)
    if args.market or do_all:
        print("Market:")
        capture_market(settings)
    if args.calendar or do_all:
        print("Calendar:")
        capture_calendar(settings)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
