"""Tests for the two-scale USD regime engine (added by the regime upgrade)."""

from __future__ import annotations

import pytest

from analytics.usd_regime import (
    INSUFFICIENT_COVERAGE,
    REGIME_EXTREME_BEARISH,
    REGIME_EXTREME_BULLISH,
    REGIME_NEUTRAL,
    UsdRegimeEngine,
    compute_regime,
    regime_label_for,
)
from db.database import Database

ALL_REGIME_LABELS = {
    "Extremely Bullish USD",
    "Strongly Bullish USD",
    "Moderately Bullish USD",
    "Mildly Bullish USD",
    "Neutral",
    "Mildly Bearish USD",
    "Moderately Bearish USD",
    "Strongly Bearish USD",
    "Extremely Bearish USD",
}


def test_legacy_and_regime_scales_agree(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)

    assert report.regime_score == pytest.approx(2.0 * (report.composite - 50.0), abs=0.05)
    for pillar in report.pillars.values():
        assert pillar.regime_score == pytest.approx(2.0 * (pillar.score - 50.0), abs=0.05)
        assert -100.0 <= pillar.regime_score <= 100.0
        assert pillar.to_dict()["regime_score"] == pytest.approx(pillar.regime_score, abs=0.05)


def test_report_exposes_the_new_fields(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)

    assert -100.0 <= report.regime_score <= 100.0
    assert report.regime_label in ALL_REGIME_LABELS
    assert 0.0 <= report.confidence <= 1.0
    assert 0.0 <= report.coverage <= 1.0
    assert report.insufficient_data is False
    assert isinstance(report.transitions, list)
    assert report.historical_regime is None

    payload = report.to_dict()
    for key in (
        "regime_score",
        "regime_label",
        "confidence",
        "coverage",
        "insufficient_data",
        "transitions",
        "historical_regime",
    ):
        assert key in payload


@pytest.mark.parametrize(
    "score,expected",
    [
        (100.0, REGIME_EXTREME_BULLISH),
        (80.0, REGIME_EXTREME_BULLISH),
        (60.0, "Strongly Bullish USD"),
        (30.0, "Moderately Bullish USD"),
        (12.0, "Mildly Bullish USD"),
        (0.0, REGIME_NEUTRAL),
        (-12.0, "Mildly Bearish USD"),
        (-30.0, "Moderately Bearish USD"),
        (-60.0, "Strongly Bearish USD"),
        (-90.0, REGIME_EXTREME_BEARISH),
    ],
)
def test_regime_label_buckets(score, expected):
    assert regime_label_for(score) == expected


def test_empty_database_is_flagged_as_insufficient(db: Database, settings):
    report = UsdRegimeEngine(db, settings).build_report()

    assert report.composite == pytest.approx(50.0)
    assert report.regime_score == pytest.approx(0.0)
    assert report.regime_label == REGIME_NEUTRAL
    assert report.coverage == pytest.approx(0.0)
    assert report.insufficient_data is True
    assert report.confidence <= 0.4
    assert any("coverage" in note.lower() for note in report.notes)
    assert any("no prior regime recorded" in note.lower() for note in report.notes)


def test_missing_prior_regime_is_reported(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)

    assert report.historical_regime is None
    assert report.transitions == []
    assert any("no prior regime recorded" in note.lower() for note in report.notes)


def _insert_history(
    db: Database,
    regime: str,
    score: float,
    recorded_at: str = "2026-12-01T00:00:00Z",
) -> None:
    """Store a prior regime run in the ``regime_history`` table."""
    db.conn.execute(
        "INSERT INTO regime_history (recorded_at, regime_score, regime_label, "
        "composite, confidence, coverage) VALUES (?, ?, ?, ?, ?, ?)",
        (recorded_at, score, regime, 50.0 + score / 2.0, 0.8, 0.9),
    )
    db.conn.commit()


def test_transition_is_detected_against_a_stored_regime(seeded_db: Database, settings):
    _insert_history(seeded_db, "Neutral", 0.0)

    report = compute_regime(seeded_db, settings)

    assert report.historical_regime == "Neutral"
    assert len(report.transitions) == 1
    transition = report.transitions[0]
    assert transition["from"] == "Neutral"
    assert transition["to"] == report.regime_label
    assert transition["direction"] == "bullish"
    assert transition["previous_score"] == pytest.approx(0.0)
    assert transition["detected_at"].endswith("Z")


def test_no_transition_when_the_regime_is_unchanged(seeded_db: Database, settings):
    report = compute_regime(seeded_db, settings)
    _insert_history(seeded_db, report.regime_label, report.regime_score)

    updated = compute_regime(seeded_db, settings)

    assert updated.historical_regime == report.regime_label
    assert updated.transitions == []


def test_history_columns_are_detected_defensively(seeded_db: Database, settings):
    # A differently named history table (older / alternative layout).
    seeded_db.conn.execute("DROP TABLE IF EXISTS regime_history")
    seeded_db.conn.execute(
        "CREATE TABLE regime_history ("
        "id INTEGER PRIMARY KEY, regime TEXT, composite REAL, generated_at TEXT)"
    )
    seeded_db.conn.execute(
        "INSERT INTO regime_history (regime, composite, generated_at) VALUES (?, ?, ?)",
        ("Strongly Bearish USD", 20.0, "2026-12-01T00:00:00Z"),
    )
    seeded_db.conn.commit()

    report = compute_regime(seeded_db, settings)

    assert report.historical_regime == "Strongly Bearish USD"
    # A stored 0-100 composite is converted onto the -100..+100 regime scale.
    assert report.transitions[0]["previous_score"] == pytest.approx(-60.0)


def test_optional_phase_two_series_are_used_when_present(seeded_db: Database, settings):
    observations = [
        {
            "obs_date": f"{2023 + i // 12:04d}-{i % 12 + 1:02d}-01",
            "value": 300 + i * 1.2,
            "vintage_date": "2026-12-01",
        }
        for i in range(24)
    ]
    seeded_db.upsert_macro_observations("CPILFESL", observations)

    report = compute_regime(seeded_db, settings)
    signal = next(
        s for s in report.pillars["inflation"].signals if s.key == "core_cpi_yoy"
    )

    assert signal.available
    assert signal.optional
    assert signal.as_of
    assert "core_cpi_yoy" in {
        s.key for s in report.pillars["inflation"].signals
    }


def test_optional_series_do_not_dilute_pillar_coverage(seeded_db: Database, settings):
    before = compute_regime(seeded_db, settings).pillars["inflation"].coverage

    seeded_db.upsert_macro_observations(
        "CPILFESL",
        [
            {
                "obs_date": f"{2023 + i // 12:04d}-{i % 12 + 1:02d}-01",
                "value": 300 + i * 1.2,
                "vintage_date": "2026-12-01",
            }
            for i in range(24)
        ],
    )
    after = compute_regime(seeded_db, settings).pillars["inflation"].coverage

    assert before == pytest.approx(after)
