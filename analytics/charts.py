"""Interactive chart layer for the Economist Hub terminal.

Every figure is built from **stored observations** - nothing is fabricated.
Each chart keeps the observation date and the source of every series so the
analyst can always trace a point back to the database.
"""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any, Sequence

import plotly.graph_objects as go

from config import FRED_LABELS, FRED_UNITS
from db.database import Database

LOGGER = logging.getLogger(__name__)

#: Institutional dark palette.
PALETTE = {
    "grid": "rgba(148,163,184,0.12)",
    "axis": "#64748b",
    "text": "#e2e8f0",
    "muted": "#94a3b8",
    "up": "#22c55e",
    "down": "#ef4444",
    "amber": "#f59e0b",
    "blue": "#38bdf8",
    "violet": "#a78bfa",
    "pink": "#f472b6",
    "teal": "#2dd4bf",
}

SERIES_COLOURS = [
    PALETTE["blue"],
    PALETTE["amber"],
    PALETTE["teal"],
    PALETTE["violet"],
    PALETTE["pink"],
    PALETTE["up"],
    PALETTE["down"],
]

LAYOUT = {
    "paper_bgcolor": "rgba(0,0,0,0)",
    "plot_bgcolor": "rgba(0,0,0,0)",
    "font": {"family": "Inter, Segoe UI, system-ui, sans-serif", "color": PALETTE["text"], "size": 12},
    # Room for the title band, the legend band and the axis labels: the three
    # never share the same pixels.
    "margin": {"l": 72, "r": 34, "t": 108, "b": 60},
    "hovermode": "x unified",
    "hoverlabel": {
        "bgcolor": "#0f172a",
        "font": {"color": "#e2e8f0", "size": 12},
        "bordercolor": "#334155",
        "align": "left",
    },
    "legend": {
        "orientation": "h",
        # The legend sits in its own band, below the title and above the plot.
        "yanchor": "top",
        "y": 0.90,
        "yref": "container",
        "xanchor": "left",
        "x": 0.012,
        "xref": "container",
        "bgcolor": "rgba(0,0,0,0)",
        "font": {"size": 11, "color": PALETTE["muted"]},
        "itemsizing": "constant",
        "traceorder": "normal",
    },
    "xaxis": {
        "gridcolor": PALETTE["grid"],
        "zerolinecolor": PALETTE["grid"],
        "linecolor": PALETTE["grid"],
        "tickfont": {"color": PALETTE["muted"]},
        "automargin": True,
        "showspikes": False,
        "rangeslider": {"visible": False},
    },
    "yaxis": {
        "gridcolor": PALETTE["grid"],
        "zerolinecolor": PALETTE["grid"],
        "linecolor": PALETTE["grid"],
        "tickfont": {"color": PALETTE["muted"]},
        "automargin": True,
        "title": {"standoff": 10},
    },
}

#: Selectable time horizons.  The window is applied to the *data*, so the axes,
#: the annotations and the tooltips are recomputed for the window that is
#: actually on screen - a stale range is never left behind.
HORIZONS: dict[str, int | None] = {
    "3M": 91,
    "6M": 182,
    "1Y": 365,
    "3Y": 1096,
    "5Y": 1827,
    "MAX": None,
}


def _slice(
    dates: Sequence[str], values: Sequence[float], horizon: str | None
) -> tuple[list[str], list[float]]:
    """Keep only the observations inside the requested horizon.

    The window is anchored to the newest observation of the series, so a
    series that stopped publishing is not silently emptied.
    """
    if not horizon or horizon == "MAX":
        return list(dates), list(values)
    days = HORIZONS.get(horizon)
    if not days or not dates:
        return list(dates), list(values)
    try:
        end = date.fromisoformat(str(dates[-1])[:10])
    except ValueError:
        return list(dates), list(values)
    cutoff = end - timedelta(days=days)
    kept_dates: list[str] = []
    kept_values: list[float] = []
    for obs_date, value in zip(dates, values):
        try:
            stamp = date.fromisoformat(str(obs_date)[:10])
        except ValueError:
            continue
        if stamp >= cutoff:
            kept_dates.append(obs_date)
            kept_values.append(value)
    if not kept_dates:
        # Nothing inside the window: keep the newest observation rather than
        # returning an empty chart.
        return [dates[-1]], [values[-1]]
    return kept_dates, kept_values


