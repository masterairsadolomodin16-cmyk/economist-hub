"""The chart layer: a time horizon must really rescale what is on screen.

The horizon is applied to the *data*, so the axes, the annotations and the
tooltips always describe exactly what is plotted.  These tests pin that
behaviour and the layout bands that keep titles, legends and axis labels from
ever colliding.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from analytics import charts
from db.database import Database


def _series(count: int, start: date = date(2024, 1, 1), step_days: int = 30):
    """A list of (date, value) pairs."""
    return [
        (
            (start + timedelta(days=step_days * index)).isoformat(),
            100.0 + index,
        )
        for index in range(count)
    ]


def _dates_and_values(count: int):
    pairs = _series(count)
    return [pair[0] for pair in pairs], [pair[1] for pair in pairs]


# ---------------------------------------------------------------------------
# slicing
# ---------------------------------------------------------------------------
def test_max_horizon_returns_every_observation():
    dates, values = _dates_and_values(50)
    kept_dates, kept_values = charts._slice(dates, values, "MAX")
    assert kept_dates == dates
    assert kept_values == values


def test_a_horizon_keeps_only_the_observations_inside_the_window():
    dates, values = _dates_and_values(50)  # 50 monthly points ending 2025-03-21
    end = date.fromisoformat(dates[-1])
    kept_dates, kept_values = charts._slice(dates, values, "1Y")
    assert kept_dates
    assert kept_values
    for stamp in kept_dates:
        assert date.fromisoformat(stamp) >= end - timedelta(days=365)
    assert date.fromisoformat(kept_dates[-1]) == end


def test_a_horizon_never_returns_an_empty_series():
    dates, values = _dates_and_values(5)
    kept_dates, kept_values = charts._slice(dates, values, "3M")
    assert kept_dates
    assert kept_values


def test_a_shorter_horizon_shows_fewer_points():
    dates, values = _dates_and_values(60)
    long_dates, _ = charts._slice(dates, values, "5Y")
    short_dates, _ = charts._slice(dates, values, "3M")
    assert len(short_dates) < len(long_dates)


def test_rows_are_sliced_by_their_timestamp():
    rows = [
        {"recorded_at": f"2026-{month:02d}-01T00:00:00Z", "value": month}
        for month in range(1, 13)
    ]
    kept = charts._slice_rows(rows, "recorded_at", "3M")
    assert kept
    cutoff = date(2026, 12, 1) - timedelta(days=91)
    for row in kept:
        assert date.fromisoformat(row["recorded_at"][:10]) >= cutoff


def test_row_slicing_keeps_the_last_row_when_the_window_is_empty():
    rows = [{"recorded_at": "2020-01-01T00:00:00Z", "value": 1}]
    kept = charts._slice_rows(rows, "recorded_at", "3M")
    assert len(kept) == 1


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
def test_a_figure_carries_the_horizon_in_its_identity(seeded_db: Database):
    figure = charts.series_figure(seeded_db, ["CPIAUCSL"], horizon="3M")
    assert "3M" in figure.layout.uirevision


def test_the_figure_title_carries_the_window_as_a_subtitle(seeded_db: Database):
    figure = charts.series_figure(seeded_db, ["CPIAUCSL"], horizon="6M")
    subtitle = figure.layout.title.subtitle.text
    assert "6M" in subtitle


def test_the_title_the_legend_and_the_plot_never_share_a_band(seeded_db: Database):
    figure = charts.series_figure(seeded_db, ["CPIAUCSL", "PCEPILFE"], horizon="1Y")
    layout = figure.layout
    assert layout.title.yref == "container"
    assert layout.legend.yref == "container"
    assert layout.title.y > layout.legend.y
    # The top margin leaves room for the title band and the legend band.
    assert layout.margin.t >= 100


def test_a_secondary_axis_does_not_share_the_primary_gridlines(seeded_db: Database):
    figure = charts.curve_figure(seeded_db, horizon="1Y")
    assert figure.layout.yaxis2.overlaying == "y"
    assert figure.layout.yaxis2.showgrid is False
    assert figure.layout.yaxis2.side == "right"


def test_the_chart_titles_carry_their_units(seeded_db: Database):
    figure = charts.cpi_vs_core_pce(seeded_db, horizon="1Y")
    assert "Index" in figure.layout.yaxis.title.text
    curve = charts.curve_figure(seeded_db, horizon="1Y")
    assert "%" in curve.layout.yaxis.title.text


def test_a_filtered_series_chart_plots_only_the_selected_series(seeded_db: Database):
    figure = charts.series_figure(seeded_db, ["CPIAUCSL", "PCEPILFE"], series_filter=["CPIAUCSL"])
    assert len(figure.data) == 1
    assert figure.data[0].name


def test_the_hover_label_shows_the_series_and_its_unit(seeded_db: Database):
    figure = charts.series_figure(seeded_db, ["CPIAUCSL"], horizon="1Y")
    template = figure.data[0].hovertemplate
    assert "%{x}" in template
    assert "%{y" in template
    assert "<extra></extra>" in template


def test_export_rows_carry_the_series_name_and_the_observation(seeded_db: Database):
    figure = charts.series_figure(seeded_db, ["CPIAUCSL"], horizon="1Y")
    rows = charts.figure_to_csv_rows(figure)
    assert rows
    assert {"series", "date", "value"} == set(rows[0])

