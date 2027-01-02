"""Market proxy layer: DXY, UUP, EURUSD, USDJPY, GBPUSD, XAUUSD, 2Y and 10Y
Treasury yields.

The market layer runs on a faster cadence than the macro layer because FX and
rates are the transmission channel for every macro surprise.

Provider order: Yahoo Finance chart API -> Stooq CSV -> bundled fixture.
Every proxy degrades on its own: a symbol that no provider answers is simply
skipped, and the bundled fixture is used when no provider answered at all.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from config import Settings, get_settings
from connectors.base import HttpClient, load_json_file

LOGGER = logging.getLogger(__name__)

YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
STOOQ_CSV = "https://stooq.com/q/l/?s={symbol}&f=sd2t2ohlcv&h&e=csv"

#: The label of a quote that came from the bundled offline fixture.  It says
#: so out loud, because the fixture rows are a recorded snapshot and not a
#: live price.
FIXTURE_SOURCE = "yahoo-fixture"

#: Stooq symbol per proxy (used only as a secondary provider).
STOOQ_SYMBOLS = {
    "DXY": "dx.f",
    "UUP": "uup.us",
    "EURUSD": "eurusd",
    "UST2Y": "ust2y",
    "UST10Y": "^tnx",
    "USDJPY": "usdjpy",
    "GBPUSD": "gbpusd",
    "XAUUSD": "xauusd",
}


@dataclass
class MarketQuote:
    """A single market observation."""

    symbol: str
    name: str
    proxy_for: str
    value: float | None = None
    prev_close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    as_of: str | None = None
    source: str = "yahoo"
    #: True when the quote was served from the bundled fixture.
    from_fixture: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "proxy_for": self.proxy_for,
            "value": self.value,
            "prev_close": self.prev_close,
            "change": self.change,
            "change_pct": self.change_pct,
            "as_of": self.as_of,
            "source": self.source,
            "from_fixture": self.from_fixture,
        }


@dataclass
class MarketFetchResult:
    """The outcome of one market refresh.

    ``quotes`` are the quotes that were found.  ``missing_proxies`` names the
    proxies that neither the live feed nor the bundled fixture answered: they
    have no value, and the gap is reported rather than filled with an
    invented number.
    """

    quotes: list[MarketQuote] = field(default_factory=list)
    missing_proxies: list[str] = field(default_factory=list)
    from_fixture: bool = False

    @property
    def missing_count(self) -> int:
        return len(self.missing_proxies)


class MarketClient:
    """Fetches the fast-cadence market proxies."""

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
            timeout=min(self.settings.http_timeout, 20.0),
            retries=self.settings.http_retries,
            user_agent=self.settings.user_agent,
        )

    # ------------------------------------------------------------------
    def fetch_quotes(self) -> list[MarketQuote]:
        """Fetch every proxy, falling back provider by provider."""
        return self.fetch_result().quotes

    def fetch_result(self) -> MarketFetchResult:
        """Fetch every proxy and report what is missing.

        The bundled fixture is only used when no provider answered at all;
        the quotes it serves are labelled as a fixture, and a proxy the
        fixture does not cover is reported as missing instead of being
        filled with an invented value.
        """
        if self.offline:
            LOGGER.info("[market] offline mode - using the bundled fixtures")
            quotes = self._load_fixture()
            return MarketFetchResult(
                quotes=quotes,
                missing_proxies=self._missing_proxies(quotes),
                from_fixture=True,
            )

        quotes: list[MarketQuote] = []
        wanted = self._targets()

        for proxy_for, symbol, name, invert in wanted:
            quote = self._fetch_symbol(symbol, name, proxy_for, invert=invert)
            if quote is None:
                LOGGER.warning("[market] no quote for %s (%s)", proxy_for, symbol)
                continue
            quotes.append(quote)

        from_fixture = False
        if not quotes:
            quotes = self._load_fixture()
            from_fixture = True
        return MarketFetchResult(
            quotes=quotes,
            missing_proxies=self._missing_proxies(quotes),
            from_fixture=from_fixture,
        )

    def _missing_proxies(self, quotes: list[MarketQuote]) -> list[str]:
        """The proxies that have no quote at all.

        A proxy that neither the live feed nor the bundled fixture answers
        has no value.  It is named here so the caller can report the gap.
        """
        covered = {quote.proxy_for for quote in quotes if quote.proxy_for}
        return [proxy for proxy, _symbol, _name, _invert in self._targets() if proxy not in covered]

    # ------------------------------------------------------------------
    def _targets(self) -> list[tuple[str, str, str, bool]]:
        """``(proxy_for, symbol, display name, invert)`` for each market proxy."""
        return [
            ("DXY", self.settings.dxy_symbol, "US Dollar Index (DXY)", False),
            ("UUP", self.settings.uup_symbol, "Invesco DB US Dollar Index (UUP)", False),
            (
                "EURUSD",
                self.settings.eurusd_symbol,
                "EUR/USD (inverse USD)",
                True,
            ),
            ("USDJPY", self.settings.usdjpy_symbol, "USD/JPY", False),
            ("GBPUSD", self.settings.gbpusd_symbol, "GBP/USD (inverse USD)", True),
            ("XAUUSD", self.settings.xauusd_symbol, "Gold (XAU/USD)", False),
            ("UST2Y", self.settings.ust2y_symbol, "US 2Y Treasury yield", False),
            ("UST10Y", self.settings.ust10y_symbol, "US 10Y Treasury yield", False),
        ]

    # ------------------------------------------------------------------
    def _fetch_symbol(
        self, symbol: str, name: str, proxy_for: str, *, invert: bool = False
    ) -> MarketQuote | None:
        if self.offline:
            return None
        quote = self._from_yahoo(symbol, name, proxy_for, invert=invert)
        if quote is not None:
            return quote
        quote = self._from_stooq(symbol, name, proxy_for, invert=invert)
        return quote

    # ------------------------------------------------------------------
    def _from_yahoo(
        self, symbol: str, name: str, proxy_for: str, *, invert: bool = False
    ) -> MarketQuote | None:
        url = YAHOO_CHART.format(symbol=symbol)
        payload = self.http.get_json(url, params={"interval": "1d", "range": "5d"})
        if not isinstance(payload, dict):
            return None
        chart = payload.get("chart") or {}
        results = chart.get("result") or []
        if not results:
            return None
        meta = results[0].get("meta") or {}
        value = meta.get("regularMarketPrice")
        if value is None:
            return None
        prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
        as_of = meta.get("regularMarketTime")
        as_of_iso = (
            datetime.fromtimestamp(float(as_of), tz=timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
            if as_of
            else None
        )
        display_name = meta.get("shortName") or meta.get("longName") or name
        return MarketQuote(
            symbol=symbol,
            name=display_name,
            proxy_for=proxy_for,
            value=float(value),
            prev_close=float(prev_close) if prev_close is not None else None,
            as_of=as_of_iso,
            source="yahoo",
        )

    # ------------------------------------------------------------------
    def _from_stooq(
        self, symbol: str, name: str, proxy_for: str, *, invert: bool = False
    ) -> MarketQuote | None:
        stooq_symbol = STOOQ_SYMBOLS.get(proxy_for, symbol.lower())
        text = self.http.get_text(STOOQ_CSV.format(symbol=stooq_symbol))
        if not text:
            return None
        lines = [line for line in text.strip().splitlines() if line.strip()]
        if len(lines) < 2:
            return None
        header = [h.strip() for h in lines[0].split(",")]
        values = lines[-1].split(",")
        row = dict(zip(header, values))
        raw_close = row.get("Close")
        if not raw_close or raw_close.lower() == "n/d":
            return None
        try:
            close = float(raw_close)
        except ValueError:
            return None
        prev_close = None
        try:
            prev_close = float(row.get("Open"))
        except (TypeError, ValueError):
            prev_close = None
        as_of = row.get("Date") or row.get("DateTime")
        return MarketQuote(
            symbol=stooq_symbol,
            name=name,
            proxy_for=proxy_for,
            value=close,
            prev_close=prev_close,
            as_of=as_of,
            source="stooq",
        )

    # ------------------------------------------------------------------
    def _load_fixture(self) -> list[MarketQuote]:
        payload = load_json_file(self.settings.fixtures_dir / "market" / "quotes.json")
        if not isinstance(payload, dict):
            return []
        quotes: list[MarketQuote] = []
        for item in payload.get("quotes", []) or []:
            quotes.append(
                MarketQuote(
                    symbol=item.get("symbol", ""),
                    name=item.get("name", ""),
                    proxy_for=item.get("proxy_for", ""),
                    value=item.get("value"),
                    prev_close=item.get("prev_close"),
                    change=item.get("change"),
                    change_pct=item.get("change_pct"),
                    as_of=item.get("as_of"),
                    # The bundled rows are a recorded snapshot, not a live
                    # quote: they say so in their own source label.
                    source=FIXTURE_SOURCE,
                    from_fixture=True,
                )
            )
        return quotes

    # ------------------------------------------------------------------
    @staticmethod
    def with_change(quote: MarketQuote) -> MarketQuote:
        """Fill in the change/change_pct fields from prev_close."""
        if quote.value is not None and quote.prev_close is not None:
            quote.change = quote.value - quote.prev_close
            if quote.prev_close:
                quote.change_pct = quote.change / quote.prev_close * 100.0
        return quote
