"""Tests for the cross-asset intelligence module (fully offline)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from analytics.cross_asset import (
    REQUIRED_PROXIES,
    STATUS_CONFIRMING,
    STATUS_DIVERGENT,
    STATUS_NEUTRAL,
    analyze_cross_asset,
)
from analytics.usd_regime import compute_regime
from db.database import Database

RELATIONSHIP_KEYS = {
    "usd_vs_treasury_yields",
    "dxy_vs_rate_differential",
    "gold_vs_real_rates",
    "usd_vs_inflation_expectations",
    "usd_vs_policy_expectations",
    "yield_curve_regime",
    "usd_proxy_coherence",
    "fundamentals_vs_price",
}

ALL_STATUSES = {STATUS_CONFIRMING, STATUS_DIVERGENT, STATUS_NEUTRAL}


def _as_of(days_ago: float = 0.0) -> str:
    stamp = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _seed_quotes(
    db: Database,
    *,
    days_ago: float = 0.0,
    dxy_change_pct: float = 0.20,
    uup_change_pct: float = 0.15,
    eurusd_change_pct: float = -0.12,
    ust2y_change_pct: float = 0.30,
    ust10y_change_pct: float = 0.25,
) -> None:
    """Store a coherent set of market proxies."""
    stamp = _as_of(days_ago)
    quotes = [
        ("DX-Y.NYB", "DXY", 106.3, 106.1, dxy_change_pct),
        ("UUP", "UUP", 29.7, 29.65, uup_change_pct),
        ("EURUSD=X", "EURUSD", 1.069, 1.0703, eurusd_change_pct),
        ("2YY=F", "UST2Y", 4.82, 4.80, ust2y_change_pct),
        ("^TNX", "UST10Y", 5.028, 5.014, ust10y_change_pct),
    ]
    db.upsert_market_quotes(
        [
            {
                "symbol": symbol,
                "name": proxy_for,
                "proxy_for": proxy_for,
                "value": value,
                "prev_close": prev,
                "change": value - prev,
                "change_pct": change_pct,
                "as_of": stamp,
                "source": "yahoo",
            }
            for symbol, proxy_for, value, prev, change_pct in quotes
        ]
    )


def test_every_relationship_produces_a_signal(seeded_db: Database, settings):
    _seed_quotes(seeded_db)

    report = analyze_cross_asset(seeded_db, settings)

    assert {signal.key for signal in report.signals} == RELATIONSHIP_KEYS
    for signal in report.signals:
        assert signal.status in ALL_STATUSES
        assert signal.label
        assert signal.relationship
        assert signal.detail
        assert 0.0 <= signal.strength <= 1.0
    assert report.generated_at.endswith("Z")


def test_signals_cite_the_stored_observation(seeded_db: Database, settings):
    _seed_quotes(seeded_db)

    report = analyze_cross_asset(seeded_db, settings)
    signal = next(s for s in report.signals if s.key == "usd_vs_treasury_yields")

    evidence = signal.evidence["DXY"]
    assert evidence["proxy_for"] == "DXY"
    assert evidence["value"] == pytest.approx(106.3)
    assert evidence["as_of"]
    assert evidence["source"] == "yahoo"
    assert "DXY" in signal.detail


def test_coherent_prices_are_reported_as_confirming(seeded_db: Database, settings):
    _seed_quotes(seeded_db)

    report = analyze_cross_asset(seeded_db, settings)
    signal = next(s for s in report.signals if s.key == "usd_vs_treasury_yields")

    assert signal.status == STATUS_CONFIRMING
    assert report.divergences == []


def test_stale_feed_is_flagged_with_its_last_observation(seeded_db: Database, settings):
    _seed_quotes(seeded_db, days_ago=0.0)
    # A second, much older quote for the 2Y - the last one wins.
    seeded_db.upsert_market_quotes(
        [
            {
                "symbol": "2YY=F",
                "name": "UST2Y",
                "proxy_for": "UST2Y",
                "value": 4.70,
                "prev_close": 4.69,
                "change": 0.01,
                "change_pct": 0.21,
                "as_of": _as_of(10.0),
                "source": "yahoo",
            }
        ]
    )

    report = analyze_cross_asset(seeded_db, settings)

    stale = [f for f in report.missing_feeds if f["proxy_for"] == "UST2Y"]
    assert stale, "a 10 day old feed must be flagged"
    assert "stale" in stale[0]["reason"]
    assert stale[0]["last_observation"]
    assert stale[0]["last_observation"] == _as_of(10.0)

    snapshot = next(row for row in report.market_snapshot if row["proxy_for"] == "UST2Y")
    assert snapshot["age_days"] >= 10
    assert any("UST2Y" in note and "stale" in note for note in report.notes)


def test_divergence_when_regime_and_dxy_move_in_opposite_directions(
    seeded_db: Database, settings
):
    regime = compute_regime(seeded_db, settings)
    assert regime.regime_score > 10, "the seeded fixture is a hawkish-USD regime"

    _seed_quotes(seeded_db, dxy_change_pct=-0.40, uup_change_pct=-0.30)

    report = analyze_cross_asset(seeded_db, settings)

    signal = next(s for s in report.signals if s.key == "fundamentals_vs_price")
    assert signal.status == STATUS_DIVERGENT

    divergence = next(
        d for d in report.divergences if d["title"] == "Macro fundamentals vs USD price"
    )
    assert "Moderately Bullish" in divergence["fundamentals"] or "Bullish" in divergence["fundamentals"]
    assert "DXY" in divergence["market"]
    assert "observation" in divergence["interpretation"].lower()
    assert "not a causal claim" in divergence["interpretation"].lower()


def test_missing_proxies_are_reported_not_ignored(seeded_db: Database, settings):
    report = analyze_cross_asset(seeded_db, settings)

    reported = {feed["proxy_for"] for feed in report.missing_feeds}
    assert set(REQUIRED_PROXIES) <= reported
    for feed in report.missing_feeds:
        assert feed["reason"]
        assert "last_observation" in feed

    # The relationships that depend on the missing proxies are still emitted,
    # flagged as neutral with an explicit reason.
    signal = next(s for s in report.signals if s.key == "usd_vs_treasury_yields")
    assert signal.status == STATUS_NEUTRAL
    assert "DXY" in signal.detail


def test_report_serialises_to_a_dict(seeded_db: Database, settings):
    _seed_quotes(seeded_db)

    payload = analyze_cross_asset(seeded_db, settings).to_dict()

    assert set(payload) == {
        "generated_at",
        "market_snapshot",
        "signals",
        "divergences",
        "missing_feeds",
        "notes",
    }
    assert len(payload["signals"]) == len(RELATIONSHIP_KEYS)
    for row in payload["market_snapshot"]:
        assert {"proxy_for", "value", "change_pct", "as_of", "source", "age_days"} <= set(row)
    for signal in payload["signals"]:
        assert {"key", "label", "relationship", "status", "detail", "evidence", "strength"} <= set(
            signal
        )
