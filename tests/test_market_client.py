"""Tests for the market proxy layer and the shared HTTP layer."""

from __future__ import annotations

import logging

import pytest

from connectors.base import RedactCredentials, install_credential_filter
from connectors.market_client import MarketClient


class FakeHttp:
    """Minimal stand-in for :class:`connectors.base.HttpClient`."""

    def __init__(self, payload):
        self.payload = payload

    def get_json(self, url, params=None, headers=None):
        return self.payload

    def get_text(self, url, params=None, headers=None):
        return None


def test_market_fixture_is_used_offline(settings):
    client = MarketClient(settings=settings)
    quotes = client.fetch_quotes()
    assert quotes
    proxies = {quote.proxy_for for quote in quotes}
    assert {"DXY", "UST2Y", "UST10Y"} <= proxies


def test_yahoo_payload_is_parsed(settings):
    payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "regularMarketPrice": 106.248,
                        "chartPreviousClose": 106.064,
                        "regularMarketTime": 1798424554,
                        "shortName": "US Dollar Index",
                    }
                }
            ]
        }
    }
    client = MarketClient(settings=settings, http=FakeHttp(payload))
    quote = client._from_yahoo("DX-Y.NYB", "US Dollar Index (DXY)", "DXY")
    assert quote is not None
    assert quote.value == pytest.approx(106.248)
    assert quote.prev_close == pytest.approx(106.064)
    assert quote.source == "yahoo"
    assert quote.as_of.endswith("Z")

    MarketClient.with_change(quote)
    assert quote.change == pytest.approx(0.184)
    assert quote.change_pct == pytest.approx(0.1735, abs=1e-3)


def test_broken_payload_returns_none(settings):
    client = MarketClient(settings=settings, http=FakeHttp({"chart": {"result": []}}))
    assert client._from_yahoo("DX-Y.NYB", "DXY", "DXY") is None


# ---------------------------------------------------------------------------
# The credential filter
# ---------------------------------------------------------------------------
def _record(message: str, args=None) -> logging.LogRecord:
    return logging.LogRecord(
        name="urllib3.connectionpool",
        level=logging.DEBUG,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=args,
        exc_info=None,
    )


def test_api_key_is_redacted_from_a_log_record():
    record = _record(
        'https://api.stlouisfed.org/fred/series?series_id=GDPC1&api_key=SECRET123&file_type=json'
    )
    assert RedactCredentials().filter(record) is True
    assert "SECRET123" not in record.getMessage()
    assert "api_key=***" in record.getMessage()
    assert "series_id=GDPC1" in record.getMessage()


def test_the_filter_keeps_a_record_without_a_credential():
    record = _record("GET %s -> HTTP %s", ("https://example.org/x", 200))
    assert RedactCredentials().filter(record) is True
    assert record.getMessage() == "GET https://example.org/x -> HTTP 200"


def test_install_credential_filter_covers_the_root_handlers():
    logging.basicConfig(level=logging.DEBUG, force=True)
    try:
        install_credential_filter()
        install_credential_filter()  # idempotent
        handlers = logging.getLogger().handlers
        assert handlers
        for handler in handlers:
            assert any(isinstance(f, RedactCredentials) for f in handler.filters)
    finally:
        logging.getLogger().handlers.clear()
