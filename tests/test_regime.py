"""Tests for the USD regime engine."""

from __future__ import annotations

import pytest

from analytics.usd_regime import (
    BIAS_DOVISH,
    BIAS_HAWKISH,
    BIAS_NEUTRAL,
    UsdRegimeEngine,
    compute_regime,
)
from db.database import Database


def test_report_has_four_pillars(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)

    assert set(report.pillars) == {"growth", "inflation", "labor", "liquidity"}
    for pillar in report.pillars.values():
        assert 0.0 <= pillar.score <= 100.0
        assert 0.0 <= pillar.coverage <= 1.0
        assert pillar.signals

    assert 0.0 <= report.composite <= 100.0
    assert report.bias in {BIAS_HAWKISH, BIAS_NEUTRAL, BIAS_DOVISH}
    assert report.generated_at.endswith("Z")


def test_bias_matches_composite_thresholds(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)
    if report.composite >= settings.hawkish_threshold:
        assert report.bias == BIAS_HAWKISH
    elif report.composite <= settings.dovish_threshold:
        assert report.bias == BIAS_DOVISH
    else:
        assert report.bias == BIAS_NEUTRAL


def test_hawkish_data_produces_a_hawkish_read(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)
    assert report.composite > 50.0
    assert report.pillars["inflation"].score > 50.0


def test_dovish_data_produces_a_soft_read(db: Database, settings):
    """Falling prices, rising unemployment and no hawkish surprises."""
    observations = [
        {
            "obs_date": f"{2023 + i // 12:04d}-{i % 12 + 1:02d}-01",
            "value": 320 - i,
            "vintage_date": "2026-12-01",
        }
        for i in range(24)
    ]
    db.upsert_macro_observations("CPIAUCSL", observations)
    db.upsert_macro_observations("PCEPILFE", observations)
    unemployment = [
        {
            "obs_date": f"{2023 + i // 12:04d}-{i % 12 + 1:02d}-01",
            "value": 4.0 + i * 0.1,
            "vintage_date": "2026-12-01",
        }
        for i in range(24)
    ]
    db.upsert_macro_observations("UNRATE", unemployment)

    report = compute_regime(db, settings)
    assert report.pillars["inflation"].coverage > 0
    assert report.pillars["inflation"].score < 50.0
    assert report.composite < 50.0
    assert report.bias in {BIAS_NEUTRAL, BIAS_DOVISH}


def test_drivers_are_ranked(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)
    assert report.drivers
    magnitudes = [abs(d["normalised"]) * d["weight"] for d in report.drivers]
    assert magnitudes == sorted(magnitudes, reverse=True)


def test_empty_database_stays_neutral(db: Database, settings):
    report = UsdRegimeEngine(db, settings).build_report()
    assert report.composite == pytest.approx(50.0)
    assert report.bias == BIAS_NEUTRAL
    assert report.notes
