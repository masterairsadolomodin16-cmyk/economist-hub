"""The XM Top 10 scanner - the engine, the sessions and the API.

Every test here runs fully offline.  The market data is replaced with series
built in the test itself, so the tests check the *rules* - the indicators, the
signal classification, the momentum score, the Manila sessions and the API's
shape - and never the market.

The tests live in the repository's own suite so that one command
(``python -m pytest tests -q``) covers the whole platform.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from xm_scanner import scanner  # noqa: E402
from xm_scanner.mt5_bridge import status as bridge_status  # noqa: E402
from xm_scanner.mt5_bridge import live_quote  # noqa: E402


# ---------------------------------------------------------------------------
# Series built in the test
# ---------------------------------------------------------------------------
def frame_from(prices: list[float], freq: str = "1h") -> pd.DataFrame:
    """An OHLCV frame around a list of closes."""
    index = pd.date_range("2026-01-01", periods=len(prices), freq=freq, tz="UTC")
    frame = pd.DataFrame(index=index)
    frame["open"] = prices
    frame["high"] = [price * 1.002 for price in prices]
    frame["low"] = [price * 0.998 for price in prices]
    frame["close"] = prices
    frame["volume"] = 1000.0
    return frame


def rising(count: int = 260, step: float = 0.4, start: float = 100.0) -> list[float]:
    return [start + step * index for index in range(count)]


def falling(count: int = 260, step: float = 0.4, start: float = 200.0) -> list[float]:
    return [start - step * index for index in range(count)]


def flat(count: int = 260, price: float = 100.0) -> list[float]:
    return [price] * count


# ---------------------------------------------------------------------------
# The indicators
# ---------------------------------------------------------------------------
def test_the_ema_of_a_flat_series_is_the_price() -> None:
    series = pd.Series(flat(120))
    result = scanner.ema(series, 20)
    assert result.iloc[-1] == pytest.approx(100.0)


def test_the_ema_follows_a_rising_series() -> None:
    series = pd.Series(rising(120))
    result = scanner.ema(series, 20)
    # The average lags a rising market, so it sits below the last price.
    assert result.iloc[-1] < series.iloc[-1]
    assert result.iloc[-1] > series.iloc[-1] * 0.9


def test_the_rsi_of_a_pure_up_move_is_a_hundred() -> None:
    result = scanner.rsi(pd.Series(rising(60)), 14)
    assert result.iloc[-1] == pytest.approx(100.0)


def test_the_rsi_of_a_flat_series_is_neutral() -> None:
    result = scanner.rsi(pd.Series(flat(60)), 14)
    assert result.iloc[-1] == pytest.approx(50.0)


def test_the_rsi_of_a_pure_down_move_is_zero() -> None:
    result = scanner.rsi(pd.Series(falling(60)), 14)
    assert result.iloc[-1] == pytest.approx(0.0)


def test_the_rsi_stays_inside_its_range() -> None:
    prices = [100 + math.sin(index / 3) * 5 for index in range(200)]
    result = scanner.rsi(pd.Series(prices), 14).dropna()
    assert (result >= 0).all() and (result <= 100).all()


def test_the_atr_measures_the_range() -> None:
    frame = frame_from(flat(60, 100.0))
    result = scanner.atr(frame, 14)
    assert result.iloc[-1] == pytest.approx(0.4, rel=0.01)  # a 0.2% band either way


def test_the_swing_levels_are_the_recent_extremes() -> None:
    frame = frame_from(rising(40, step=1.0))
    support, resistance = scanner.swing_levels(frame, lookback=20)
    assert resistance == pytest.approx(frame["high"].tail(20).max())
    assert support == pytest.approx(frame["low"].tail(20).min())
    assert support < resistance


# ---------------------------------------------------------------------------
# The signals
# ---------------------------------------------------------------------------
def test_a_stacked_uptrend_is_strong_bullish() -> None:
    signal = scanner.classify(price=110.0, ema20=108.0, ema50=105.0, ema200=100.0, rsi=70.0)
    assert signal is scanner.STRONG_BULLISH
    assert signal.direction == "bullish"
    assert signal.tone == "emerald"


def test_a_stacked_downtrend_is_strong_bearish() -> None:
    signal = scanner.classify(price=90.0, ema20=92.0, ema50=95.0, ema200=100.0, rsi=30.0)
    assert signal is scanner.STRONG_BEARISH
    assert signal.tone == "red"


def test_a_mixed_reading_is_neutral() -> None:
    signal = scanner.classify(price=100.0, ema20=99.0, ema50=101.0, ema200=102.0, rsi=50.0)
    assert signal is scanner.NEUTRAL
    assert signal.direction == "neutral"


def test_a_bullish_tilt_inside_the_flat_rsi_band_is_ranging() -> None:
    """The RSI band carries the ordinary bullish rule on purpose."""
    signal = scanner.classify(price=110.0, ema20=108.0, ema50=105.0, ema200=100.0, rsi=50.0)
    assert signal is scanner.NEUTRAL


def test_a_bullish_tilt_with_a_live_rsi_is_bullish() -> None:
    """A rising tilt that is not a perfect stack, with the RSI out of the band."""
    signal = scanner.classify(price=110.0, ema20=108.0, ema50=105.0, ema200=120.0, rsi=62.0)
    assert signal is scanner.BULLISH
    assert signal.tone == "green"


def test_a_bearish_tilt_with_a_live_rsi_is_bearish() -> None:
    signal = scanner.classify(price=90.0, ema20=92.0, ema50=95.0, ema200=80.0, rsi=38.0)
    assert signal is scanner.BEARISH
    assert signal.tone == "orange"


def test_the_strong_rules_are_never_shadowed_by_the_neutral_band() -> None:
    """A strong reading has RSI outside the band by definition."""
    bullish = scanner.classify(price=110.0, ema20=108.0, ema50=105.0, ema200=100.0, rsi=56.0)
    bearish = scanner.classify(price=90.0, ema20=92.0, ema50=95.0, ema200=100.0, rsi=44.0)
    assert bullish is scanner.STRONG_BULLISH
    assert bearish is scanner.STRONG_BEARISH


def test_a_series_without_an_ema_200_still_classifies() -> None:
    signal = scanner.classify(price=110.0, ema20=108.0, ema50=105.0, ema200=None, rsi=62.0)
    assert signal is scanner.BULLISH


# ---------------------------------------------------------------------------
# The momentum score
# ---------------------------------------------------------------------------
def test_the_score_is_between_zero_and_a_hundred() -> None:
    score = scanner.momentum_score(110.0, 108.0, 105.0, 100.0, 62.0, 2.0, 3.0)
    assert 0.0 <= score.conviction <= 100.0
    assert -100.0 <= score.direction <= 100.0


def test_a_stacked_trend_scores_higher_than_a_mixed_one() -> None:
    stacked = scanner.momentum_score(110.0, 108.0, 105.0, 100.0, 65.0, 2.0, 4.0)
    mixed = scanner.momentum_score(100.0, 99.0, 101.0, 102.0, 50.0, 2.0, 0.1)
    assert stacked.conviction > mixed.conviction


def test_the_direction_follows_the_trend() -> None:
    up = scanner.momentum_score(110.0, 108.0, 105.0, 100.0, 65.0, 2.0, 4.0)
    down = scanner.momentum_score(90.0, 92.0, 95.0, 100.0, 35.0, 2.0, -4.0)
    assert up.direction > 0
    assert down.direction < 0
    assert up.conviction == pytest.approx(down.conviction, abs=6.0)


def test_the_components_are_reported() -> None:
    score = scanner.momentum_score(110.0, 108.0, 105.0, 100.0, 65.0, 2.0, 4.0)
    assert set(score.components) == set(scanner.WEIGHTS)
    assert all(-1.0 <= value <= 1.0 for value in score.components.values())


def test_conflicting_components_earn_almost_nothing() -> None:
    """The EMAs say up and the RSI says down: that is not a trend."""
    agreeing = scanner.momentum_score(110.0, 108.0, 105.0, 100.0, 65.0, 2.0, 4.0)
    conflicting = scanner.momentum_score(110.0, 108.0, 105.0, 100.0, 35.0, 2.0, 4.0)
    assert conflicting.conviction < agreeing.conviction


def test_the_score_of_a_flat_market_is_near_zero() -> None:
    score = scanner.momentum_score(100.0, 100.0, 100.0, 100.0, 50.0, 1.0, 0.0)
    assert score.conviction < 20.0


# ---------------------------------------------------------------------------
# The sessions
# ---------------------------------------------------------------------------
def test_the_asia_session() -> None:
    session = scanner.active_session(datetime(2027, 1, 4, 3, 0, tzinfo=timezone.utc))  # 11:00 PHT
    assert session.key == "asia"
    assert "ASIA" in session.label


def test_the_london_session() -> None:
    session = scanner.active_session(datetime(2027, 1, 4, 11, 0, tzinfo=timezone.utc))  # 19:00 PHT
    assert session.key == "london"


def test_the_new_york_session() -> None:
    session = scanner.active_session(datetime(2027, 1, 4, 16, 0, tzinfo=timezone.utc))  # 00:00 PHT
    assert session.key == "new-york"
    assert "NEW YORK" in session.label


def test_the_weekend_is_crypto_only() -> None:
    session = scanner.active_session(datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc))  # a Saturday
    assert session.key == "weekend"
    assert session.weekend is True


def test_friday_after_the_new_york_close_is_the_weekend() -> None:
    moment = datetime(2027, 1, 8, 23, 0, tzinfo=timezone.utc)  # Friday, after 17:00 New York
    assert scanner.is_weekend(moment, scanner.market_times(moment)) is True


def test_friday_before_the_close_is_not_the_weekend() -> None:
    moment = datetime(2027, 1, 8, 18, 0, tzinfo=timezone.utc)
    assert scanner.is_weekend(moment, scanner.market_times(moment)) is False


def test_the_london_open_follows_the_european_daylight_saving() -> None:
    winter = scanner.market_times(datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc))
    summer = scanner.market_times(datetime(2027, 7, 5, 12, 0, tzinfo=timezone.utc))
    assert winter.london_open == 8.0
    assert summer.london_open == 7.0
    assert summer.ny_open == 12.5


def test_the_manila_clock_is_utc_plus_eight() -> None:
    moment = datetime(2027, 1, 2, 5, 30, tzinfo=timezone.utc)
    assert moment.astimezone(scanner.MANILA).strftime("%H:%M") == "13:30"


def test_crypto_trades_around_the_clock() -> None:
    crypto = scanner.WATCHLIST_BY_SYMBOL["BTCUSD"]
    moment = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    assert "24/7" in scanner.manila_window(crypto, moment)


def test_the_gold_window_is_the_overlap() -> None:
    gold = scanner.WATCHLIST_BY_SYMBOL["GOLD"]
    moment = datetime(2027, 1, 4, 12, 0, tzinfo=timezone.utc)
    window = scanner.manila_window(gold, moment)
    assert "PHT" in window
    assert "overlap" in window.lower()


# ---------------------------------------------------------------------------
# The watchlist and the XM universe
# ---------------------------------------------------------------------------
def test_the_watchlist_holds_ten_instruments() -> None:
    assert len(scanner.WATCHLIST) == 10
    assert len({instrument.xm_symbol for instrument in scanner.WATCHLIST}) == 10


def test_the_watchlist_covers_the_categories() -> None:
    categories = {instrument.category for instrument in scanner.WATCHLIST}
    assert categories == {"Metals", "Indices", "Forex", "US Stocks", "Crypto"}


def test_xm_lists_more_than_sixteen_hundred_symbols() -> None:
    universe = scanner.load_universe()
    assert len(universe) >= 1600


def test_every_watchlist_symbol_is_one_xm_lists() -> None:
    coverage = scanner.watchlist_coverage()
    assert coverage["missing"] == []
    assert len(coverage["present"]) == 10


def test_the_universe_loader_skips_the_count_line() -> None:
    universe = scanner.load_universe()
    assert not any(symbol.isdigit() for symbol in universe)


def test_the_universe_loader_reads_a_utf16_export(tmp_path: Path) -> None:
    path = tmp_path / "symbols.set"
    # XM writes the export as UTF-16 with a byte-order mark.
    path.write_bytes("518\nEURUSD\nGOLD\n".encode("utf-16"))
    assert scanner.load_universe(path) == ["EURUSD", "GOLD"]


# ---------------------------------------------------------------------------
# The cache
# ---------------------------------------------------------------------------
def test_the_cache_serves_a_fresh_entry() -> None:
    cache = scanner.Cache(ttl=60.0)
    frame = frame_from(flat(10))
    cache.put("X:1h", frame)
    assert cache.get("X:1h") is frame


def test_the_cache_forgets_a_stale_entry() -> None:
    cache = scanner.Cache(ttl=0.0)
    cache.put("X:1h", frame_from(flat(10)))
    import time

    time.sleep(0.01)
    assert cache.get("X:1h") is None


# ---------------------------------------------------------------------------
# The scan
# ---------------------------------------------------------------------------
@pytest.fixture()
def stubbed_fetch(monkeypatch):
    """Replace the price feed with series built in the test."""
    up = frame_from(rising(260))
    down = frame_from(falling(260))
    sideways = frame_from([100 + math.sin(index / 4) * 2 for index in range(260)])

    def fake_fetch(ticker: str, interval: str, **kwargs):
        if ticker in ("GC=F", "NQ=F"):
            return up
        if ticker in ("ES=F", "NVDA", "AAPL", "MSFT"):
            return down
        return sideways

    monkeypatch.setattr(scanner, "fetch_ohlcv", fake_fetch)
    monkeypatch.setattr(scanner, "quote", lambda instrument: {})
    return fake_fetch


def test_the_scan_reads_every_instrument(stubbed_fetch) -> None:
    payload = scanner.scan()
    assert len(payload["rows"]) == 10
    assert payload["failures"] == []


def test_the_scan_ranks_by_conviction(stubbed_fetch) -> None:
    payload = scanner.scan()
    convictions = [row["conviction"] for row in payload["rows"]]
    assert convictions == sorted(convictions, reverse=True)
    assert [row["rank"] for row in payload["rows"]] == list(range(1, 11))


def test_the_top_setups_are_the_five_strongest(stubbed_fetch) -> None:
    payload = scanner.scan()
    assert len(payload["top_setups"]) == 5
    assert payload["top_setups"][0]["rank"] == 1


def test_the_scan_carries_the_session_and_the_clock(stubbed_fetch) -> None:
    payload = scanner.scan(moment=datetime(2027, 1, 4, 3, 0, tzinfo=timezone.utc))
    assert payload["session"]["key"] == "asia"
    assert payload["manila_time"].endswith("PHT")
    assert payload["as_of"].endswith("Z")


def test_the_scan_counts_the_universe(stubbed_fetch) -> None:
    payload = scanner.scan()
    assert payload["universe"]["tracked"] == 10
    assert payload["universe"]["xm_symbols"] >= 1600


def test_a_broken_ticker_stays_inside_its_own_row(monkeypatch) -> None:
    """One failing ticker must not take the scan down."""
    good = frame_from(rising(260))

    def fake_fetch(ticker: str, interval: str, **kwargs):
        if ticker == "GC=F":
            raise RuntimeError("the feed is down")
        return good

    monkeypatch.setattr(scanner, "fetch_ohlcv", fake_fetch)
    monkeypatch.setattr(scanner, "quote", lambda instrument: {})

    payload = scanner.scan()
    assert len(payload["rows"]) == 9
    assert len(payload["failures"]) == 1
    assert payload["failures"][0]["xm_symbol"] == "GOLD"
    assert "down" in payload["failures"][0]["error"]


def test_the_payload_carries_the_coverage(stubbed_fetch) -> None:
    payload = scanner.build_payload()
    assert payload["coverage"]["missing"] == []
    assert payload["coverage"]["tracked"] == 10


def test_every_row_carries_the_columns_the_table_needs(stubbed_fetch) -> None:
    payload = scanner.scan()
    for row in payload["rows"]:
        for key in (
            "rank",
            "xm_symbol",
            "price",
            "change_24h_pct",
            "spread_tier",
            "bias_1h",
            "bias_1d",
            "rsi_1h",
            "support",
            "resistance",
            "manila_window",
        ):
            assert key in row, f"{row.get('xm_symbol')} is missing {key}"
        assert row["bias_1h"]["signal"]
        assert row["bias_1h"]["tone"] in ("emerald", "green", "amber", "orange", "red")


# ---------------------------------------------------------------------------
# The MetaTrader 5 bridge
# ---------------------------------------------------------------------------
def test_the_bridge_is_off_by_default() -> None:
    state = bridge_status()
    assert state["enabled"] is False
    assert state["connected"] is False


def test_the_bridge_answers_with_nothing_when_it_is_off(monkeypatch) -> None:
    monkeypatch.delenv("XM_MT5_ENABLED", raising=False)
    assert live_quote("GOLD") is None


def test_the_bridge_reports_a_missing_package(monkeypatch) -> None:
    monkeypatch.setenv("XM_MT5_ENABLED", "1")
    state = bridge_status()
    assert state["enabled"] is True
    # Either the package is missing (no terminal) or it is present and simply
    # not connected - both are a clean "not connected", never a crash.
    assert state["connected"] is False


# ---------------------------------------------------------------------------
# The API
# ---------------------------------------------------------------------------
fastapi = pytest.importorskip("fastapi", reason="fastapi is not installed")
pytest.importorskip("httpx", reason="httpx is not installed")

from fastapi.testclient import TestClient  # noqa: E402

from xm_scanner.app import app  # noqa: E402


@pytest.fixture()
def client(stubbed_fetch):
    return TestClient(app)


def test_the_terminal_is_served(client) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "XM Top 10" in response.text
    assert "TOP 5 SETUPS TODAY" in response.text


def test_the_scan_endpoint_answers(client) -> None:
    response = client.get("/api/scan")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["rows"]) == 10
    assert payload["session"]["label"]


def test_the_symbols_endpoint_answers(client) -> None:
    response = client.get("/api/symbols")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["watchlist"]) == 10
    assert payload["coverage"]["missing"] == []


def test_the_quote_endpoint_answers(client) -> None:
    response = client.get("/api/quote/GOLD")
    assert response.status_code == 200
    assert response.json()["xm_symbol"] == "GOLD"


def test_the_quote_endpoint_refuses_an_unknown_symbol(client) -> None:
    assert client.get("/api/quote/NOTAREALSYMBOL").status_code == 404


def test_the_health_endpoint_answers(client) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["tracked"] == 10
    assert payload["time_manila"].endswith("PHT")