def _history(
    db: Database, series_id: str, horizon: str | None = "MAX"
) -> tuple[list[str], list[float]]:
    """Stored observations for one series, restricted to the horizon."""
    rows = db.macro_history(series_id)
    dates = [row["obs_date"] for row in rows if row.get("value") is not None]
    values = [float(row["value"]) for row in rows if row.get("value") is not None]
    return _slice(dates, values, horizon)


def _base_layout(
    title: str,
    y_title: str = "",
    *,
    subtitle: str = "",
    show_legend: bool = True,
    hovermode: str = "x unified",
    **kwargs: Any,
) -> dict[str, Any]:
    """The shared institutional layout.

    The title sits in the top band, the legend in the band below it and the
    plot underneath.  Each band is anchored to the container, so a long title
    can never push the legend over the axis or the annotations over the data.
    """
    layout = dict(LAYOUT)
    layout["margin"] = dict(LAYOUT["margin"])
    layout["hovermode"] = hovermode
    layout["title"] = {
        "text": title,
        "x": 0.012,
        "xanchor": "left",
        "xref": "container",
        "y": 0.985,
        "yanchor": "top",
        "yref": "container",
        "font": {"size": 15, "color": PALETTE["text"], "family": "Inter, Segoe UI, sans-serif"},
    }
    if subtitle:
        layout["title"]["subtitle"] = {
            "text": subtitle,
            "font": {"size": 11, "color": PALETTE["muted"]},
        }
    layout["legend"] = dict(LAYOUT["legend"])
    layout["showlegend"] = bool(show_legend)
    if not show_legend:
        layout["margin"]["t"] = 72
    if y_title:
        layout["yaxis"] = {
            **LAYOUT["yaxis"],
            "title": {"text": y_title, "font": {"size": 11, "color": PALETTE["muted"]}, "standoff": 10},
        }
    layout.update(kwargs)
    return layout


def _secondary_axis(title: str) -> dict[str, Any]:
    """A right-hand axis that never shares the gridlines of the left one."""
    return {
        "overlaying": "y",
        "side": "right",
        "showgrid": False,
        "zeroline": False,
        "title": {"text": title, "font": {"size": 11, "color": PALETTE["muted"]}, "standoff": 8},
        "tickfont": {"color": PALETTE["muted"], "size": 11},
        "automargin": True,
    }


def _slice_rows(
    rows: Sequence[dict[str, Any]], key: str, horizon: str | None
) -> list[dict[str, Any]]:
    """Filter timestamped rows down to the requested horizon."""
    if not horizon or horizon == "MAX" or not rows:
        return list(rows)
    days = HORIZONS.get(horizon)
    if not days:
        return list(rows)
    stamps: list[date | None] = []
    for row in rows:
        try:
            stamps.append(date.fromisoformat(str(row.get(key) or "")[:10]))
        except ValueError:
            stamps.append(None)
    usable = [stamp for stamp in stamps if stamp]
    if not usable:
        return list(rows)
    cutoff = max(usable) - timedelta(days=days)
    kept = [
        row
        for row, stamp in zip(rows, stamps)
        if stamp is not None and stamp >= cutoff
    ]
    return kept or list(rows[-1:])


def _rebase(values: Sequence[float]) -> list[float]:
    """Rebase a series to 100 at its first observation (for index comparison)."""
    if not values or values[0] == 0:
        return [float(v) for v in values]
    base = values[0]
    return [float(v) / base * 100.0 for v in values]


