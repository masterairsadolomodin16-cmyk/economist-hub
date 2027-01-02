"""The XM Top 10 scanner: data in, ranked signals out.

XM lists 1,666 symbols.  A trader does not want 1,666 charts - they want the
handful of instruments that are liquid, cheap to trade and currently trending.
This module is the whole engine behind that reduction:

1. **Fetch** live OHLCV for the curated watchlist, on the 1H and Daily
   timeframes.  The fetches run concurrently and each one is isolated: a slow
   or broken ticker degrades its own row and never takes the dashboard with
   it.  Results are cached for 30 seconds so a burst of readers costs one
   round of requests.
2. **Measure** the trend with EMA 20 / 50 / 200, RSI(14), ATR(14) and the
   recent swing high (resistance) and swing low (support).
3. **Classify** the reading into the five signals, and score the conviction
   behind it so the strongest setups can be ranked.
4. **Time** it: the active session and the best Manila window are computed
   from the real London and New York opens, including their daylight saving,
   because a Manila trader lives in UTC+8 and the US and UK do not.

Two rules the module never breaks:

* It computes **no price of its own**.  Every number it reports is either
  quoted by a data source or derived from quoted data by a formula written
  down below.
* It **never invents a reading**.  A ticker that fails is reported as a
  failure, with the error, and is left out of the ranking.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

LOGGER = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent

#: Where the XM symbol universe lives (the list XM itself hands out).
UNIVERSE_PATH = ROOT / "data" / "xm_symbols.set"

#: The timezone the terminal is written for.
MANILA = timezone(timedelta(hours=8), "PHT")

#: How long a fetched series is reused before it is fetched again.
CACHE_TTL_SECONDS = 30

#: The timeframe keys and the yfinance interval each one asks for.
TIMEFRAMES = {"1H": "1h", "1D": "1d"}

#: How much history each timeframe asks for.  The hourly window is long enough
#: for the 200-period EMA and short enough to stay quick.
PERIODS = {"1h": "60d", "1d": "2y"}


# ---------------------------------------------------------------------------
# The watchlist
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Instrument:
    """One instrument on the watchlist."""

    xm_symbol: str
    ticker: str
    category: str
    spread_tier: str
    name: str
    crypto: bool = False

    @property
    def filter_group(self) -> str:
        """The tab this instrument belongs to."""
        if self.category in ("Metals", "Forex"):
            return "gold-fx"
        if self.category in ("Indices", "US Stocks"):
            return "stocks-indices"
        return "crypto"


#: The curated shortlist: the ten instruments that carry the most liquidity at
#: the tightest spread on XM.  ``ticker`` is the data source; ``xm_symbol`` is
#: what the trader types into MetaTrader 5.
WATCHLIST: tuple[Instrument, ...] = (
    Instrument("GOLD", "GC=F", "Metals", "Ultra-Low", "Gold", False),
    Instrument("US100Cash", "NQ=F", "Indices", "Ultra-Low", "US Tech 100", False),
    Instrument("US500Cash", "ES=F", "Indices", "Ultra-Low", "S&P 500", False),
    Instrument("EURUSD", "EURUSD=X", "Forex", "Ultra-Low", "EUR/USD", False),
    Instrument("USDJPY", "JPY=X", "Forex", "Ultra-Low", "USD/JPY", False),
    Instrument("Nvidia", "NVDA", "US Stocks", "Low", "Nvidia", False),
    Instrument("Apple", "AAPL", "US Stocks", "Low", "Apple", False),
    Instrument("Microsoft", "MSFT", "US Stocks", "Low", "Microsoft", False),
    Instrument("BTCUSD", "BTC-USD", "Crypto", "Low", "Bitcoin", True),
    Instrument("ETHUSD", "ETH-USD", "Crypto", "Low", "Ethereum", True),
)

WATCHLIST_BY_SYMBOL = {instrument.xm_symbol: instrument for instrument in WATCHLIST}


# ---------------------------------------------------------------------------
# The signals
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Signal:
    """A classified reading."""

    label: str
    direction: str  # "bullish" | "bearish" | "neutral"
    tone: str  # the colour the UI paints it

    @property
    def is_directional(self) -> bool:
        return self.direction != "neutral"


STRONG_BULLISH = Signal("STRONG BULLISH", "bullish", "emerald")
BULLISH = Signal("BULLISH", "bullish", "green")
NEUTRAL = Signal("NEUTRAL / RANGING", "neutral", "amber")
BEARISH = Signal("BEARISH", "bearish", "orange")
STRONG_BEARISH = Signal("STRONG BEARISH", "bearish", "red")


def classify(price: float, ema20: float, ema50: float, ema200: float | None, rsi: float) -> Signal:
    """Classify one reading.

    The precedence is fixed and is the only place the rules live:

    1. ``STRONG BULLISH`` - price > EMA20 > EMA50 > EMA200 and RSI > 55.
    2. ``STRONG BEARISH`` - price < EMA20 < EMA50 < EMA200 and RSI < 45.
    3. ``BULLISH`` - price > EMA50 and EMA20 > EMA50, with RSI above 55.
    4. ``BEARISH`` - price < EMA50 and EMA20 < EMA50, with RSI below 45.
    5. ``NEUTRAL / RANGING`` - everything else: mixed EMAs, or an RSI inside
       the 45-55 band.

    Rules 3 and 4 carry the RSI band so that a clean EMA tilt inside a flat
    RSI is not sold as a trend; a reading that is bullish by the EMAs but
    neutral by the RSI falls through to rule 5 and is reported as ranging,
    which is what it is.  A *strong* reading always has RSI outside the band
    by definition, so rules 1 and 2 can never be shadowed by rule 5.
    """
    ema200_valid = ema200 is not None and not (isinstance(ema200, float) and math.isnan(ema200))

    if ema200_valid:
        if price > ema20 > ema50 > ema200 and rsi > 55:
            return STRONG_BULLISH
        if price < ema20 < ema50 < ema200 and rsi < 45:
            return STRONG_BEARISH

    if price > ema50 and ema20 > ema50 and rsi > 55:
        return BULLISH
    if price < ema50 and ema20 < ema50 and rsi < 45:
        return BEARISH
    return NEUTRAL


# ---------------------------------------------------------------------------
# The indicators
# ---------------------------------------------------------------------------
def ema(series: pd.Series, period: int) -> pd.Series:
    """The exponential moving average."""
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI.

    The gains and the losses are smoothed with Wilder's own average rather
    than a simple mean, so the reading matches the one MetaTrader 5 draws.
    """
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    average_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    average_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    strength = average_gain / average_loss.replace(0.0, np.nan)
    result = 100.0 - (100.0 / (1.0 + strength))
    # A window with no losses at all is a pure up-move: RSI is 100, not NaN.
    result = result.where(~((average_loss == 0) & (average_gain > 0)), 100.0)
    result = result.where(~((average_loss == 0) & (average_gain == 0)), 50.0)
    return result


