"""Tests for the data-quality assessment layer (analytics/data_quality.py)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from analytics.data_quality import (
    STATUS_HEALTHY,
    STATUS_MISSING,
    STATUS_STALE,
    SYSTEM_DEGRADED,
    SYSTEM_DISCONNECTED,
    TIER_CALCULATED,
    TIER_FORECAST,
    TIER_MARKET,
    TIER_OFFICIAL,
    TIER_PRELIMINARY,
    TIER_REVISED,
    TIER_SIMULATED,
    SYSTEM_HEALTHY,
    assess_data_quality,
    classify_tier,
    normalize_frequency,
    validate_series_metadata,
)

TODAY = date.today()


def _obs(days_ago: int, value: float, series_id: str = "TEST"):
    """One observation ``days_ago`` days before today."""
    return {
        "obs_date": (TODAY - timedelta(days=days_ago)).isoformat(),
        "value": value,
        "series_id": series_id,
    }


def _scope(settings, *series_ids: str):
    """Settings whose tracked scope is exactly ``series_ids``."""
    return replace(
        settings,
        fred_macro_series=list(series_ids),
        fred_economic_series=[],
    )


# ---------------------------------------------------------------------------
# Tier classification
# ---------------------------------------------------------------------------
def test_classify_tier_official_source():
    assert classify_tier("fred", False, False) == TIER_OFFICIAL
    assert classify_tier("BLS", False, False) == TIER_OFFICIAL


def test_classify_tier_revised_when_vintages_exist():
    assert classify_tier("fred", True, False) == TIER_REVISED


def test_classify_tier_market_wins():
    assert classify_tier("yahoo", True, True) == TIER_MARKET


def test_classify_tier_simulated_and_forecast():
    assert classify_tier("fixture", False, False) == TIER_SIMULATED
    assert classify_tier("consensus", False, False) == TIER_FORECAST
    assert classify_tier("model", False, False) == TIER_CALCULATED
    assert classify_tier("preliminary", False, False) == TIER_PRELIMINARY


def test_classify_tier_unknown_source_is_not_official():
    assert classify_tier("some-vendor", False, False) == TIER_PRELIMINARY


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Monthly", "monthly"),
        ("Daily, Close", "daily"),
        ("Weekly, Ending Friday", "weekly"),
        ("Quarterly, End of Period", "quarterly"),
        ("", "unknown"),
        (None, "unknown"),
    ],
)
def test_normalize_frequency(raw, expected):
    assert normalize_frequency(raw) == expected


# ---------------------------------------------------------------------------
# Staleness
# ---------------------------------------------------------------------------
def test_fresh_series_is_healthy(db, settings):
    db.upsert_series_meta("FRESH", {"title": "Fresh", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("FRESH", [_obs(1, 1.5)])

    report = assess_data_quality(db, _scope(settings, "FRESH"))
    health = report.series[0]

    assert health.status == STATUS_HEALTHY
    assert health.staleness_days == pytest.approx(1.0)
    assert "FRESH" not in report.stale_series
    assert "FRESH" not in report.missing_series


def test_old_series_is_stale(db, settings):
    db.upsert_series_meta("OLD", {"title": "Old", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("OLD", [_obs(260, 1.5)])

    report = assess_data_quality(db, _scope(settings, "OLD"))
    health = report.series[0]

    assert health.status == STATUS_STALE
    assert health.staleness_days == pytest.approx(260.0)
    assert "OLD" in report.stale_series
    assert report.system_status == SYSTEM_DEGRADED


def test_a_monthly_series_on_its_schedule_is_healthy(db, settings):
    """Three monthly prints behind is still on schedule.

    A month is 28 to 31 days, so a healthy monthly series is up to three
    prints behind before the engine calls it delayed.
    """
    db.upsert_series_meta("ONTIME", {"title": "On time", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("ONTIME", [_obs(93, 1.5)])

    report = assess_data_quality(db, _scope(settings, "ONTIME"))

    assert report.series[0].status == STATUS_HEALTHY


def test_a_quarterly_series_on_its_schedule_is_healthy(db, settings):
    """A quarterly series that publishes with a lag sits at about 185 days."""
    db.upsert_series_meta(
        "QTR", {"title": "Quarterly", "units": "%", "frequency": "Quarterly"}
    )
    db.upsert_macro_observations("QTR", [_obs(185, 1.5)])

    report = assess_data_quality(db, _scope(settings, "QTR"))

    assert report.series[0].status == STATUS_HEALTHY


def test_an_annual_series_is_judged_against_the_annual_threshold(db, settings):
    """An annual series used to have no threshold at all and read healthy.

    A series four years stale must read as stale, not as healthy.
    """
    db.upsert_series_meta("YEARLY", {"title": "Yearly", "units": "%", "frequency": "Annual"})
    db.upsert_macro_observations("YEARLY", [_obs(1460, 1.5)])

    report = assess_data_quality(db, _scope(settings, "YEARLY"))

    assert report.series[0].status == STATUS_STALE
    assert report.series[0].staleness_days == pytest.approx(1460.0)


def test_a_series_that_is_published_weekly_is_judged_as_weekly(db, settings):
    """FRED dates the H.10 series daily but releases them weekly.

    Judged against the daily threshold, a series that is exactly on schedule
    would read as delayed - the engine crying wolf.
    """
    db.upsert_series_meta(
        "DTWEXBGS", {"title": "Broad dollar", "units": "index", "frequency": "Daily"}
    )
    db.upsert_macro_observations("DTWEXBGS", [_obs(9, 108.2)])

    report = assess_data_quality(db, _scope(settings, "DTWEXBGS"))

    assert report.series[0].frequency == "weekly"
    assert report.series[0].status == STATUS_HEALTHY


def test_daily_series_uses_the_daily_threshold(db, settings):
    db.upsert_series_meta("DAILY", {"title": "Daily", "units": "%", "frequency": "Daily"})
    db.upsert_macro_observations("DAILY", [_obs(9, 4.2)])

    report = assess_data_quality(db, _scope(settings, "DAILY"))
    # 9 days > the daily threshold of 5, but <= twice the threshold.
    assert report.series[0].status == "DELAYED"


# ---------------------------------------------------------------------------
# The gaps in a daily history
# ---------------------------------------------------------------------------
def _last_friday() -> date:
    """The most recent Friday that is at least a week old."""
    today = date.today()
    back = (today.weekday() - 4) % 7 or 7
    return today - timedelta(days=back)


def test_a_weekend_gap_is_not_a_missing_observation(db, settings):
    """A daily series publishes on business days.

    The gap between a Friday and the following Monday is the weekend, not a
    hole in the data - otherwise every weekend in the history would read as
    a missing observation.
    """
    friday = _last_friday()
    monday = friday + timedelta(days=3)
    db.upsert_series_meta("WKND", {"title": "Weekend", "units": "%", "frequency": "Daily"})
    db.upsert_macro_observations(
        "WKND",
        [
            {"obs_date": friday.isoformat(), "value": 1.0},
            {"obs_date": monday.isoformat(), "value": 2.0},
        ],
    )

    report = assess_data_quality(db, _scope(settings, "WKND"))

    assert report.series[0].missing_count == 0


def test_a_hole_in_a_daily_history_is_still_reported(db, settings):
    """Two sessions skipped is a hole, and the engine still says so."""
    friday = _last_friday()
    wednesday = friday + timedelta(days=5)
    db.upsert_series_meta("HOLE", {"title": "Hole", "units": "%", "frequency": "Daily"})
    db.upsert_macro_observations(
        "HOLE",
        [
            {"obs_date": friday.isoformat(), "value": 1.0},
            {"obs_date": wednesday.isoformat(), "value": 2.0},
        ],
    )

    report = assess_data_quality(db, _scope(settings, "HOLE"))

    assert report.series[0].missing_count == 1


# ---------------------------------------------------------------------------
# Missing series
# ---------------------------------------------------------------------------
def test_series_without_observations_is_missing(db, settings):
    db.upsert_series_meta("GHOST", {"title": "Ghost", "units": "%", "frequency": "Monthly"})

    report = assess_data_quality(db, _scope(settings, "GHOST"))
    health = report.series[0]

    assert health.status == STATUS_MISSING
    assert health.latest_value is None
    assert health.previous_value is None
    assert health.percent_change is None
    assert health.absolute_change is None
    assert "GHOST" in report.missing_series


def test_missing_series_are_detected_for_the_economic_layer(db, settings):
    report = assess_data_quality(db, settings)
    assert "CPILFESL" in report.missing_series
    assert report.system_status == SYSTEM_DEGRADED


# ---------------------------------------------------------------------------
# Percent change guards
# ---------------------------------------------------------------------------
def test_percent_change_zero_denominator_is_none(db, settings):
    db.upsert_series_meta("ZERO", {"title": "Zero", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("ZERO", [_obs(30, 0.0), _obs(60, 0.0), _obs(5, 2.0)])

    report = assess_data_quality(db, _scope(settings, "ZERO"))
    health = report.series[0]

    assert health.previous_value == pytest.approx(0.0)
    assert health.percent_change is None
    assert health.absolute_change == pytest.approx(2.0)


def test_percent_change_negative_base_is_none(db, settings):
    db.upsert_series_meta("NEG", {"title": "Neg", "units": "USD mn", "frequency": "Monthly"})
    db.upsert_macro_observations("NEG", [_obs(30, -50.0), _obs(60, -60.0), _obs(5, 40.0)])

    report = assess_data_quality(db, _scope(settings, "NEG"))
    health = report.series[0]

    assert health.previous_value == pytest.approx(-50.0)
    assert health.percent_change is None, "a negative base makes the ratio misleading"
    assert health.absolute_change == pytest.approx(90.0)
    assert "percent change suppressed" in health.note


def test_percent_change_is_computed_for_a_positive_base(db, settings):
    db.upsert_series_meta("POS", {"title": "Pos", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("POS", [_obs(30, 100.0), _obs(60, 50.0), _obs(5, 150.0)])

    report = assess_data_quality(db, _scope(settings, "POS"))
    health = report.series[0]

    assert health.previous_value == pytest.approx(100.0)
    assert health.percent_change == pytest.approx(50.0)
    assert health.absolute_change == pytest.approx(50.0)


# ---------------------------------------------------------------------------
# Calendar duplicates
# ---------------------------------------------------------------------------
def _insert_calendar_row(db, event_id: str, event_key: str) -> None:
    db.conn.execute(
        "INSERT INTO calendar_events (event_id, source, event_name, currency, "
        "release_time_utc, status, updated_at, event_key) VALUES (?,?,?,?,?,?,?,?)",
        (
            event_id,
            "forexfactory",
            "Core CPI m/m",
            "USD",
            "2026-12-20T13:30:00Z",
            "released",
            "2026-12-20T13:30:05Z",
            event_key,
        ),
    )
    db.conn.commit()


def test_duplicate_calendar_events_are_detected(db, settings):
    _insert_calendar_row(db, "evt-1", "core-cpi-mom")
    _insert_calendar_row(db, "evt-2", "core-cpi-mom")
    _insert_calendar_row(db, "evt-3", "unemployment-rate")

    report = assess_data_quality(db, _scope(settings))
    assert report.calendar_events_total == 3
    assert report.calendar_duplicates == 1
    assert report.system_status == SYSTEM_DEGRADED


def test_no_duplicates_without_repeated_event_keys(db, settings):
    _insert_calendar_row(db, "evt-1", "core-cpi-mom")
    _insert_calendar_row(db, "evt-2", "unemployment-rate")

    report = assess_data_quality(db, _scope(settings))
    assert report.calendar_duplicates == 0


# ---------------------------------------------------------------------------
# Report shape
# ---------------------------------------------------------------------------
def test_report_to_dict_contains_every_series(db, settings):
    db.upsert_series_meta("ONE", {"title": "One", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("ONE", [_obs(1, 3.0)])

    report = assess_data_quality(db, _scope(settings, "ONE"))
    payload = report.toDict()

    assert payload["generated_at"].endswith("Z")
    assert [entry["series_id"] for entry in payload["series"]] == ["ONE"]
    assert payload["series"][0]["status"] == STATUS_HEALTHY
    assert payload["system_status"] == SYSTEM_HEALTHY
    assert isinstance(payload["notes"], list)
    assert report.to_dict() == payload


def test_empty_database_is_disconnected(db, settings):
    report = assess_data_quality(db, _scope(settings))
    assert report.system_status == SYSTEM_DISCONNECTED


def test_revised_series_are_reported(db, settings):
    db.upsert_series_meta("REV", {"title": "Rev", "units": "%", "frequency": "Monthly"})
    db.upsert_macro_observations("REV", [_obs(10, 1.0, "REV")])
    # A second vintage of the same observation date.
    db.upsert_macro_observations("REV", [_obs(10, 1.2, "REV")], vintage_date="2026-12-02")

    report = assess_data_quality(db, _scope(settings, "REV"))
    assert "REV" in report.revised_series
    assert report.series[0].revision_count == 1


def test_market_feeds_are_reported(db, settings):
    db.upsert_market_quotes(
        [
            {
                "symbol": "DX-Y.NYB",
                "name": "US Dollar Index",
                "proxy_for": "DXY",
                "value": 106.2,
                "as_of": "2026-12-28T00:00:00Z",
                "source": "yahoo",
            }
        ]
    )

    report = assess_data_quality(db, _scope(settings))
    assert report.market_feeds
    assert report.market_feeds[0]["proxy_for"] == "DXY"
    assert report.market_feeds[0]["as_of"] == "2026-12-28T00:00:00Z"


# ---------------------------------------------------------------------------
# Metadata validation
# ---------------------------------------------------------------------------
def test_validate_series_metadata_accepts_a_complete_meta(settings):
    result = validate_series_metadata(
        "CPIAUCSL",
        {
            "title": "Consumer Price Index",
            "units": "Index 1982-1984=100",
            "frequency": "Monthly",
            "observation_start": "1913-01-01",
            "observation_end": "2026-11-01",
        },
        settings,
    )

    assert result["valid"] is True
    assert result["issues"] == []
    assert result["frequency_normalized"] == "monthly"
    assert result["staleness_days"] == settings.data_staleness_days["monthly"]


def test_validate_series_metadata_flags_missing_frequency(settings):
    result = validate_series_metadata(
        "CPIAUCSL", {"title": "CPI", "units": "index"}, settings
    )
    assert result["valid"] is False
    assert "missing frequency" in result["issues"]


def test_validate_series_metadata_flags_broken_dates(settings):
    result = validate_series_metadata(
        "GDPC1",
        {
            "title": "Real GDP",
            "units": "chained 2017 USD",
            "frequency": "Quarterly",
            "observation_start": "2026-07-01",
            "observation_end": "1947-01-01",
        },
        settings,
    )
    assert result["valid"] is False
    assert "observation_start is after observation_end" in result["issues"]


def test_validate_series_metadata_warns_about_unknown_series(settings):
    result = validate_series_metadata(
        "NOT_A_SERIES",
        {"title": "X", "units": "%", "frequency": "Monthly"},
        settings,
    )
    assert result["known"] is False
    assert any("not part of the configured FRED registry" in w for w in result["warnings"])


def test_validate_series_metadata_rejects_invalid_ism_ids(settings):
    """The ISM PMI is consumed through the calendar, never through FRED."""
    for series_id in ("NAPMN", "NAPM", "NAPMNO", "ISRATIO"):
        result = validate_series_metadata(
            series_id,
            {"title": "ISM", "units": "index", "frequency": "Monthly"},
            settings,
        )
        assert result["known"] is False


# ---------------------------------------------------------------------------
# Incremental sync wiring - the pull window drives the staleness picture
# ---------------------------------------------------------------------------
class _CapturingHttp:
    """Fake HTTP client that records every request."""

    def __init__(self):
        self.calls = []

    def get_json(self, url, params=None, headers=None):
        self.calls.append((url, dict(params or {})))
        if "/series/observations" in url:
            return {"observations": [{"date": "2026-12-01", "value": "1.5"}]}
        return {"seriess": [{"title": "T", "units": "%", "frequency": "Monthly"}]}

    def get_text(self, url, params=None, headers=None):
        return None


def _fred_client(settings, http):
    from connectors.fred_client import FredClient

    return FredClient(api_key="test-key", settings=settings, http=http, offline=False)


def test_incremental_sync_requests_only_the_window(settings):
    from pipelines.sync_hub import _fetch_series

    http = _CapturingHttp()
    client = _fred_client(settings, http)
    _fetch_series(client, ["CPIAUCSL"], observation_start="2026-08-30")

    calls = [params for url, params in http.calls if "/series/observations" in url]
    assert calls
    assert calls[0]["observation_start"] == "2026-08-30"


def test_full_history_requests_everything(settings):
    from pipelines.sync_hub import _fetch_series

    http = _CapturingHttp()
    client = _fred_client(settings, http)
    _fetch_series(client, ["CPIAUCSL"], observation_start=None)

    calls = [params for url, params in http.calls if "/series/observations" in url]
    assert calls
    assert "observation_start" not in calls[0]
