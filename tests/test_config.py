"""The settings - what the hub reads out of the environment."""

from __future__ import annotations

from config import (
    DEFAULT_DATA_STALENESS_DAYS,
    PUBLICATION_CADENCE_OVERRIDES,
    Settings,
)


def test_every_frequency_has_a_staleness_threshold():
    """A frequency without a threshold is judged by no rule at all.

    An annual series without one used to read as healthy however old it was.
    """
    assert set(DEFAULT_DATA_STALENESS_DAYS) >= {
        "daily",
        "weekly",
        "monthly",
        "quarterly",
        "annual",
    }


def test_the_thresholds_follow_the_publication_schedule():
    """A quarterly series that publishes with a lag must not be flagged."""
    assert DEFAULT_DATA_STALENESS_DAYS["quarterly"] > 185
    assert DEFAULT_DATA_STALENESS_DAYS["monthly"] > 93
    assert DEFAULT_DATA_STALENESS_DAYS["annual"] >= 365


def test_a_setting_merges_over_the_defaults(monkeypatch):
    """Naming one frequency must not drop the threshold of every other.

    The setting replaces the whole map when it is not merged - and a map
    without a daily threshold silently turns the staleness engine off.
    """
    monkeypatch.setenv("DATA_STALENESS_DAYS", "monthly=120")

    settings = Settings.from_env()

    assert settings.data_staleness_days["monthly"] == 120
    assert settings.data_staleness_days["daily"] == DEFAULT_DATA_STALENESS_DAYS["daily"]
    assert settings.data_staleness_days["annual"] == DEFAULT_DATA_STALENESS_DAYS["annual"]


def test_without_the_setting_the_defaults_are_used(monkeypatch):
    monkeypatch.delenv("DATA_STALENESS_DAYS", raising=False)

    settings = Settings.from_env()

    assert settings.data_staleness_days == DEFAULT_DATA_STALENESS_DAYS


def test_the_cadence_overrides_name_the_series_they_cover():
    """Every override states a cadence the engine has a threshold for."""
    for series_id, cadence in PUBLICATION_CADENCE_OVERRIDES.items():
        assert series_id
        assert cadence in DEFAULT_DATA_STALENESS_DAYS