def true_range(frame: pd.DataFrame) -> pd.Series:
    """Wilder's true range."""
    previous_close = frame["close"].shift(1)
    spans = pd.concat(
        [
            frame["high"] - frame["low"],
            (frame["high"] - previous_close).abs(),
            (frame["low"] - previous_close).abs(),
        ],
        axis=1,
    )
    return spans.max(axis=1)


def atr(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    """Wilder's average true range."""
    return true_range(frame).ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def swing_levels(frame: pd.DataFrame, lookback: int = 20) -> tuple[float, float]:
    """The recent swing low (support) and swing high (resistance).

    The support is the lowest low of the last ``lookback`` bars and the
    resistance the highest high of the same window: the nearest levels the
    market has already respected.
    """
    window = frame.tail(lookback)
    if window.empty:
        raise ValueError("no bars to read the swing levels from")
    return float(window["low"].min()), float(window["high"].max())


# ---------------------------------------------------------------------------
# The momentum score
# ---------------------------------------------------------------------------
#: The weights of the four components of the score.  They add up to one.
WEIGHTS = {
    "ema_stack": 0.40,
    "rsi": 0.25,
    "momentum": 0.20,
    "extension": 0.15,
}

#: How many ATRs of move over the last ten bars scores a full mark.
MOMENTUM_ATR_MULTIPLE = 3.0

#: How many ATRs of distance from the EMA 20 scores a full mark.
EXTENSION_ATR_MULTIPLE = 2.0

#: The RSI distance from 50 that scores a full mark.
RSI_FULL_MARK = 30.0


@dataclass(frozen=True)
class Momentum:
    """The score behind a reading.

    ``conviction`` is 0-100 and answers *how strongly does this instrument
    trend* - it is high for a strong bull and for a strong bear alike, which
    is what makes it the right number to rank setups by.

    ``direction`` is -100..+100 and answers *which way*: positive is bullish,
    negative is bearish, zero is balanced.
    """

    conviction: float
    direction: float
    components: dict[str, float] = field(default_factory=dict)


def momentum_score(
    price: float,
    ema20: float,
    ema50: float,
    ema200: float | None,
    rsi_value: float,
    atr_value: float,
    change_over_window: float,
) -> Momentum:
    """Score the conviction behind a reading.

    Four components, each signed so that **agreement** is what earns points:

    * ``ema_stack`` (40%) - how cleanly the EMAs are stacked in one
      direction.  A perfect stack is 3 of 3, a flat one is 0.
    * ``rsi`` (25%) - how far the RSI has travelled from the neutral 50.
    * ``momentum`` (20%) - the move over the last ten bars measured in ATRs,
      so a big move in a quiet market counts for more than the same move in a
      wild one.
    * ``extension`` (15%) - how far price sits from the EMA 20, in ATRs.

    The signed parts are added and the weights are renormalised over the
    components that are available, so a series too short for the EMA 200 is
    still scored on what it does have.
    """
    components: dict[str, float] = {}

    # 1. The EMA stack, -1 (perfectly bearish) .. +1 (perfectly bullish).
    #    A relation that is exactly equal counts for neither side: a flat
    #    series is not a bearish stack, it is no stack at all.
    relations = [(price, ema20), (ema20, ema50)]
    if ema200 is not None and not math.isnan(ema200):
        relations.append((ema50, ema200))
    bull = sum(1 for higher, lower in relations if higher > lower)
    bear = sum(1 for higher, lower in relations if higher < lower)
    components["ema_stack"] = (bull - bear) / len(relations)

    # 2. The RSI distance from neutral, signed.
    rsi_offset = rsi_value - 50.0
    components["rsi"] = math.copysign(min(abs(rsi_offset) / RSI_FULL_MARK, 1.0), rsi_offset)

    # 3. The move over the window, measured in ATRs.
    if atr_value and atr_value > 0 and price > 0:
        atr_pct = atr_value / price * 100.0
        scaled = change_over_window / (atr_pct * MOMENTUM_ATR_MULTIPLE) if atr_pct else 0.0
        components["momentum"] = math.copysign(min(abs(scaled), 1.0), scaled)
    else:
        components["momentum"] = 0.0

    # 4. The distance from the EMA 20, measured in ATRs.
    if atr_value and atr_value > 0:
        offset = (price - ema20) / atr_value
        components["extension"] = math.copysign(min(abs(offset) / EXTENSION_ATR_MULTIPLE, 1.0), offset)
    else:
        components["extension"] = 0.0

    total = sum(WEIGHTS[key] * value for key, value in components.items())
    return Momentum(
        conviction=round(min(abs(total), 1.0) * 100.0, 1),
        direction=round(max(-1.0, min(1.0, total)) * 100.0, 1),
        components={key: round(value, 3) for key, value in components.items()},
    )


# ---------------------------------------------------------------------------
# The sessions
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Session:
    """The active market session."""

    key: str
    label: str
    detail: str
    weekend: bool


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> datetime:
    """The ``n``-th ``weekday`` of a month (Monday=0)."""
    day = datetime(year, month, 1, tzinfo=timezone.utc)
    offset = (weekday - day.weekday()) % 7
    return day + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> datetime:
    """The last ``weekday`` of a month (Monday=0)."""
    if month == 12:
        following = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        following = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    day = following - timedelta(days=1)
    return day - timedelta(days=(day.weekday() - weekday) % 7)


def _us_dst(moment: datetime) -> bool:
    """Whether US daylight saving is in force at ``moment``.

    The United States moves on the second Sunday in March and back on the
    first Sunday in November; the European Union moves on the last Sunday in
    March and back on the last Sunday in October.  The two do not switch on
    the same day, which is why both are worked out separately.
    """
    year = moment.year
    start = _nth_weekday(year, 3, 6, 2) + timedelta(hours=7)
    end = _nth_weekday(year, 11, 6, 1) + timedelta(hours=6)
    return start <= moment < end


def _eu_dst(moment: datetime) -> bool:
    """Whether EU daylight saving is in force at ``moment``."""
    year = moment.year
    start = _last_weekday(year, 3, 6) + timedelta(hours=1)
    end = _last_weekday(year, 10, 6) + timedelta(hours=1)
    return start <= moment < end


@dataclass(frozen=True)
class MarketTimes:
    """The day's market opens and closes, in UTC."""

    london_open: float
    london_close: float
    ny_open: float
    ny_close: float

    @property
    def hours(self) -> dict[str, float]:
        return {
            "london_open": self.london_open,
            "london_close": self.london_close,
            "ny_open": self.ny_open,
            "ny_close": self.ny_close,
        }


def market_times(moment: datetime) -> MarketTimes:
    """The market opens for the day containing ``moment``, in UTC hours.

    London trades 08:00-16:30 local and New York 08:30-16:00 local; both
    shift by an hour with their own daylight saving, and the United States
    switches first.
    """
    us = 1.0 if _us_dst(moment) else 0.0
    eu = 1.0 if _eu_dst(moment) else 0.0
    return MarketTimes(
        london_open=8.0 - eu,
        london_close=16.5 - eu,
        ny_open=13.5 - us,
        ny_close=22.0 - us,
    )


def _pht_hour(utc_hour: float) -> str:
    """A UTC hour as a Manila clock hour, wrapped at 24."""
    hour = (utc_hour + 8.0) % 24.0
    whole = int(hour)
    minutes = int(round((hour - whole) * 60))
    if minutes == 60:
        whole, minutes = (whole + 1) % 24, 0
    return f"{whole:02d}:{minutes:02d}"


def is_weekend(moment: datetime, times: MarketTimes) -> bool:
    """Whether the week has shut: Friday's close until Sunday's open."""
    weekday = moment.weekday()
    hour = moment.hour + moment.minute / 60.0 + moment.second / 3600.0
    if weekday == 5:  # Saturday
        return True
    if weekday == 6:  # Sunday, before the 17:00 New York open
        return hour < times.ny_close
    if weekday == 4:  # Friday, after the 17:00 New York close
        return hour >= times.ny_close
    return False


def active_session(moment: datetime) -> Session:
    """The session the market is in at ``moment``."""
    times = market_times(moment)
    hour = moment.hour + moment.minute / 60.0 + moment.second / 3600.0

    if is_weekend(moment, times):
        return Session(
            key="weekend",
            label="WEEKEND · CRYPTO ONLY",
            detail="The week has shut: only crypto trades. FX, metals and indices reopen "
            f"at {_pht_hour(times.london_open)} PHT on Sunday.",
            weekend=True,
        )
    if hour < times.london_open:
        return Session(
            key="asia",
            label="ASIA",
            detail=f"The Tokyo and Asian session - {_pht_hour(0.0)}-{_pht_hour(times.london_open)} PHT. "
            "Tokyo liquidity leads, London is opening.",
            weekend=False,
        )
    if hour < times.ny_open:
        return Session(
            key="london",
            label="LONDON",
            detail=f"London is open - {_pht_hour(times.london_open)}-{_pht_hour(times.ny_open)} PHT. "
            "The London fix and the European open set the tone.",
            weekend=False,
        )
    return Session(
        key="new-york",
        label="NEW YORK OVERLAP",
        detail=f"New York is open - {_pht_hour(times.ny_open)}-{_pht_hour(times.ny_close)} PHT. "
        f"London shares the tape until {_pht_hour(times.london_close)} PHT; this is the heaviest "
        "flow of the day.",
        weekend=False,
    )


def manila_window(instrument: Instrument, moment: datetime) -> str:
    """The best window to trade this instrument, in Manila time."""
    times = market_times(moment)
    london = f"{_pht_hour(times.london_open)}-{_pht_hour(times.london_close)} PHT"
    overlap = f"{_pht_hour(times.ny_open)}-{_pht_hour(times.london_close)} PHT"
    cash = f"{_pht_hour(times.ny_open)}-{_pht_hour(times.ny_close)} PHT"
    asia = f"{_pht_hour(0.0)}-{_pht_hour(times.london_open)} PHT"

    if instrument.crypto:
        return f"24/7 · best {overlap} (London-NY overlap)"
    if instrument.category == "Metals":
        return f"{overlap} (London-NY overlap) · {cash} (New York)"
    if instrument.category == "Indices":
        return f"{cash} (US cash session)"
    if instrument.category == "US Stocks":
        return f"{cash} (US cash session)"
    return f"{asia} (Tokyo) · {overlap} (London-NY overlap)"


# ---------------------------------------------------------------------------
# The data
# ---------------------------------------------------------------------------
@dataclass
class Cache:
    """A small TTL cache that never blocks a reader for long.

    One key is fetched at a time, so a slow ticker holds only its own key:
    the other nine are served from the cache or fetched in parallel.
    """

    ttl: float = CACHE_TTL_SECONDS
    _entries: dict[str, tuple[float, pd.DataFrame]] = field(default_factory=dict)
    _locks: dict[str, threading.Lock] = field(default_factory=dict)
    _guard: threading.Lock = field(default_factory=threading.Lock)

    def lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            if key not in self._locks:
                self._locks[key] = threading.Lock()
            return self._locks[key]

    def get(self, key: str) -> pd.DataFrame | None:
        with self._guard:
            entry = self._entries.get(key)
        if entry is None:
            return None
        stamp, frame = entry
        if time.time() - stamp > self.ttl:
            return None
        return frame

    def put(self, key: str, frame: pd.DataFrame) -> None:
        with self._guard:
            self._entries[key] = (time.time(), frame)

    def clear(self) -> None:
        with self._guard:
            self._entries.clear()


CACHE = Cache()


def _normalise(frame: pd.DataFrame) -> pd.DataFrame:
    """Tidy a yfinance frame into the five columns the engine reads."""
    if frame is None or frame.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    frame = frame.copy()
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)
    frame = frame.rename(columns=str.lower)
    for column in ("open", "high", "low", "close", "volume"):
        if column not in frame.columns:
            frame[column] = np.nan
    frame = frame[["open", "high", "low", "close", "volume"]].astype("float64")
    frame = frame.dropna(subset=["close"])
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    return frame


