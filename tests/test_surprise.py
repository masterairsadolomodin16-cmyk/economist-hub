"""Tests for the surprise engine and value parsing."""

from __future__ import annotations

import pytest

from connectors.calendar.models import parse_value, to_utc_iso
from connectors.calendar.surprise import (
    DIRECTION_BEARISH,
    DIRECTION_BULLISH,
    DIRECTION_INLINE,
    DIRECTION_PENDING,
    POLARITY_HIGHER_DOVISH,
    POLARITY_HIGHER_HAWKISH,
    POLARITY_NEUTRAL,
    POLARITY_UNKNOWN,
    compute_surprise,
    polarity_for,
)


@pytest.mark.parametrize(
    "raw,expected_value,expected_unit",
    [
        ("0.5%", 0.5, "%"),
        ("-145.7B", -145.7, "B"),
        ("1.2M", 1.2, "M"),
        ("56.1", 56.1, None),
        ("150K", 150.0, "K"),
        ("1,234", 1234.0, None),
        ("", None, None),
        (None, None, None),
        ("-", None, None),
        ("$2.5B", 2.5, "B"),
    ],
)
def test_parse_value(raw, expected_value, expected_unit):
    value, unit = parse_value(raw)
    assert value == expected_value
    assert unit == expected_unit


def test_to_utc_iso_converts_offsets():
    assert to_utc_iso("2026-12-04T08:30:00-05:00") == "2026-12-04T13:30:00Z"
    assert to_utc_iso("2026-12-04 13:30:00") == "2026-12-04T13:30:00Z"
    assert to_utc_iso("") is None


@pytest.mark.parametrize(
    "name,polarity",
    [
        ("CPI m/m", POLARITY_HIGHER_HAWKISH),
        ("Core CPI m/m", POLARITY_HIGHER_HAWKISH),
        ("Non-Farm Payrolls Change", POLARITY_HIGHER_HAWKISH),
        ("GDP q/q", POLARITY_HIGHER_HAWKISH),
        ("ISM Manufacturing PMI", POLARITY_HIGHER_HAWKISH),
        ("Retail Sales m/m", POLARITY_HIGHER_HAWKISH),
        ("Unemployment Rate", POLARITY_HIGHER_DOVISH),
        ("Initial Jobless Claims", POLARITY_HIGHER_DOVISH),
        ("Consumer Confidence", POLARITY_HIGHER_DOVISH),
        ("Trade Balance", POLARITY_NEUTRAL),
        ("FOMC Meeting Minutes", POLARITY_NEUTRAL),
        ("Some Unknown Indicator", POLARITY_UNKNOWN),
    ],
)
def test_polarity_registry(name, polarity):
    assert polarity_for(name) == polarity


def test_surprise_bullish_for_hawkish_indicator():
    surprise = compute_surprise(0.4, 0.3, 0.2, "CPI m/m", unit="%")
    assert surprise.value == pytest.approx(0.1)
    assert surprise.pct == pytest.approx(33.33, abs=0.01)
    assert surprise.direction == DIRECTION_BULLISH
    assert surprise.is_directional


def test_surprise_bearish_for_hawkish_indicator():
    surprise = compute_surprise(0.1, 0.3, 0.2, "Core CPI m/m", unit="%")
    assert surprise.value == pytest.approx(-0.2)
    assert surprise.direction == DIRECTION_BEARISH


def test_surprise_bearish_for_dovish_indicator():
    surprise = compute_surprise(4.3, 4.2, 4.1, "Unemployment Rate", unit="%")
    assert surprise.value == pytest.approx(0.1)
    assert surprise.direction == DIRECTION_BEARISH


def test_lower_claims_is_hawkish():
    surprise = compute_surprise(198, 215, 212, "Initial Jobless Claims", unit="K")
    assert surprise.value == pytest.approx(-17)
    assert surprise.direction == DIRECTION_BULLISH


def test_inline_when_within_tolerance():
    surprise = compute_surprise(0.3, 0.3, 0.2, "CPI m/m", unit="%")
    assert surprise.value == pytest.approx(0.0)
    assert surprise.direction == DIRECTION_INLINE


def test_pending_when_no_actual():
    surprise = compute_surprise(None, 0.3, 0.2, "CPI m/m", unit="%")
    assert surprise.direction == DIRECTION_PENDING
    assert surprise.value is None


def test_no_forecast_gives_neutral_surprise():
    surprise = compute_surprise(1.5, None, 1.0, "CPI m/m", unit="%")
    assert surprise.value is None
    assert surprise.direction == "neutral_surprise"
