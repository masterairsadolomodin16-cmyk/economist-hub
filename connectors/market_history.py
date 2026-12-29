"""The daily history of the market proxies.

`connectors/market_client.py` fetches the **latest** quote of each proxy -
what the terminal reads for a live reading.  It answers "where is the dollar
now", and nothing else: each sync overwrites the previous quote, so the
history of the dollar and of gold is not in the store.

This connector fetches the **daily close** of each proxy instead and keeps it,
so the annual and transmission analysis can measure what the dollar and gold
actually did over 2018-2026.

Two providers are used, in the same order as the quote client: Yahoo Finance
first, Stooq second.  Both are public price feeds and neither is an official
statistic, which the analysis discloses.
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from connectors.base import HttpClient
from config import Settings, get_settings

LOGGER = logging.getLogger(__name__)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
STOOQ_CSV = "https://stooq.com/q/d/l/?s={symbol}&i=d"

#: Stooq symbol per proxy (used only as the secondary provider).
STOOQ_SYMBOLS = {
    "DXY": "dx.f",
    "XAUUSD": "xauusd",
    "EURUSD": "eurusd",
    "GBPUSD": "gbpusd",
    "USDJPY": "usdjpy",
    "UST2Y": "ust2y",
    "UST10Y": "ust10y",
}

#: How far back the history reaches by default.
DEFAULT_YEARS = 12


class MarketHistoryClient:
    """Fetches the daily history of the market proxies."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http: HttpClient | None = None,
        offline: bool | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.offline = self.settings.offline if offline is None else offline
        self.http = http or HttpClient(
            timeout=self.settings.http_timeout,
            retries=self.settings.http_retries,
            user_agent=self.settings.user_agent,
        )

    # ------------------------------------------------------------------
    def targets(self) -> list[tuple[str, str]]:
        """``(proxy_for, symbol)`` for each proxy whose history is kept."""
        return [
            ("DXY", self.settings.dxy_symbol),
            ("XAUUSD", self.settings.xauusd_symbol),
        ]

    # ------------------------------------------------------------------
    def fetch(
        self,
        *,
        years: int = DEFAULT_YEARS,
        since: date | None = None,
        until: date | None = None,
    ) -> list[dict[str, Any]]:
        """The daily closes for every proxy, oldest first.

        ``since`` overrides the ``years`` window, which is what makes the
        routine refresh cheap: a daily run only asks for the last few weeks.
        """
        end = until or date.today()
        start = since or (end - timedelta(days=365 * years))
        points: list[dict[str, Any]] = []
        for proxy_for, symbol in self.targets():
            series = self._from_yahoo(symbol, proxy_for, start, end)
            if not series:
                series = self._from_stooq(symbol, proxy_for, start)
            if not series:
                LOGGER.warning("[market-history] no history for %s", proxy_for)
                continue
            points.extend(series)
        return points

    # ------------------------------------------------------------------
    def _from_yahoo(
        self, symbol: str, proxy_for: str, start: date, end: date
    ) -> list[dict[str, Any]]:
        """Daily closes from the Yahoo chart endpoint."""
        url = YAHOO_CHART.format(symbol=symbol)
        payload = self.http.get_json(
            url,
            params={
                "interval": "1d",
                "period1": int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp()),
                "period2": int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()) + 86400,
            },
        )
        if not isinstance(payload, dict):
            return []
        results = payload.get("chart", {}).get("result") or []
        if not results:
            return []
        result = results[0]
        stamps = result.get("timestamp") or []
        closes = ((result.get("indicators", {}).get("quote") or [{}])[0]).get("close") or []
        points: list[dict[str, Any]] = []
        for stamp, close in zip(stamps, closes):
            if close is None:
                continue
            try:
                obs_date = datetime.fromtimestamp(stamp, tz=timezone.utc).date().isoformat()
                value = float(close)
            except (TypeError, ValueError, OSError):
                continue
            points.append(
                {
                    "symbol": symbol,
                    "proxy_for": proxy_for,
                    "obs_date": obs_date,
                    "value": value,
                    "source": "yahoo",
                }
            )
        return points

    # ------------------------------------------------------------------
    def _from_stooq(
        self, symbol: str, proxy_for: str, start: date
    ) -> list[dict[str, Any]]:
        """Daily closes from Stooq's CSV download."""
        stooq_symbol = STOOQ_SYMBOLS.get(proxy_for, symbol.lower())
        text = self.http.get_text(STOOQ_CSV.format(symbol=stooq_symbol))
        if not text:
            return []
        points: list[dict[str, Any]] = []
        try:
            reader = csv.DictReader(io.StringIO(text))
            for row in reader:
                raw_date = (row.get("Date") or "").strip()
                raw_close = (row.get("Close") or "").strip()
                if not raw_date or raw_close in ("", "N/D"):
                    continue
                try:
                    obs_date = date.fromisoformat(raw_date).isoformat()
                    value = float(raw_close)
                except ValueError:
                    continue
                if obs_date < start.isoformat():
                    continue
                points.append(
                    {
                        "symbol": stooq_symbol,
                        "proxy_for": proxy_for,
                        "obs_date": obs_date,
                        "value": value,
                        "source": "stooq",
                    }
                )
        except csv.Error:
            return []
        return points