def fetch_ohlcv(ticker: str, interval: str, *, cache: Cache = CACHE) -> pd.DataFrame:
    """The OHLCV history for one ticker, from the cache when it is fresh.

    ``yfinance`` is imported here rather than at the top of the module, so
    the engine - the indicators, the signals, the score - can be imported and
    tested on a machine that has no ``yfinance`` at all.
    """
    key = f"{ticker}:{interval}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    with cache.lock_for(key):
        # Another thread may have fetched it while this one waited.
        cached = cache.get(key)
        if cached is not None:
            return cached
        try:
            import yfinance as yf
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise RuntimeError(
                "yfinance is not installed - run `pip install -r requirements.txt`"
            ) from exc
        period = PERIODS.get(interval, "60d")
        raw = yf.Ticker(ticker).history(
            period=period,
            interval=interval,
            auto_adjust=False,
            raise_errors=True,
        )
        frame = _normalise(raw)
        if frame.empty:
            raise ValueError(f"{ticker} returned no bars for {interval}")
        cache.put(key, frame)
        return frame


# ---------------------------------------------------------------------------
# The scan
# ---------------------------------------------------------------------------
@dataclass
class Reading:
    """One instrument, measured and classified."""

    instrument: Instrument
    price: float | None = None
    change_24h_pct: float | None = None
    signal_1h: Signal = NEUTRAL
    signal_1d: Signal = NEUTRAL
    momentum_1h: Momentum = field(default_factory=lambda: Momentum(0.0, 0.0))
    momentum_1d: Momentum = field(default_factory=lambda: Momentum(0.0, 0.0))
    rsi_1h: float | None = None
    rsi_1d: float | None = None
    atr_1h: float | None = None
    support: float | None = None
    resistance: float | None = None
    ema20: float | None = None
    ema50: float | None = None
    ema200: float | None = None
    price_source: str = "yfinance"
    spread_points: float | None = None
    spread_pips: float | None = None
    quote_source: str = "yfinance"
    error: str | None = None

    @property
    def conviction(self) -> float:
        """The conviction the ranking uses: the stronger of the two timeframes."""
        return max(self.momentum_1h.conviction, self.momentum_1d.conviction)

    @property
    def directional(self) -> bool:
        return self.signal_1h.is_directional or self.signal_1d.is_directional

    def as_dict(self, rank: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "xm_symbol": self.instrument.xm_symbol,
            "name": self.instrument.name,
            "ticker": self.instrument.ticker,
            "category": self.instrument.category,
            "spread_tier": self.instrument.spread_tier,
            "filter_group": self.instrument.filter_group,
            "price": _round(self.price),
            "change_24h_pct": _round(self.change_24h_pct, 2),
            "spread_points": _round(self.spread_points, 1),
            "spread_pips": _round(self.spread_pips, 2),
            "price_source": self.price_source,
            "quote_source": self.quote_source,
            "bias_1h": {
                "signal": self.signal_1h.label,
                "direction": self.signal_1h.direction,
                "tone": self.signal_1h.tone,
                "conviction": self.momentum_1h.conviction,
                "direction_score": self.momentum_1h.direction,
            },
            "bias_1d": {
                "signal": self.signal_1d.label,
                "direction": self.signal_1d.direction,
                "tone": self.signal_1d.tone,
                "conviction": self.momentum_1d.conviction,
                "direction_score": self.momentum_1d.direction,
            },
            "rsi_1h": _round(self.rsi_1h, 1),
            "rsi_1d": _round(self.rsi_1d, 1),
            "atr_1h": _round(self.atr_1h, 2),
            "support": _round(self.support),
            "resistance": _round(self.resistance),
            "ema20": _round(self.ema20),
            "ema50": _round(self.ema50),
            "ema200": _round(self.ema200),
            "conviction": self.conviction,
        }
        if rank is not None:
            payload["rank"] = rank
        if self.error:
            payload["error"] = self.error
        return payload