def _hover(name: str, unit: str = "") -> str:
    suffix = f" {unit}" if unit else ""
    return f"%{{x}}<br>{name}: %{{y:,.2f}}{suffix}<extra></extra>"


# ---------------------------------------------------------------------------
# Macro charts
# ---------------------------------------------------------------------------
def series_figure(
    db: Database,
    series_ids: Sequence[str],
    *,
    title: str = "",
    rebase: bool = False,
    y_title: str = "",
    subtitle: str = "",
    horizon: str = "MAX",
    series_filter: Sequence[str] | None = None,
) -> go.Figure:
    """Multi-series line chart from stored observations.

    ``series_filter`` selects which of the candidate series are plotted and
    ``horizon`` slices the data itself, so the axes, the annotations and the
    tooltips always describe exactly what is on screen.
    """
    wanted = set(series_filter) if series_filter else None
    figure = go.Figure()
    for index, series_id in enumerate(series_ids):
        if wanted is not None and series_id not in wanted:
            continue
        dates, values = _history(db, series_id, horizon)
        if not dates:
            continue
        label = FRED_LABELS.get(series_id, series_id)
        unit = FRED_UNITS.get(series_id, "")
        if rebase:
            values = _rebase(values)
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name=label,
                mode="lines",
                line={"width": 2, "color": SERIES_COLOURS[index % len(SERIES_COLOURS)]},
                hovertemplate=_hover(label, unit),
            )
        )
    layout = _base_layout(
        title or "Macro series",
        y_title,
        subtitle=subtitle or f"Window: {horizon}",
    )
    # The window is part of the figure's identity: changing it rescales the
    # chart instead of keeping a stale range.
    layout["uirevision"] = f"{horizon}|{'|'.join(series_ids)}|{rebase}"
    figure.update_layout(layout)
    return figure


def cpi_vs_core_pce(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Headline CPI against core PCE, rebased to 100."""
    figure = go.Figure()
    for index, series_id in enumerate(("CPIAUCSL", "PCEPILFE")):
        dates, values = _history(db, series_id, horizon)
        if not dates:
            continue
        label = FRED_LABELS.get(series_id, series_id)
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=_rebase(values),
                name=label,
                mode="lines",
                line={"width": 2, "color": SERIES_COLOURS[index]},
                hovertemplate=_hover(label, " (index, first = 100)"),
            )
        )
    figure.update_layout(
        _base_layout(
            "Headline CPI vs Core PCE",
            "Index (first observation = 100)",
            subtitle=f"Window: {horizon}",
        )
    )
    return figure


def gdp_vs_consumption(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Real GDP against real personal consumption."""
    figure = go.Figure()
    for index, series_id in enumerate(("GDPC1", "PCEC96")):
        dates, values = _history(db, series_id, horizon)
        if not dates:
            continue
        label = FRED_LABELS.get(series_id, series_id)
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name=label,
                mode="lines+markers",
                line={"width": 2, "color": SERIES_COLOURS[index]},
                hovertemplate=_hover(label, " bn"),
            )
        )
    figure.update_layout(
        _base_layout(
            "Real GDP vs Real Consumption",
            "USD bn (chained dollars)",
            subtitle=f"Window: {horizon}",
        )
    )
    return figure


def m2_vs_dxy(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """M2 money supply growth against the dollar index."""
    dates, values = _history(db, "M2SL", horizon)
    quotes = {q["proxy_for"]: q for q in db.market_quotes()}
    dxy = quotes.get("DXY")
    figure = go.Figure()
    if dates:
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name="M2 Money Supply",
                mode="lines",
                line={"width": 2, "color": PALETTE["blue"]},
                hovertemplate=_hover("M2", " bn"),
                yaxis="y",
            )
        )
    if dxy and dxy.get("as_of"):
        figure.add_trace(
            go.Scatter(
                x=[str(dxy["as_of"])[:10]],
                y=[dxy.get("value")],
                name=f"DXY (as of {str(dxy['as_of'])[:10]})",
                mode="markers+text",
                marker={"size": 12, "color": PALETTE["amber"]},
                text=[f"{float(dxy.get('value') or 0):.2f}"],
                textposition="top center",
                hovertemplate="DXY: %{y:.3f}<extra></extra>",
                yaxis="y2",
            )
        )
    layout = _base_layout(
        "M2 Money Supply vs US Dollar Index",
        "M2 (USD bn)",
        subtitle=f"Window: {horizon}",
    )
    layout["yaxis2"] = _secondary_axis("DXY index")
    figure.update_layout(layout)
    return figure


