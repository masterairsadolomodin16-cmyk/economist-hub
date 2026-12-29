"""Tests for the advanced surprise engine (z-score, percentile, polarity config)."""

from __future__ import annotations

import pytest

from connectors.calendar.surprise import (
    DIRECTION_BEARISH,
    DIRECTION_BULLISH,
    DIRECTION_NEUTRAL,
    MAGNITUDE_EXTREME,
    MAGNITUDE_INSIGNIFICANT,
    MAGNITUDE_LARGE,
    MAGNITUDE_MODERATE,
    POLARITY_HIGHER_DOVISH,
    POLARITY_HIGHER_HAWKISH,
    POLARITY_NEUTRAL,
    POLARITY_OVERRIDES,
    POLARITY_UNKNOWN,
    Surprise,
    compute_surprise,
    polarity_for,
    set_polarity_overrides,
)

HISTORY = [0.1, 0.2, 0.3, 0.4]


@pytest.fixture(autouse=True)
def _clear_overrides():
    """Never leak a polarity override into another test."""
    yield
    set_polarity_overrides(None)


def test_without_history_the_advanced_fields_stay_none():
    surprise = compute_surprise(0.4, 0.3, 0.2, "CPI m/m", unit="%")

    assert surprise.zscore is None
    assert surprise.percentile is None
    assert surprise.magnitude is None
    assert surprise.confidence is None
    assert surprise.reasoning is None
    # ... and the classic behaviour is untouched.
    assert surprise.value == pytest.approx(0.1)
    assert surprise.direction == DIRECTION_BULLISH


def test_history_produces_zscore_percentile_magnitude_and_confidence():
    surprise = compute_surprise(0.6, 0.3, 0.2, "Core CPI m/m", unit="%", history=HISTORY)

    assert surprise.zscore == pytest.approx(0.3 / 0.1118033988749895, abs=1e-6)
    assert surprise.percentile == pytest.approx(75.0)
    assert surprise.magnitude == MAGNITUDE_EXTREME
    assert 0.0 <= surprise.confidence <= 1.0
    assert surprise.reasoning
    assert "core cpi" in surprise.reasoning
    assert "USD" in surprise.reasoning


@pytest.mark.parametrize(
    "actual,forecast,magnitude",
    [
        (0.35, 0.3, MAGNITUDE_INSIGNIFICANT),
        (0.45, 0.3, MAGNITUDE_MODERATE),
        (0.5, 0.3, MAGNITUDE_LARGE),
        (0.7, 0.3, MAGNITUDE_EXTREME),
    ],
)
def test_magnitude_buckets(actual, forecast, magnitude):
    surprise = compute_surprise(
        actual, forecast, 0.2, "CPI m/m", unit="%", history=HISTORY
    )
    assert surprise.magnitude == magnitude


def test_history_shorter_than_two_points_is_ignored():
    surprise = compute_surprise(0.6, 0.3, 0.2, "CPI m/m", unit="%", history=[0.1])

    assert surprise.zscore is None
    assert surprise.magnitude is None
    assert surprise.reasoning is None


def test_missing_forecast_stays_a_neutral_surprise():
    surprise = compute_surprise(1.5, None, 1.0, "CPI m/m", unit="%")

    assert surprise.direction == DIRECTION_NEUTRAL
    assert surprise.value is None
    assert surprise.pct is None


def test_polarity_overrides_take_precedence():
    set_polarity_overrides({"cpi": POLARITY_HIGHER_DOVISH})

    assert polarity_for("CPI m/m") == POLARITY_HIGHER_DOVISH
    assert POLARITY_OVERRIDES == {"cpi": POLARITY_HIGHER_DOVISH}

    surprise = compute_surprise(0.4, 0.3, 0.2, "CPI m/m", unit="%")
    assert surprise.direction == DIRECTION_BEARISH


def test_polarity_overrides_can_be_cleared():
    set_polarity_overrides({"cpi": POLARITY_HIGHER_DOVISH})
    set_polarity_overrides(None)

    assert polarity_for("CPI m/m") == POLARITY_HIGHER_HAWKISH
    assert POLARITY_OVERRIDES == {}


def test_polarity_for_accepts_an_explicit_override_mapping():
    assert (
        polarity_for("Retail Sales m/m", {"retail sales": POLARITY_HIGHER_DOVISH})
        == POLARITY_HIGHER_DOVISH
    )
    # The module level registry is untouched by an explicit mapping.
    assert polarity_for("Retail Sales m/m") == POLARITY_HIGHER_HAWKISH


def test_longer_override_wins():
    set_polarity_overrides({"cpi": POLARITY_HIGHER_DOVISH, "core cpi": POLARITY_NEUTRAL})

    assert polarity_for("Core CPI m/m") == POLARITY_NEUTRAL
    assert polarity_for("CPI m/m") == POLARITY_HIGHER_DOVISH


@pytest.mark.parametrize(
    "name,polarity",
    [
        ("Core CPI m/m", POLARITY_HIGHER_HAWKISH),
        ("Headline PCE Price Index y/y", POLARITY_HIGHER_HAWKISH),
        ("PPI m/m", POLARITY_HIGHER_HAWKISH),
        ("Consumer Confidence", POLARITY_HIGHER_DOVISH),
        ("Consumer Sentiment", POLARITY_HIGHER_DOVISH),
        ("Consumer Spending m/m", POLARITY_HIGHER_HAWKISH),
        ("Personal Consumption Expenditures", POLARITY_HIGHER_HAWKISH),
        ("Housing Starts", POLARITY_HIGHER_HAWKISH),
        ("Durable Goods Orders", POLARITY_HIGHER_HAWKISH),
        ("Industrial Production m/m", POLARITY_HIGHER_HAWKISH),
        ("Capacity Utilization", POLARITY_HIGHER_HAWKISH),
        ("ISM Manufacturing PMI", POLARITY_HIGHER_HAWKISH),
        ("S&P Global Manufacturing PMI", POLARITY_HIGHER_HAWKISH),
        ("Retail Sales m/m", POLARITY_HIGHER_HAWKISH),
        ("GDP q/q", POLARITY_HIGHER_HAWKISH),
        ("Nonfarm Payrolls Change", POLARITY_HIGHER_HAWKISH),
        ("Average Hourly Earnings m/m", POLARITY_HIGHER_HAWKISH),
        ("Initial Jobless Claims", POLARITY_HIGHER_DOVISH),
        ("Unemployment Rate", POLARITY_HIGHER_DOVISH),
        ("Fed Interest Rate Decision", POLARITY_HIGHER_HAWKISH),
    ],
)
def test_phase_two_polarity_registry(name, polarity):
    assert polarity_for(name) == polarity


def test_unknown_indicator_stays_unknown():
    assert polarity_for("Some Unknown Indicator") == POLARITY_UNKNOWN


def test_surprise_dataclass_defaults_keep_existing_constructor_calls_working():
    surprise = Surprise(actual=1.0, forecast=0.5)

    assert surprise.zscore is None
    assert surprise.percentile is None
    assert surprise.magnitude is None
    assert surprise.confidence is None
    assert surprise.reasoning is None
    assert surprise.to_dict()["zscore"] is None