def _round(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return round(float(value), digits)


def _last(series: pd.Series) -> float | None:
    """The last real value of a series, or None."""
    clean = series.dropna()
    if clean.empty:
        return None
    return float(clean.iloc[-1])


def _change_24h(hourly: pd.DataFrame, daily: pd.DataFrame, crypto: bool) -> float | None:
    """The percentage change over the last 24 hours.

    The hourly series is used when it can answer the question - the close
    that was on the tape twenty-four hours ago - because that is what the
    trader sees.  When the hourly history is too short the daily series
    answers instead: one bar for crypto, which trades every day, and five
    bars for everything else, which trades five days a week.
    """
    if hourly is not None and not hourly.empty and len(hourly) >= 2:
        last_time = hourly.index[-1]
        target = last_time - timedelta(hours=24)
        prior = hourly[hourly.index <= target]
        if not prior.empty:
            base = float(prior["close"].iloc[-1])
            if base:
                return (float(hourly["close"].iloc[-1]) / base - 1.0) * 100.0
    if daily is not None and not daily.empty and len(daily) >= 2:
        back = 1 if crypto else min(5, len(daily) - 1)
        base = float(daily["close"].iloc[-1 - back])
        if base:
            return (float(daily["close"].iloc[-1]) / base - 1.0) * 100.0
    return None


def measure_timeframe(frame: pd.DataFrame) -> dict[str, Any]:
    """Every reading one timeframe can give."""
    if frame is None or len(frame) < 30:
        raise ValueError(f"only {0 if frame is None else len(frame)} bars - not enough to measure")

    close = frame["close"]
    ema20_series = ema(close, 20)
    ema50_series = ema(close, 50)
    ema200_series = ema(close, 200)
    rsi_series = rsi(close, 14)
    atr_series = atr(frame, 14)

    price = float(close.iloc[-1])
    ema20 = _last(ema20_series)
    ema50 = _last(ema50_series)
    ema200 = _last(ema200_series)
    rsi_value = _last(rsi_series)
    atr_value = _last(atr_series)
    if ema20 is None or ema50 is None or rsi_value is None:
        raise ValueError("the series is too short for the indicators")

    window = min(10, len(close) - 1)
    base = float(close.iloc[-1 - window])
    change_over_window = (price / base - 1.0) * 100.0 if base else 0.0

    score = momentum_score(price, ema20, ema50, ema200, rsi_value, atr_value or 0.0, change_over_window)
    signal = classify(price, ema20, ema50, ema200, rsi_value)

    return {
        "price": price,
        "ema20": ema20,
        "ema50": ema50,
        "ema200": ema200,
        "rsi": rsi_value,
        "atr": atr_value,
        "signal": signal,
        "momentum": score,
        "change_over_window": change_over_window,
    }


def measure(instrument: Instrument) -> Reading:
    """Measure one instrument across both timeframes."""
    reading = Reading(instrument=instrument)
    hourly: pd.DataFrame | None = None
    daily: pd.DataFrame | None = None

    try:
        hourly = fetch_ohlcv(instrument.ticker, TIMEFRAMES["1H"])
        daily = fetch_ohlcv(instrument.ticker, TIMEFRAMES["1D"])
    except Exception as exc:  # noqa: BLE001 - one broken ticker never stops the scan
        reading.error = str(exc)
        LOGGER.warning("%s could not be fetched: %s", instrument.xm_symbol, exc)
        return reading

    try:
        one_hour = measure_timeframe(hourly)
        reading.signal_1h = one_hour["signal"]
        reading.momentum_1h = one_hour["momentum"]
        reading.rsi_1h = one_hour["rsi"]
        reading.atr_1h = one_hour["atr"]
        reading.ema20 = one_hour["ema20"]
        reading.ema50 = one_hour["ema50"]
        reading.ema200 = one_hour["ema200"]
        reading.price = one_hour["price"]
    except Exception as exc:  # noqa: BLE001
        reading.error = f"1H: {exc}"
        LOGGER.warning("%s 1H could not be measured: %s", instrument.xm_symbol, exc)

    try:
        one_day = measure_timeframe(daily)
        reading.signal_1d = one_day["signal"]
        reading.momentum_1d = one_day["momentum"]
        reading.rsi_1d = one_day["rsi"]
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("%s 1D could not be measured: %s", instrument.xm_symbol, exc)

    if reading.price is None and daily is not None and not daily.empty:
        reading.price = float(daily["close"].iloc[-1])

    try:
        support, resistance = swing_levels(daily if daily is not None and not daily.empty else hourly)
        reading.support = support
        reading.resistance = resistance
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("%s swing levels unavailable: %s", instrument.xm_symbol, exc)

    reading.change_24h_pct = _change_24h(hourly, daily, instrument.crypto)
    return reading


def quote(instrument: Instrument) -> dict[str, Any]:
    """The live XM bid/ask, when the MetaTrader 5 bridge can reach it."""
    try:
        from .mt5_bridge import live_quote
    except ImportError:  # running as a standalone app from inside this folder
        from mt5_bridge import live_quote

    return live_quote(instrument.xm_symbol)


def scan(
    instruments: Iterable[Instrument] = WATCHLIST,
    *,
    cache: Cache = CACHE,
    moment: datetime | None = None,
    workers: int = 10,
) -> dict[str, Any]:
    """Scan the watchlist and return the whole dashboard payload.

    The measurements run concurrently, so the scan takes as long as its
    slowest ticker rather than the sum of all ten, and every failure stays
    inside its own row.
    """
    moment = moment or datetime.now(timezone.utc)
    instruments = list(instruments)
    session = active_session(moment)

    readings: list[Reading] = []
    if workers > 1 and len(instruments) > 1:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=min(workers, len(instruments))) as pool:
            readings = list(pool.map(measure, instruments))
    else:
        readings = [measure(instrument) for instrument in instruments]

    # The live XM quote, when the bridge is up, refines the price and adds
    # the real spread.  A bridge that is down changes nothing else.
    source = "yfinance"
    for reading in readings:
        if reading.error:
            continue
        try:
            live = quote(reading.instrument)
        except Exception as exc:  # noqa: BLE001
            LOGGER.debug("the MT5 bridge did not answer for %s: %s", reading.instrument.xm_symbol, exc)
            continue
        if not live:
            continue
        source = "mt5"
        reading.quote_source = "MT5"
        reading.price_source = "MT5"
        if live.get("mid") is not None:
            reading.price = float(live["mid"])
        reading.spread_points = live.get("spread_points")
        reading.spread_pips = live.get("spread_pips")

    ranked = sorted(
        (reading for reading in readings if reading.error is None),
        key=lambda reading: reading.conviction,
        reverse=True,
    )
    rows = [reading.as_dict(rank) for rank, reading in enumerate(ranked, start=1)]

    failures = [
        {"xm_symbol": reading.instrument.xm_symbol, "error": reading.error}
        for reading in readings
        if reading.error
    ]
    top = [reading.as_dict(rank) for rank, reading in enumerate(ranked[:5], start=1)]

    for row in rows:
        row["manila_window"] = manila_window(
            WATCHLIST_BY_SYMBOL[row["xm_symbol"]], moment
        )

    return {
        "as_of": moment.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "manila_time": moment.astimezone(MANILA).strftime("%Y-%m-%d %H:%M:%S PHT"),
        "session": {
            "key": session.key,
            "label": session.label,
            "detail": session.detail,
            "weekend": session.weekend,
        },
        "source": source,
        "cache_ttl_seconds": cache.ttl,
        "refresh_seconds": 60,
        "universe": {
            "xm_symbols": len(load_universe()),
            "tracked": len(instruments),
        },
        "rows": rows,
        "top_setups": top,
        "failures": failures,
    }