def fedfunds_vs_dxy(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Policy rate against the dollar index."""
    dates, values = _history(db, "FEDFUNDS", horizon)
    quotes = {q["proxy_for"]: q for q in db.market_quotes()}
    dxy = quotes.get("DXY")
    figure = go.Figure()
    if dates:
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name="Effective Fed Funds",
                mode="lines",
                line={"width": 2, "color": PALETTE["teal"]},
                hovertemplate=_hover("EFFR", " %"),
            )
        )
    if dxy and dxy.get("as_of"):
        figure.add_trace(
            go.Scatter(
                x=[str(dxy["as_of"])[:10]],
                y=[dxy.get("value")],
                name=f"DXY (as of {str(dxy['as_of'])[:10]})",
                mode="markers+text",
                marker={"size": 12, "color": PALETTE["amber"]},
                text=[f"{float(dxy.get('value') or 0):.2f}"],
                textposition="top center",
                hovertemplate="DXY: %{y:.3f}<extra></extra>",
                yaxis="y2",
            )
        )
    layout = _base_layout(
        "Fed Funds Rate vs US Dollar Index",
        "Effective fed funds (%)",
        subtitle=f"Window: {horizon}",
    )
    layout["yaxis2"] = _secondary_axis("DXY index")
    figure.update_layout(layout)
    return figure


def curve_figure(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """2Y and 10Y Treasury yields with the spread."""
    dates_2y, values_2y = _history(db, "DGS2", horizon)
    dates_10y, values_10y = _history(db, "DGS10", horizon)
    figure = go.Figure()
    if dates_2y:
        figure.add_trace(
            go.Scatter(
                x=dates_2y,
                y=values_2y,
                name="2Y Treasury",
                mode="lines",
                line={"width": 2, "color": PALETTE["blue"]},
                hovertemplate=_hover("2Y", " %"),
            )
        )
    if dates_10y:
        figure.add_trace(
            go.Scatter(
                x=dates_10y,
                y=values_10y,
                name="10Y Treasury",
                mode="lines",
                line={"width": 2, "color": PALETTE["amber"]},
                hovertemplate=_hover("10Y", " %"),
            )
        )
    if dates_2y and dates_10y and len(dates_2y) == len(dates_10y):
        spread = [ten - two for two, ten in zip(values_2y, values_10y)]
        figure.add_trace(
            go.Scatter(
                x=dates_2y,
                y=spread,
                name="2s10s spread",
                mode="lines",
                line={"width": 1.5, "color": PALETTE["violet"], "dash": "dot"},
                hovertemplate=_hover("2s10s", " pp"),
                yaxis="y2",
            )
        )
    layout = _base_layout(
        "US Treasury Curve: 2Y, 10Y and the 2s10s Spread",
        "Yield (%)",
        subtitle=f"Window: {horizon}",
    )
    layout["yaxis2"] = _secondary_axis("2s10s spread (pp)")
    figure.update_layout(layout)
    return figure


def recession_indicator_history(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Unemployment rate, initial claims and the 2s10s spread."""
    figure = go.Figure()
    dates, values = _history(db, "UNRATE", horizon)
    if dates:
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name="Unemployment rate",
                mode="lines",
                line={"width": 2, "color": PALETTE["blue"]},
                hovertemplate=_hover("UNRATE", " %"),
            )
        )
    dates, values = _history(db, "ICSA", horizon)
    if dates:
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name="Initial jobless claims",
                mode="lines",
                line={"width": 1.5, "color": PALETTE["amber"]},
                hovertemplate=_hover("ICSA", ""),
                yaxis="y2",
            )
        )
    layout = _base_layout(
        "Recession Risk Indicators",
        "Unemployment rate (%)",
        subtitle=f"Window: {horizon}",
    )
    layout["yaxis2"] = _secondary_axis("Initial claims")
    figure.update_layout(layout)
    return figure


