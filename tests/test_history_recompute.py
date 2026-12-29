"""The recomputed history - the readings as they stood on a past date.

The stored assessment log holds one row per run, so on a fresh database the
health score history chart has a single point and the eight dimension trends
have nothing to draw.  The history is therefore **recomputed** over the stored
observations: the same engine, fed only the data that existed on a given day.

These tests are the guard on that: an as-of reading that can see the future, a
series that invents a point, a chart that is still empty, or a chart that
quietly presents a model estimate as an official history.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics import charts, history  # noqa: E402
from analytics.economic_condition import analyze_economy  # noqa: E402


# ---------------------------------------------------------------------------
# The as-of reading
# ---------------------------------------------------------------------------
def test_a_reading_can_be_evaluated_as_of_a_past_date(seeded_db, settings) -> None:
    """The engine can read the economy as it stood on a given day."""
    as_of = date(2023, 6, 30)
    assessment = analyze_economy(seeded_db, settings, as_of=as_of)
    assert 0.0 <= assessment.health_score <= 100.0
    assert assessment.dimensions


def test_an_as_of_reading_cannot_see_the_future(seeded_db, settings) -> None:
    """Only the observations published by the as-of day are visible."""
    as_of = date(2023, 6, 30)
    engine = charts  # placeholder to keep the import list honest
    assert engine is charts

    from analytics.economic_condition import EconomyConditionEngine

    reader = EconomyConditionEngine(seeded_db, settings, as_of=as_of)
    for series_id in ("CPIAUCSL", "UNRATE", "GDPC1"):
        rows = reader.history(series_id)
        assert rows, f"{series_id} should have history before the as-of date"
        for row in rows:
            assert str(row["obs_date"]) <= as_of.isoformat(), (
                "an as-of reading must not see an observation published later"
            )


def test_a_later_as_of_date_sees_more_evidence(seeded_db, settings) -> None:
    """The engine's own evidence grows with the date."""
    from analytics.economic_condition import EconomyConditionEngine

    early = EconomyConditionEngine(seeded_db, settings, as_of=date(2022, 6, 30))
    late = EconomyConditionEngine(seeded_db, settings, as_of=date(2026, 6, 30))
    assert len(late.history("CPIAUCSL")) > len(early.history("CPIAUCSL"))


# ---------------------------------------------------------------------------
# The recomputed series
# ---------------------------------------------------------------------------
def test_the_recomputed_series_carries_a_line(seeded_db, settings) -> None:
    """The series is a series, not a single point."""
    points = history.health_score_series(
        seeded_db, settings, start=date(2022, 1, 1), end=date(2026, 12, 31)
    )
    assert len(points) > 1
    for point in points:
        assert point["date"]
        assert 0.0 <= point["score"] <= 100.0
        assert point["condition"]
        assert point["direction"]


def test_every_point_carries_the_eight_dimensions(seeded_db, settings) -> None:
    points = history.health_score_series(
        seeded_db, settings, start=date(2023, 1, 1), end=date(2026, 12, 31)
    )
    assert points
    for point in points:
        assert set(point["dimensions"]) >= {
            "growth",
            "labor",
            "inflation",
            "consumer",
            "business",
            "monetary",
            "fiscal_trade",
            "stability",
        }


def test_the_points_are_in_order_and_dated(seeded_db, settings) -> None:
    points = history.health_score_series(
        seeded_db, settings, start=date(2023, 1, 1), end=date(2026, 12, 31)
    )
    dates = [point["date"] for point in points]
    assert dates == sorted(dates)
    for stamp in dates:
        date.fromisoformat(stamp)


def test_the_series_says_it_is_recomputed(seeded_db, settings) -> None:
    points = history.health_score_series(
        seeded_db, settings, start=date(2024, 1, 1), end=date(2026, 12, 31)
    )
    described = history.describe(points)
    assert described["method"] == "recomputed"
    assert described["points"] == len(points)
    assert "model estimate" in described["note"].lower()
    assert "not an official history" in described["note"].lower()


def test_the_dimension_series_covers_every_dimension(seeded_db, settings) -> None:
    series = history.dimension_series(
        seeded_db, settings, start=date(2024, 1, 1), end=date(2026, 12, 31)
    )
    assert set(series) == {
        "growth",
        "labor",
        "inflation",
        "consumer",
        "business",
        "monetary",
        "fiscal_trade",
        "stability",
    }
    for points in series.values():
        assert points
        for point in points:
            assert point["date"]
            assert point["value"] is not None


# ---------------------------------------------------------------------------
# The charts
# ---------------------------------------------------------------------------
def test_the_health_score_chart_carries_a_line(seeded_db) -> None:
    figure = charts.health_score_history(seeded_db, horizon="3Y")
    assert figure.data, "the health score history must not be empty"
    trace = figure.data[0]
    assert len(trace.x) > 1
    assert len(trace.x) == len(trace.y)


def test_the_chart_axis_carries_dates_not_timestamps(seeded_db) -> None:
    """The axis must read as dates, not as the time of day the row was written."""
    figure = charts.health_score_history(seeded_db, horizon="3Y")
    for value in figure.data[0].x:
        stamp = str(value)
        assert len(stamp) == 10 and stamp[4] == "-" and stamp[7] == "-", (
            f"the x axis must carry a date, not {stamp!r}"
        )


def test_the_dimension_chart_carries_eight_series(seeded_db) -> None:
    figure = charts.dimension_trends(seeded_db, horizon="3Y")
    assert len(figure.data) == 8
    for trace in figure.data:
        assert len(trace.x) > 1


def test_the_chart_says_how_it_was_built(seeded_db) -> None:
    figure = charts.health_score_history(seeded_db, horizon="3Y")
    subtitle = getattr(figure.layout.title, "subtitle", None)
    text = getattr(subtitle, "text", "") if subtitle is not None else ""
    assert "recomputed" in text.lower()
    assert "not an official history" in text.lower()


def test_the_history_never_claims_to_be_stored_assessments(seeded_db) -> None:
    """The stored assessment log is one point; the chart must not pretend."""
    figure = charts.health_score_history(seeded_db, horizon="3Y")
    subtitle = getattr(figure.layout.title, "subtitle", None)
    text = (getattr(subtitle, "text", "") if subtitle is not None else "").lower()
    assert "stored assessment" not in text
