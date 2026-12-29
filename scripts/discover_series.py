"""Discover authoritative FRED series ids through the official catalog search.

Rather than guessing an id, this queries ``fred/series/search`` so the ids that
enter the platform are the ones the catalog actually publishes.

Usage::

    python scripts/discover_series.py "ISM Manufacturing PMI" "ISM Services PMI"
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402
from connectors.base import HttpClient  # noqa: E402

DEFAULT_QUERIES = [
    "ISM Manufacturing PMI",
    "ISM Services PMI",
    "ISM Report on Business",
    "Federal surplus or deficit",
    "Consumer credit outstanding",
    "Credit card delinquency rate",
    "Household debt service payments",
    "Personal income",
    "Weekly initial claims",
    "Consumer price index core",
]


def search(client: HttpClient, query: str, limit: int = 6) -> list[dict]:
    payload = client.get_json(
        f"{get_settings().fred_base_url}/series/search",
        params={
            "search_text": query,
            "api_key": get_settings().fred_api_key,
            "file_type": "json",
            "limit": limit,
        },
    )
    if not isinstance(payload, dict):
        return []
    return payload.get("seriess") or []


def main() -> int:
    queries = sys.argv[1:] or DEFAULT_QUERIES
    settings = get_settings()
    client = HttpClient(timeout=settings.http_timeout, retries=settings.http_retries)
    if not settings.fred_api_key:
        print("FRED_API_KEY is not configured")
        return 1

    for query in queries:
        print(f"\n=== {query} ===")
        for row in search(client, query):
            print(
                f"  {row.get('id'):<22} {row.get('title')}\n"
                f"  {'':<22} [{row.get('units_short') or row.get('units')}, "
                f"{row.get('frequency')}] {row.get('observation_start')} -> {row.get('observation_end')}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