# ---------------------------------------------------------------------------
# Intelligence history charts
# ---------------------------------------------------------------------------
def regime_timeline(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Historical USD regime score from the stored regime history."""
    rows = db.regime_history(limit=500) if hasattr(db, "regime_history") else []
    figure = go.Figure()
    if not rows:
        figure.add_annotation(
            text="No stored regime history yet - it is written on every sync.",
            showarrow=False,
            font={"color": PALETTE["muted"]},
        )
        figure.update_layout(_base_layout("USD Regime Timeline", "Regime score"))
        return figure

    rows = _slice_rows(sorted(rows, key=lambda r: r.get("recorded_at") or ""), "recorded_at", horizon)
    figure.add_trace(
        go.Scatter(
            x=[r.get("recorded_at") for r in rows],
            y=[r.get("regime_score") for r in rows],
            mode="lines+markers",
            line={"width": 2, "color": PALETTE["blue"]},
            marker={"size": 5},
            name="USD regime score",
            hovertemplate="%{x}<br>Regime score: %{y:.1f}<extra></extra>",
        )
    )
    for level, colour, label in ((60, PALETTE["up"], "Bullish"), (-60, PALETTE["down"], "Bearish")):
        figure.add_hline(y=level, line={"color": colour, "dash": "dash", "width": 1}, annotation_text=label)
    figure.update_layout(
        _base_layout(
            "USD Regime Timeline",
            "Regime score (-100..+100)",
            subtitle=f"Window: {horizon}",
        )
    )
    return figure


# ---------------------------------------------------------------------------
# The recomputed history
# ---------------------------------------------------------------------------
#: The titles of the eight dimensions, as the charts show them.
DIMENSION_TITLES = {
    "growth": "Growth",
    "labor": "Labor",
    "inflation": "Inflation",
    "consumer": "Consumer",
    "business": "Business",
    "monetary": "Monetary",
    "fiscal_trade": "Fiscal Trade",
    "stability": "Stability",
}

#: The recomputed history starts where the stored evidence is deep enough to
#: normalise a reading.  By 1995 every monthly core series carries at least a
#: decade of history, so the trailing windows the engine reads are full; the
#: series that begin later - the TIPS yield, the high-yield spread - are
#: reported as missing for the years before they exist, which lowers the
#: coverage of those points rather than being papered over.
HISTORY_FLOOR = date(1995, 1, 1)


def _recomputed_window(horizon: str) -> tuple[date, int]:
    """The first date and the sampling step for a horizon.

    The short horizons are sampled monthly.  The full window is sampled
    quarterly, because a reading recomputed for every month of thirty years
    costs more than the chart is worth.
    """
    days = HORIZONS.get(horizon)
    if days is None:
        return (HISTORY_FLOOR, 3)
    return (date.today() - timedelta(days=int(days)), 1)


def _recomputed_points(db: Database, horizon: str) -> list[dict[str, Any]]:
    """The recomputed history for a horizon, or an empty list."""
    from analytics import history as _history  # local: keeps the import graph flat

    try:
        start, months = _recomputed_window(horizon)
        return _history.health_score_series(
            db, None, start=start, end=date.today(), months=months
        )
    except Exception as exc:  # noqa: BLE001 - the chart must still render
        LOGGER.warning("Could not recompute the history for %s: %s", horizon, exc)
        return []


def _history_subtitle(points: Sequence[dict[str, Any]], horizon: str) -> str:
    """What the chart says about its own window and its own method."""
    if not points:
        return f"Window: {horizon}"
    step = "monthly" if _recomputed_window(horizon)[1] == 1 else "quarterly"
    return (
        f"Window: {horizon} · {points[0]['date']} to {points[-1]['date']} · {step}"
        " · recomputed over the stored observations (model estimate, not an "
        "official history)"
    )


def health_score_history(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Economic health score history.

    The stored assessment log holds one row per run, so on a fresh database it
    holds a single point and the chart has nothing to draw.  The history is
    therefore **recomputed** over the stored observations: the same engine,
    applied to the data as it stood on each date.  The chart says so, because a
    recomputed reading is a model estimate and not an official history.
    """
    figure = go.Figure()
    points = _recomputed_points(db, horizon)
    if not points:
        figure.add_annotation(
            text=(
                "The health score history could not be recomputed from the "
                "stored observations."
            ),
            showarrow=False,
            font={"color": PALETTE["muted"]},
        )
        figure.update_layout(_base_layout("Economic Health Score History", "Health score"))
        return figure

    figure.add_trace(
        go.Scatter(
            x=[point["date"] for point in points],
            y=[point["score"] for point in points],
            mode="lines+markers",
            line={"width": 2, "color": PALETTE["teal"]},
            marker={"size": 5},
            name="Economic health score",
            customdata=[
                [point["condition"], point["direction"], point["confidence"]]
                for point in points
            ],
            hovertemplate=(
                "%{x}<br>Health score: %{y:.1f}"
                "<br>%{customdata[0]} · %{customdata[1]}"
                "<br>Coverage: %{customdata[2]:.0%}<extra></extra>"
            ),
        )
    )
    figure.update_layout(
        _base_layout(
            "Economic Health Score History",
            "Health score (0-100)",
            subtitle=_history_subtitle(points, horizon),
        )
    )
    return figure


def dimension_trends(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """The eight economic dimensions over time.

    Recomputed over the stored observations, like the health score history:
    the stored assessment log alone cannot carry a line.
    """
    figure = go.Figure()
    points = _recomputed_points(db, horizon)
    if not points:
        figure.add_annotation(
            text="The dimension history could not be recomputed from the stored observations.",
            showarrow=False,
            font={"color": PALETTE["muted"]},
        )
        figure.update_layout(_base_layout("Eight Economic Dimensions Over Time", "Dimension score"))
        return figure

    keys: list[str] = []
    for point in points:
        for key in point.get("dimensions") or {}:
            if key not in keys:
                keys.append(key)
    for index, key in enumerate(keys):
        xs, ys = [], []
        for point in points:
            value = (point.get("dimensions") or {}).get(key)
            if value is None:
                continue
            xs.append(point["date"])
            ys.append(value)
        if not xs:
            continue
        figure.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                name=DIMENSION_TITLES.get(key, key.replace("_", " ").title()),
                mode="lines",
                line={"width": 1.8, "color": SERIES_COLOURS[index % len(SERIES_COLOURS)]},
                hovertemplate=f"{key}: %{{y:.1f}}<extra></extra>",
            )
        )
    figure.update_layout(
        _base_layout(
            "Eight Economic Dimensions Over Time",
            "Dimension score (0-100)",
            subtitle=_history_subtitle(points, horizon),
        )
    )
    return figure