# ---------------------------------------------------------------------------
# The XM universe
# ---------------------------------------------------------------------------
def load_universe(path: Path = UNIVERSE_PATH) -> list[str]:
    """The symbols XM lists, as handed out in ``xm_symbols.set``.

    The file is the broker's own export: one symbol per line.  XM writes it
    as UTF-16 with a byte-order mark, so the loader reads the mark and
    decodes accordingly - a plain UTF-8 copy is read just as well.

    A line that is only a number is the file's own count rather than a
    symbol, so it is skipped.
    """
    if not path.is_file():
        return []
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    elif raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig")
    else:
        text = raw.decode("utf-8", errors="replace")

    symbols: list[str] = []
    for line in text.splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        if name.isdigit():
            continue
        symbols.append(name)
    return symbols


def watchlist_coverage(universe: list[str] | None = None) -> dict[str, Any]:
    """How the ten watchlist names sit inside the XM universe.

    This is the reduction the whole project is about: XM lists more than a
    thousand symbols, and the scanner keeps ten of them.  The report says
    whether each of the ten is a name XM actually lists.
    """
    universe = universe if universe is not None else load_universe()
    known = set(universe)
    present = [instrument.xm_symbol for instrument in WATCHLIST if instrument.xm_symbol in known]
    missing = [instrument.xm_symbol for instrument in WATCHLIST if instrument.xm_symbol not in known]
    return {
        "universe_size": len(universe),
        "tracked": len(WATCHLIST),
        "present": present,
        "missing": missing,
    }


# ---------------------------------------------------------------------------
# The entry point used by the API
# ---------------------------------------------------------------------------
def build_payload(*, instruments: Iterable[Instrument] = WATCHLIST, moment: datetime | None = None) -> dict[str, Any]:
    """The payload the dashboard reads, with the failure list attached."""
    payload = scan(instruments, moment=moment)
    payload["coverage"] = watchlist_coverage()
    return payload