def surprise_history(db: Database, *, horizon: str = "MAX") -> go.Figure:
    """Historical USD surprises with the direction colouring."""
    events = db.calendar_events(currency="USD", status="released")
    events = [e for e in events if e.get("surprise") is not None]
    events = _slice_rows(
        sorted(events, key=lambda e: e.get("release_time_utc") or ""), "release_time_utc", horizon
    )
    figure = go.Figure()
    if not events:
        figure.add_annotation(
            text="No released events with a surprise value yet.",
            showarrow=False,
            font={"color": PALETTE["muted"]},
        )
        figure.update_layout(_base_layout("Economic Surprise History", "Surprise %"))
        return figure

    bullish = [e for e in events if e.get("polarity_signal") == "bullish_usd"]
    bearish = [e for e in events if e.get("polarity_signal") == "bearish_usd"]
    inline = [
        e
        for e in events
        if e.get("polarity_signal") not in {"bullish_usd", "bearish_usd"}
    ]
    for group, colour, label in (
        (bullish, PALETTE["up"], "Bullish USD"),
        (bearish, PALETTE["down"], "Bearish USD"),
        (inline, PALETTE["muted"], "Inline"),
    ):
        if not group:
            continue
        figure.add_trace(
            go.Scatter(
                x=[e.get("release_time_utc") for e in group],
                y=[e.get("surprise_pct") if e.get("surprise_pct") is not None else e.get("surprise") for e in group],
                mode="markers",
                marker={"size": 8, "color": colour, "symbol": "circle"},
                name=label,
                customdata=[[e.get("event_name"), e.get("actual"), e.get("forecast")] for e in group],
                hovertemplate=(
                    "%{x}<br>%{customdata[0]}<br>Actual: %{customdata[1]}<br>"
                    "Forecast: %{customdata[2]}<br>Surprise: %{y:.2f}<extra></extra>"
                ),
            )
        )
    figure.update_layout(
        _base_layout(
            "Economic Surprise History (USD)",
            "Surprise (%)",
            subtitle=f"Window: {horizon}",
        )
    )
    return figure


def event_study_figure(
    db: Database, window_days: int = 20, *, horizon: str = "MAX"
) -> go.Figure:
    """Historical DXY reaction around the largest stored surprises."""
    quotes = {q["proxy_for"]: q for q in db.market_quotes()}
    events = db.calendar_events(currency="USD", status="released")
    events = [e for e in events if e.get("surprise") is not None]
    figure = go.Figure()
    if not events:
        figure.add_annotation(
            text="No released events available for an event study.",
            showarrow=False,
            font={"color": PALETTE["muted"]},
        )
        figure.update_layout(_base_layout("Event Study: DXY reaction", "Index"))
        return figure

    ordered = _slice_rows(
        sorted(events, key=lambda e: e.get("release_time_utc") or ""), "release_time_utc", horizon
    )
    figure.add_trace(
        go.Scatter(
            x=[e.get("release_time_utc") for e in ordered],
            y=[e.get("surprise") for e in ordered],
            mode="markers",
            marker={"size": 7, "color": PALETTE["amber"]},
            name="Surprise (actual - forecast)",
            hovertemplate="%{x}<br>Surprise: %{y:.2f}<extra></extra>",
        )
    )
    dxy = quotes.get("DXY")
    if dxy and dxy.get("as_of"):
        figure.add_trace(
            go.Scatter(
                x=[str(dxy["as_of"])[:10]],
                y=[dxy.get("value")],
                mode="markers+text",
                marker={"size": 11, "color": PALETTE["blue"]},
                text=[f"DXY {float(dxy.get('value') or 0):.2f}"],
                textposition="top center",
                name="DXY (latest observation)",
                hovertemplate="DXY: %{y:.3f}<extra></extra>",
                yaxis="y2",
            )
        )
    layout = _base_layout("Event Study: stored surprises vs the dollar", "Surprise")
    layout["yaxis2"] = {
        "overlaying": "y",
        "side": "right",
        "showgrid": False,
        "title": {"text": "DXY", "font": {"size": 11}},
        "tickfont": {"color": PALETTE["muted"]},
    }
    figure.update_layout(layout)
    return figure


def figure_to_csv_rows(figure: go.Figure) -> list[dict[str, Any]]:
    """Flatten a figure's traces into exportable rows (CSV export helper)."""
    rows: list[dict[str, Any]] = []
    for trace in figure.data:
        for x, y in zip(trace.x or [], trace.y or []):
            rows.append({"series": trace.name, "date": x, "value": y})
    return rows
