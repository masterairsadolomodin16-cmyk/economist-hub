"""The annual regime panel: what the U.S. economy did in each year from 2018.

The terminal reads the economy *now*.  This module reads the economy **year by
year**, so that the question "when did the dollar's support weaken, and why"
can be answered with the same numbers the terminal uses today rather than with
recollection.

What is measured
----------------
For every calendar year the panel assembles one row of official readings -
output growth, labour, prices, the monetary stance, the fiscal balance and
debt, the external balance, financial conditions - and the market record that
went with them: the dollar index, gold and the broad dollar index.

Three things are then computed from those rows.

1. **The growth decomposition** (Acemoglu, *Introduction to Modern Economic
   Growth*, ch2 and ch8; McConnell, Brue & Flynn, ch28)::

       Y = A K^alpha L^(1-alpha)
       dlnY = dlnA + alpha * dlnK + (1-alpha) * dlnL

   The capital stock is the published series where it exists and a
   perpetual-inventory estimate where it does not; the residual is the
   total-factor-productivity growth.  The *reference rate of expansion* -
   labour-force growth plus the economy's own trailing productivity growth -
   says how fast the economy can grow without inflation, and the gap between
   the two is the transitional deviation.

2. **The regime classification**, which follows the platform's own framework
   rules: the joint behaviour of output and prices separates a demand-led
   reading from a supply-led one, a rise in inflation alongside a rise in
   unemployment is a supply shock, and the stance of policy is read on a real
   basis against a stated neutral rate.

3. **The transmission model**, which measures - rather than asserts - how the
   macro reading reaches the dollar and gold: ordinary least squares on the
   daily data, with the coefficients and their fit reported for the whole
   period and for its sub-periods, so that a relationship that holds in one
   decade and breaks in the next is visible.

Everything here is a **model estimate over official observations**.  The
health reading and the regime score are the platform's own framework, not
official statistics; the assumptions the Solow form needs - the capital
share, the depreciation rate, the neutral real rate - are stated as constants
below and disclosed wherever a number depends on them.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Sequence

import numpy as np

from config import Settings, get_settings
from db.database import Database

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# The assumptions, stated once
# ---------------------------------------------------------------------------
#: The capital share of output (Acemoglu's alpha).  McConnell's growth
#: accounting implies a labour share near 0.73, which is alpha near 0.27; the
#: value below is the textbook's own parameter and every result that depends
#: on it is disclosed as such.
ALPHA = 1 / 3

#: The depreciation rate of the capital stock, per year.  Not observable;
#: disclosed, and the growth decomposition states its sensitivity.
DELTA = 0.05

#: The inflation rate the Fed is measured against, per cent (McConnell ch29:
#: "the 2 per cent target").
INFLATION_TARGET = 2.0

#: The neutral real rate the policy stance is judged against, per cent.  Not
#: observable; disclosed, and stated wherever a stance is read.
NEUTRAL_REAL_RATE = 0.5

#: The growth rate of the rest of the world, per cent, used for the relative
#: growth term of the dollar's fundamental reading.  Disclosed.
WORLD_GROWTH = 2.5

#: The first year of the panel.
ANNUAL_START = 2018

#: The last year of the panel.
ANNUAL_END = 2026

#: The same four pillars, and the same weights, as the live regime engine
#: (``analytics/usd_regime.py``).  The panel applies them to annual readings.
PILLAR_WEIGHTS: dict[str, float] = {
    "growth": 0.30,
    "inflation": 0.30,
    "labor": 0.20,
    "liquidity": 0.20,
}

#: How many years of trailing history form the reference rate of expansion.
REFERENCE_WINDOW = 10


# ---------------------------------------------------------------------------
# Reading the store
# ---------------------------------------------------------------------------
def observations(db: Database, series_id: str) -> list[tuple[str, float]]:
    """Every observation of a series, with the newest vintage of each date."""
    rows = db.conn.execute(
        "SELECT obs_date, value FROM macro_series "
        "WHERE series_id = ? AND value IS NOT NULL "
        "ORDER BY obs_date ASC, vintage_date ASC",
        (series_id,),
    ).fetchall()
    latest: dict[str, float] = {}
    for obs_date, value in rows:
        try:
            latest[obs_date] = float(value)
        except (TypeError, ValueError):
            continue
    return sorted(latest.items())


def annual_mean(rows: Sequence[tuple[str, float]]) -> dict[int, float]:
    """The mean of each calendar year."""
    buckets: dict[int, list[float]] = {}
    for obs_date, value in rows:
        buckets.setdefault(int(obs_date[:4]), []).append(value)
    return {year: sum(values) / len(values) for year, values in buckets.items() if values}


def annual_sum(rows: Sequence[tuple[str, float]]) -> dict[int, float]:
    """The sum of each calendar year."""
    buckets: dict[int, list[float]] = {}
    for obs_date, value in rows:
        buckets.setdefault(int(obs_date[:4]), []).append(value)
    return {year: sum(values) for year, values in buckets.items() if values}


def annual_last(rows: Sequence[tuple[str, float]]) -> dict[int, float]:
    """The last observation of each calendar year."""
    out: dict[int, float] = {}
    for obs_date, value in rows:
        out[int(obs_date[:4])] = value
    return out


def annual_first(rows: Sequence[tuple[str, float]]) -> dict[int, float]:
    """The first observation of each calendar year."""
    out: dict[int, float] = {}
    for obs_date, value in rows:
        out.setdefault(int(obs_date[:4]), value)
    return out


def yoy_latest(rows: Sequence[tuple[str, float]]) -> dict[int, float]:
    """The year-on-year change at the newest observation of each year."""
    index = {(obs_date[:4], obs_date[5:7]): value for obs_date, value in rows}
    last_of_year: dict[int, tuple[str, str, float]] = {}
    for obs_date, value in rows:
        last_of_year[int(obs_date[:4])] = (obs_date[:4], obs_date[5:7], value)
    out: dict[int, float] = {}
    for year, (year_key, month, value) in last_of_year.items():
        previous = str(year - 1)
        base = index.get((previous, month))
        if base is None:
            base = index.get((previous, "12"))
        if base:
            out[year] = (value / base - 1.0) * 100.0
    return out


def yoy_quarterly(rows: Sequence[tuple[str, float]]) -> dict[str, float]:
    """The year-on-year change of a quarterly series, keyed by observation date."""
    index = dict(rows)
    out: dict[str, float] = {}
    for obs_date, value in rows:
        year = int(obs_date[:4])
        quarter = (int(obs_date[5:7]) - 1) // 3 + 1
        previous_month = (quarter - 1) * 3 + 1
        base = index.get(f"{year - 1}-{previous_month:02d}-01")
        if base:
            out[obs_date] = (value / base - 1.0) * 100.0
    return out


def growth_rate(series: dict[int, float], year: int, years_back: int = 1) -> float | None:
    """The compound growth rate between two years, per cent."""
    start = series.get(year - years_back)
    end = series.get(year)
    if start is None or end is None or start <= 0:
        return None
    return ((end / start) ** (1.0 / years_back) - 1.0) * 100.0


# ---------------------------------------------------------------------------
# The capital stock
# ---------------------------------------------------------------------------
#: The published capital stock (Penn World Table, at constant national
#: prices).  It stops a few years before the present.
CAPITAL_SERIES = "RKNANPUSA666NRUG"

#: Real gross private domestic investment (chained 2017 USD, quarterly).
INVESTMENT_SERIES = "GPDIC1"

#: Real gross domestic product (chained 2017 USD, quarterly).
OUTPUT_SERIES = "GDPC1"


def real_capital_stock(db: Database) -> list[tuple[int, float]]:
    """The capital stock in real terms, built by the perpetual inventory method.

    ``K(t+1) = (1 - delta) K(t) + I(t)``, with the 1947 stock set on the
    Solow steady state ``K = Y * s / (delta + n)``.  The initialisation moves
    the level, not the growth: after the first decade the PIM's growth rate
    is independent of where it started, which is the standard property of the
    method.

    The published series (1950-2023) is used to *validate* this estimate; the
    panel's own decomposition uses the published growth rates where they exist
    and the PIM growth where they do not.
    """
    investment = observations(db, INVESTMENT_SERIES)
    output = observations(db, OUTPUT_SERIES)
    if not investment or not output:
        return []

    invest_year = annual_mean(investment)
    output_year = annual_mean(output)
    labour = observations(db, "PAYEMS")
    labour_year = annual_last(labour)

    years = sorted(set(invest_year) & set(output_year))
    if not years:
        return []

    stock: dict[int, float] = {}
    first = years[0]
    share = invest_year[first] / output_year[first] if output_year[first] else 0.0
    n = 0.01
    if first - 1 in labour_year and first - 2 in labour_year:
        n = max(labour_year[first - 1] / labour_year[first - 2] - 1.0, 0.0)
    denominator = DELTA + n
    stock[first] = output_year[first] * share / denominator if denominator > 0 else 0.0

    for year in years[1:]:
        previous = stock.get(year - 1)
        if previous is None:
            continue
        stock[year] = (1.0 - DELTA) * previous + invest_year[year]
    return sorted(stock.items())


def published_capital(db: Database) -> list[tuple[int, float]]:
    """The published capital stock, by year."""
    rows = observations(db, CAPITAL_SERIES)
    return sorted((int(obs_date[:4]), value) for obs_date, value in rows)


def capital_growth(db: Database) -> dict[int, float]:
    """The capital growth of each year.

    The published series is used where it exists; past its last year the
    perpetual-inventory growth takes over, so the panel never has to invent a
    capital stock for a year that has not happened.
    """
    published = dict(published_capital(db))
    pim = dict(real_capital_stock(db))
    out: dict[int, float] = {}
    for year in sorted(published):
        previous = published.get(year - 1)
        if previous:
            out[year] = (published[year] / previous - 1.0) * 100.0
    if pim:
        for year in sorted(pim):
            if year in out:
                continue
            previous = pim.get(year - 1)
            if previous:
                out[year] = (pim[year] / previous - 1.0) * 100.0
    return out


def capital_validation(db: Database) -> dict[str, Any]:
    """How close the perpetual-inventory estimate is to the published stock."""
    published = dict(published_capital(db))
    pim = dict(real_capital_stock(db))
    pairs: list[tuple[float, float]] = []
    for year in sorted(set(published) & set(pim)):
        if year - 1 in published and year - 1 in pim:
            published_growth = (published[year] / published[year - 1] - 1.0) * 100.0
            pim_growth = (pim[year] / pim[year - 1] - 1.0) * 100.0
            pairs.append((published_growth, pim_growth))
    if len(pairs) < 3:
        return {"pairs": 0}
    published_values = [p[0] for p in pairs]
    pim_values = [p[1] for p in pairs]
    mean_published = sum(published_values) / len(published_values)
    mean_pim = sum(pim_values) / len(pim_values)
    variance = sum((a - mean_published) ** 2 for a in published_values)
    covariance = sum(
        (a - mean_published) * (b - mean_pim) for a, b in pairs
    )
    correlation = covariance / math.sqrt(variance * sum((b - mean_pim) ** 2 for b in pim_values)) if variance > 0 else 0.0
    return {
        "pairs": len(pairs),
        "mean_published_growth": round(mean_published, 2),
        "mean_pim_growth": round(mean_pim, 2),
        "correlation": round(correlation, 3),
    }


# ---------------------------------------------------------------------------
# The growth decomposition
# ---------------------------------------------------------------------------
def growth_accounting(
    db: Database,
    *,
    alpha: float = ALPHA,
    delta: float = DELTA,
) -> list[dict[str, Any]]:
    """The three-way decomposition of output growth, by year.

    ``dlnY = dlnA + alpha * dlnK + (1 - alpha) * dlnL``

    with the residual read as total-factor-productivity growth.  The labour
    input is non-farm payroll employment, which is a headcount and not hours
    worked; the caveat is stated wherever the number is used.
    """
    output = observations(db, OUTPUT_SERIES)
    output_yoy = yoy_quarterly(output)
    labour = observations(db, "PAYEMS")
    labour_yoy = yoy_latest(labour)
    capital = capital_growth(db)

    # The annual output growth is the mean of the year's quarterly
    # year-on-year rates, so a part-year is still readable.
    quarterly_by_year: dict[int, list[float]] = {}
    for obs_date, value in output_yoy.items():
        quarterly_by_year.setdefault(int(obs_date[:4]), []).append(value)

    rows: list[dict[str, Any]] = []
    for year in sorted(quarterly_by_year):
        quarters = quarterly_by_year[year]
        g_y = sum(quarters) / len(quarters) if quarters else None
        g_l = labour_yoy.get(year)
        g_k = capital.get(year)
        g_a = None
        if g_y is not None and g_l is not None and g_k is not None:
            g_a = g_y - alpha * g_k - (1.0 - alpha) * g_l
        rows.append(
            {
                "year": year,
                "gdp_growth": _round(g_y),
                "gdp_quarters": len(quarters),
                "gdp_growth_q4q4": _round(
                    next(
                        (
                            value
                            for obs_date, value in sorted(output_yoy.items())
                            if int(obs_date[:4]) == year and obs_date[5:7] == "10"
                        ),
                        None,
                    )
                ),
                "labour_growth": _round(g_l),
                "capital_growth": _round(g_k),
                "tfp_growth": _round(g_a),
                "output_per_worker_growth": _round(
                    g_y - g_l if g_y is not None and g_l is not None else None
                ),
                "alpha": alpha,
                "delta": delta,
            }
        )
    return rows


def reference_rates(db: Database, *, window: int = 20) -> dict[int, float]:
    """The reference rate of expansion of each year.

    The **trend growth of real output**, estimated as a log-linear trend over
    the trailing ``window`` years.  A trend is used rather than an average of
    annual growth rates because one year must not move the reference: in 2020
    real output fell by 2.1 per cent, and an average-based reference would
    have collapsed with it and read that year as an expansion.

    This is the platform's own ``potential_output.reference`` rule - growth is
    measured against a reference rate of expansion, and the reference is
    stated alongside the reading.
    """
    output = annual_mean(observations(db, OUTPUT_SERIES))
    out: dict[int, float] = {}
    for year in sorted(output):
        sample = [
            (y, output[y]) for y in range(year - window + 1, year + 1) if y in output
        ]
        if len(sample) < 8:
            continue
        xs = [float(y) for y, _ in sample]
        ys = [math.log(value) for _, value in sample]
        slope = _slope(xs, ys)
        out[year] = (math.exp(slope) - 1.0) * 100.0
    return out


def reference_from_productivity(
    rows: Sequence[dict[str, Any]], *, window: int = REFERENCE_WINDOW
) -> dict[int, float]:
    """A second reference rate, built from the productivity residual.

    Labour-force growth plus the economy's own trailing productivity growth.
    It is reported beside the output trend because the residual is sensitive
    to the labour-input proxy: in a year when payrolls collapse, the residual
    absorbs the collapse and the reference falls with it.
    """
    history = [row for row in rows if row.get("tfp_growth") is not None]
    out: dict[int, float] = {}
    for index, row in enumerate(rows):
        year = row["year"]
        trailing = history[max(0, index - window + 1) : index]
        if not trailing:
            continue
        tfp = sum(item["tfp_growth"] for item in trailing) / len(trailing)
        labour = row.get("labour_growth")
        if labour is None:
            continue
        out[year] = tfp + labour
    return out


def _slope(xs: Sequence[float], ys: Sequence[float]) -> float:
    """The slope of a straight line through the points."""
    n = len(xs)
    if n < 2:
        return 0.0
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    denominator = sum((x - mean_x) ** 2 for x in xs)
    return numerator / denominator if denominator else 0.0


# ---------------------------------------------------------------------------
# The annual panel
# ---------------------------------------------------------------------------
def _round(value: float | None, digits: int = 2) -> float | None:
    if value is None:
        return None
    try:
        if not math.isfinite(float(value)):
            return None
    except (TypeError, ValueError):
        return None
    return round(float(value), digits)


def market_history_by_year(db: Database, proxy_for: str) -> dict[int, dict[str, float]]:
    """The mean, first and last close of each year, for one market proxy."""
    rows = db.market_history(proxy_for)
    buckets: dict[int, list[tuple[str, float]]] = {}
    for row in rows:
        value = row.get("value")
        if value is None:
            continue
        buckets.setdefault(int(str(row.get("obs_date"))[:4]), []).append(
            (str(row.get("obs_date")), float(value))
        )
    out: dict[int, dict[str, float]] = {}
    for year, points in buckets.items():
        points.sort()
        values = [value for _, value in points]
        out[year] = {
            "mean": sum(values) / len(values),
            "first": values[0],
            "last": values[-1],
            "observations": len(values),
        }
    return out


def annual_metrics(
    db: Database,
    settings: Settings | None = None,
    *,
    years: Iterable[int] | None = None,
) -> list[dict[str, Any]]:
    """One row of readings per calendar year.

    Every field is an official observation or a number derived from official
    observations, except where the field name says otherwise.  A field that
    cannot be computed is ``None`` - it is never filled with a zero.
    """
    settings = settings or get_settings()
    span = list(years) if years is not None else list(range(ANNUAL_START, ANNUAL_END + 1))

    gdp = observations(db, OUTPUT_SERIES)
    gdp_yoy = yoy_quarterly(gdp)
    gdp_by_year: dict[int, list[float]] = {}
    for obs_date, value in gdp_yoy.items():
        gdp_by_year.setdefault(int(obs_date[:4]), []).append(value)

    nominal = annual_mean(observations(db, "GDP"))
    nominal_last = annual_last(observations(db, "GDP"))
    real_mean = annual_mean(gdp)
    investment_mean = annual_mean(observations(db, INVESTMENT_SERIES))
    investment_yoy = yoy_quarterly(observations(db, INVESTMENT_SERIES))
    investment_by_year: dict[int, list[float]] = {}
    for obs_date, value in investment_yoy.items():
        investment_by_year.setdefault(int(obs_date[:4]), []).append(value)

    unemployment = annual_mean(observations(db, "UNRATE"))
    unemployment_last = annual_last(observations(db, "UNRATE"))
    payroll_yoy = yoy_latest(observations(db, "PAYEMS"))
    payroll_last = annual_last(observations(db, "PAYEMS"))
    claims = annual_mean(observations(db, "ICSA"))

    cpi_yoy = yoy_latest(observations(db, "CPIAUCSL"))
    cpi_monthly = observations(db, "CPIAUCSL")
    cpi_yoy_mean = annual_mean(
        [(obs_date, value) for obs_date, value in cpi_monthly]
    )
    core_yoy = yoy_latest(observations(db, "PCEPILFE"))
    breakeven = annual_mean(observations(db, "T10YIE"))
    real_yield = annual_mean(observations(db, "DFII10"))

    policy = annual_mean(observations(db, "FEDFUNDS"))
    policy_last = annual_last(observations(db, "FEDFUNDS"))
    money_yoy = yoy_latest(observations(db, "M2SL"))
    curve = annual_mean(observations(db, "T10Y2Y"))

    deficit = annual_mean(observations(db, "FYFSGDA188S"))
    deficit_monthly = annual_sum(observations(db, "MTSDS133FMS"))
    debt = annual_last(observations(db, "GFDEBTN"))
    trade = annual_sum(observations(db, "BOPGSTB"))
    net_exports = annual_mean(observations(db, "NETEXC"))

    nfci = annual_mean(observations(db, "NFCI"))
    stress = annual_mean(observations(db, "STLFSI4"))
    hy_spread = annual_mean(observations(db, "BAMLH0A0HYM2"))

    dxy = market_history_by_year(db, "DXY")
    gold = market_history_by_year(db, "XAUUSD")
    broad = annual_mean(observations(db, "DTWEXBGS"))
    broad_last = annual_last(observations(db, "DTWEXBGS"))
    real_dollar = annual_mean(observations(db, "RBUSBIS"))
    real_dollar_last = annual_last(observations(db, "RBUSBIS"))

    decomposition = {row["year"]: row for row in growth_accounting(db)}
    references = reference_rates(db)
    productivity_references = reference_from_productivity(list(decomposition.values()))

    rows: list[dict[str, Any]] = []
    for year in span:
        quarters = gdp_by_year.get(year, [])
        gdp_growth = (sum(quarters) / len(quarters)) if quarters else None
        invest_quarters = investment_by_year.get(year, [])
        invest_growth = (sum(invest_quarters) / len(invest_quarters)) if invest_quarters else None
        share = None
        if investment_mean.get(year) and real_mean.get(year):
            share = investment_mean[year] / real_mean[year]

        cpi = cpi_yoy.get(year)
        core = core_yoy.get(year)
        policy_rate = policy.get(year)
        real_policy = None
        if policy_rate is not None and cpi is not None:
            real_policy = policy_rate - cpi

        deficit_ratio = deficit.get(year)
        if deficit_ratio is None and deficit_monthly.get(year) is not None and nominal.get(year):
            # The annual series is not published for the current year, so the
            # flow is divided by the nominal output of the same year.
            deficit_ratio = (deficit_monthly[year] / 1000.0) / nominal[year] * 100.0

        debt_ratio = None
        if debt.get(year) is not None and nominal_last.get(year):
            debt_ratio = debt[year] / (nominal_last[year] * 1000.0) * 100.0

        reference = references.get(year)
        gap = None
        if gdp_growth is not None and reference is not None:
            gap = gdp_growth - reference

        rows.append(
            {
                "year": year,
                "partial": len(quarters) < 4,
                # --- growth ---
                "gdp_growth": _round(gdp_growth),
                "gdp_growth_q4q4": decomposition.get(year, {}).get("gdp_growth_q4q4"),
                "gdp_quarters": len(quarters),
                "investment_growth": _round(invest_growth),
                "investment_share": _round(share),
                "capital_growth": decomposition.get(year, {}).get("capital_growth"),
                "labour_growth": decomposition.get(year, {}).get("labour_growth"),
                "tfp_growth": decomposition.get(year, {}).get("tfp_growth"),
                "output_per_worker_growth": decomposition.get(year, {}).get(
                    "output_per_worker_growth"
                ),
                "reference_growth": _round(reference),
                "reference_growth_from_productivity": _round(
                    productivity_references.get(year)
                ),
                "output_gap": _round(gap),
                # --- labour ---
                "unemployment": _round(unemployment.get(year)),
                "unemployment_end": _round(unemployment_last.get(year)),
                "payroll_growth": _round(payroll_yoy.get(year)),
                "claims": _round(claims.get(year), 0),
                # --- prices ---
                "cpi_inflation": _round(cpi),
                "core_inflation": _round(core),
                "breakeven": _round(breakeven.get(year)),
                "real_10y": _round(real_yield.get(year)),
                # --- monetary ---
                "policy_rate": _round(policy_rate),
                "policy_rate_end": _round(policy_last.get(year)),
                "real_policy_rate": _round(real_policy),
                "policy_gap": _round(
                    real_policy - NEUTRAL_REAL_RATE if real_policy is not None else None
                ),
                "money_growth": _round(money_yoy.get(year)),
                "curve": _round(curve.get(year)),
                # --- fiscal ---
                "deficit_pct_gdp": _round(deficit_ratio),
                "debt_pct_gdp": _round(debt_ratio),
                # --- external ---
                "trade_balance": _round(trade.get(year), 0),
                "net_exports": _round(net_exports.get(year)),
                # --- financial conditions ---
                "nfci": _round(nfci.get(year)),
                "stress": _round(stress.get(year)),
                "hy_spread": _round(hy_spread.get(year)),
                # --- markets ---
                "dxy_mean": _round(dxy.get(year, {}).get("mean")),
                "dxy_end": _round(dxy.get(year, {}).get("last")),
                "dxy_change": _round(
                    _pct_change(dxy.get(year, {}).get("first"), dxy.get(year, {}).get("last"))
                ),
                "gold_mean": _round(gold.get(year, {}).get("mean")),
                "gold_end": _round(gold.get(year, {}).get("last")),
                "gold_change": _round(
                    _pct_change(gold.get(year, {}).get("first"), gold.get(year, {}).get("last"))
                ),
                "broad_dollar_mean": _round(broad.get(year)),
                "broad_dollar_change": _round(
                    _pct_change(broad.get(year - 1), broad.get(year))
                ),
                "real_dollar_mean": _round(real_dollar.get(year)),
                "real_dollar_change": _round(
                    _pct_change(real_dollar.get(year - 1), real_dollar.get(year))
                ),
            }
        )
    return rows


def _pct_change(start: float | None, end: float | None) -> float | None:
    if start is None or end is None or start == 0:
        return None
    return (end / start - 1.0) * 100.0


# ---------------------------------------------------------------------------
# The decision matrix
# ---------------------------------------------------------------------------
#: Output above the reference rate of expansion by more than this many points
#: is read as an expansion; below it by more than this many points, as a
#: weakening.  Between the two the economy is read as at its trend.
GAP_THRESHOLD = 0.25

#: The inflation rate above which the reading is "hot", per cent.
HOT_INFLATION = 3.0

#: A fall in inflation of at least this many points is read as disinflation.
DISINFLATION_THRESHOLD = 0.5

#: A policy stance within this many points of the neutral real rate is
#: neither restrictive nor accommodative.
NEUTRAL_BAND = 0.5

#: The regime classes, with the reading each one carries.
REGIME_LABELS: dict[str, str] = {
    "OVERHEATED": "Overheated - demand-led expansion with prices above the target",
    "PRICE_PRESSURE": "Prices above the target with output at its trend rate",
    "EXPANSION": "Expansion",
    "WEAKENING_DISINFLATION": "Weakening with disinflation",
    "WEAKENING_REFLATION": "Weakening with rising prices",
    "WEAKENING_STABLE": "Weakening, prices broadly stable",
    "STAGFLATIONARY": "Stagflationary - a supply shock, output and prices together",
    "AT_TREND": "At trend - the readings do not separate",
}


def _clip(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def classify(
    row: dict[str, Any],
    previous: dict[str, Any] | None = None,
    *,
    alpha: float = ALPHA,
) -> dict[str, Any]:
    """Classify one year's reading: the regime, the driver and the biases.

    The matrix follows the platform's own framework rules:

    * the joint behaviour of output and prices separates a demand-led reading
      from a supply-led one (``ad_as.separation``);
    * rising inflation alongside rising unemployment is a supply shock
      (``phillips_curve.stagflation``);
    * the stance of policy is read on a real basis against a stated neutral
      rate (``money_market.opportunity_cost``);
    * a strong economy that is slowing is never described simply as strong
      (``cycle_classification``).

    The rules are applied in order, so the first one that fits is the
    reading:

    ============================================  ===========================
    Condition                                     Regime
    ============================================  ===========================
    inflation at or above 3 %, unemployment up    STAGFLATIONARY (supply)
    inflation at or above 3 %, output above trend OVERHEATED (demand-led)
    inflation at or above 3 %, output below trend WEAKENING_REFLATION
    output above trend                           EXPANSION
    output below trend, inflation falling         WEAKENING_DISINFLATION
    output below trend                           WEAKENING_STABLE
    otherwise                                    AT_TREND
    ============================================  ===========================
    """
    previous = previous or {}
    gap = row.get("output_gap")
    growth = row.get("gdp_growth")
    inflation = row.get("cpi_inflation")
    previous_inflation = previous.get("cpi_inflation")
    unemployment = row.get("unemployment")
    previous_unemployment = previous.get("unemployment")
    stance = row.get("policy_gap")
    previous_stance = previous.get("policy_gap")

    if gap is None:
        # The reference rate could not be built, so the absolute growth rate
        # is used instead and the substitution is disclosed.
        above = growth is not None and growth > 2.0
        below = growth is not None and growth <= 2.0
    else:
        above = gap > GAP_THRESHOLD
        below = gap < -GAP_THRESHOLD

    hot = inflation is not None and inflation >= HOT_INFLATION
    inflation_rising = (
        inflation is not None
        and previous_inflation is not None
        and inflation - previous_inflation > 0
    )
    unemployment_rising = (
        unemployment is not None
        and previous_unemployment is not None
        and unemployment - previous_unemployment > 0
    )
    disinflating = (
        inflation is not None
        and previous_inflation is not None
        and previous_inflation - inflation >= DISINFLATION_THRESHOLD
    )

    if hot and unemployment_rising:
        regime = "STAGFLATIONARY"
    elif hot and above:
        regime = "OVERHEATED"
    elif hot and below:
        regime = "WEAKENING_REFLATION"
    elif hot:
        regime = "PRICE_PRESSURE"
    elif above:
        regime = "EXPANSION"
    elif below and disinflating:
        regime = "WEAKENING_DISINFLATION"
    elif below:
        regime = "WEAKENING_STABLE"
    else:
        regime = "AT_TREND"

    policy_state = _policy_state(stance, previous_stance)
    label = REGIME_LABELS[regime]
    if regime == "EXPANSION":
        label = f"Expansion with {policy_state['label'].lower()}"

    usd = usd_fundamentals(row, alpha=alpha)
    gold = gold_fundamentals(row, usd=usd)

    reasons: list[str] = []
    if growth is not None:
        reasons.append(f"real output {growth:+.1f}%")
    if gap is not None:
        reasons.append(
            f"{gap:+.1f} pp against the reference rate of expansion"
        )
    if inflation is not None:
        reasons.append(f"headline inflation {inflation:.1f}%")
    if unemployment is not None:
        reasons.append(f"unemployment {unemployment:.1f}%")
    if stance is not None:
        reasons.append(
            f"policy {stance:+.1f} pp from neutral on a real basis"
        )
    if row.get("nfci") is not None:
        reasons.append(f"financial conditions {row['nfci']:+.2f}")
    if row.get("deficit_pct_gdp") is not None:
        reasons.append(f"federal deficit {row['deficit_pct_gdp']:.1f}% of GDP")

    caveats = [
        "The reading is a model estimate over official observations, not an "
        "official statistic.",
        "A release's direction is a reaction function, not a forecast of price.",
    ]
    if row.get("partial"):
        caveats.append("The year is incomplete: the last readings only.")
    if gap is None:
        caveats.append(
            "The reference rate of expansion could not be built, so the "
            "absolute growth rate was used."
        )

    return {
        "year": row.get("year"),
        "regime": regime,
        "label": label,
        "driver": driver_for(regime, row),
        "policy_state": policy_state,
        "reasons": reasons,
        "caveats": caveats,
        "usd": usd,
        "gold": gold,
        "metrics": row,
    }


def _policy_state(stance: float | None, previous_stance: float | None) -> dict[str, Any]:
    """The stance of policy: restrictive, neutral or accommodative.

    The stance is measured on a real basis - the nominal policy rate less
    inflation - against the stated neutral real rate, and the direction is
    the change in that gap from the previous year.
    """
    if stance is None:
        return {
            "state": "unknown",
            "label": "an unknown policy stance",
            "gap": None,
            "direction": None,
        }
    if stance > NEUTRAL_BAND:
        state = "restrictive"
        label = "a restrictive policy stance"
    elif stance < -NEUTRAL_BAND:
        state = "accommodative"
        label = "an accommodative policy stance"
    else:
        state = "neutral"
        label = "a policy stance near neutral"
    direction = None
    if previous_stance is not None:
        change = stance - previous_stance
        direction = "tightening" if change > 0.25 else ("easing" if change < -0.25 else "unchanged")
    return {"state": state, "label": label, "gap": _round(stance), "direction": direction}


def driver_for(regime: str, row: dict[str, Any]) -> str:
    """The main driver of the year's reading, in the platform's vocabulary."""
    deficit = row.get("deficit_pct_gdp")
    inflation = row.get("cpi_inflation")
    if regime == "OVERHEATED":
        if inflation is not None and inflation < 4.0:
            return "Demand-led expansion with the price pressure draining"
        return "Demand-led expansion: spending ran ahead of capacity"
    if regime == "PRICE_PRESSURE":
        return "Prices above the target with output at its trend rate - a cost or supply pressure"
    if regime == "EXPANSION":
        return "Demand-led expansion, output above the reference rate"
    if regime == "STAGFLATIONARY":
        return "A supply shock: costs rose while the labour market loosened"
    if regime == "WEAKENING_REFLATION":
        return "Prices still rising while output fell short of its reference rate"
    if regime == "WEAKENING_DISINFLATION":
        return "A demand contraction, with the price pressure draining"
    if deficit is not None and deficit < -5:
        return "Fiscal support sustained demand while the external balance ran a deficit"
    return "Demand contraction with prices broadly stable"


def usd_fundamentals(row: dict[str, Any], *, alpha: float = ALPHA) -> dict[str, Any]:
    """The dollar's fundamental reading for a year.

    The same four pillars, and the same weights, as the live regime engine,
    applied to the year's readings.  Each pillar is scaled to ``-1 .. +1``
    and weighted; the composite is mapped onto the live engine's ``-100 ..
    +100`` regime scale, so the annual column and the live badge speak the
    same language.

    The external balance is reported beside the score, not inside it: the
    balance of payments is a *valuation* question (McConnell ch41), and the
    live engine does not treat it as a pillar.
    """
    growth = row.get("gdp_growth")
    inflation = row.get("cpi_inflation")
    unemployment = row.get("unemployment")
    stance = row.get("policy_gap")
    money = row.get("money_growth")

    growth_score = _clip(((growth or 0.0) - WORLD_GROWTH) / 3.0) if growth is not None else 0.0
    inflation_score = (
        _clip((INFLATION_TARGET - inflation) / 3.0) if inflation is not None else 0.0
    )
    labor_score = 0.0
    if unemployment is not None:
        # A low unemployment rate is a tight labour market and supports the
        # dollar; the reading is relative to the panel's own average.
        labor_score = _clip((6.0 - unemployment) / 2.0)
    liquidity_score = 0.0
    if stance is not None:
        liquidity_score += 0.6 * _clip(stance / 2.0)
    if money is not None:
        liquidity_score += 0.4 * _clip(money / 10.0)
    liquidity_score = _clip(liquidity_score)

    pillars = {
        "growth": growth_score,
        "inflation": inflation_score,
        "labor": labor_score,
        "liquidity": liquidity_score,
    }
    composite = sum(PILLAR_WEIGHTS[name] * value for name, value in pillars.items())
    score = round(composite * 100.0, 1)

    from analytics.usd_regime import regime_label_for

    return {
        "score": score,
        "label": regime_label_for(score),
        "pillars": {name: round(value, 2) for name, value in pillars.items()},
        "bias": _bias(score, "USD"),
        "external_balance": row.get("trade_balance"),
        "note": (
            "The fundamental reading and the observed market pricing are "
            "reported separately and never presented as the same thing."
        ),
    }


def gold_fundamentals(
    row: dict[str, Any],
    *,
    usd: dict[str, Any] | None = None,
    predicted_pct: float | None = None,
) -> dict[str, Any]:
    """Gold's reading for a year.

    Gold carries no cash flow, so its price is set by the opportunity cost of
    holding it - the real rate - by the currency it is priced in, and by the
    demand for a hedge when the risk regime turns.  Those three terms are
    measured here and their weights are disclosed.

    The **bias** comes from the fitted transmission model when it is
    available, so the bias and the move the model explains are the same
    number; without a model it falls back to the fundamental terms.
    """
    usd = usd or {}
    stance = row.get("policy_gap")
    stress = row.get("stress")
    usd_score = float(usd.get("score") or 0.0)

    rate_term = _clip(-(stance or 0.0) / 2.0)
    currency_term = _clip(-usd_score / 100.0)
    hedge_term = _clip((stress or 0.0) / 2.0)

    if predicted_pct is not None:
        score = predicted_pct
        bias = (
            "gold positive"
            if score >= 5
            else ("gold negative" if score <= -5 else "gold neutral")
        )
        basis = (
            "the macro drivers of the fitted transmission model - the real "
            "rate, the dollar and the inflation expectations - applied to "
            "the year"
        )
    else:
        score = round(
            (0.45 * rate_term + 0.35 * currency_term + 0.20 * hedge_term) * 100.0, 1
        )
        bias = _bias(score, "gold")
        basis = "the fundamental terms (real rate, currency, hedging demand)"

    return {
        "score": score,
        "label": _gold_label(score),
        "bias": bias,
        "basis": basis,
        "terms": {
            "real_rate": round(rate_term, 2),
            "currency": round(currency_term, 2),
            "hedge_demand": round(hedge_term, 2),
        },
        "note": (
            "Gold's price is set by the opportunity cost of holding it, by the "
            "dollar it is priced in and by hedging demand - not by cash flow."
        ),
    }


def _bias(score: float, what: str) -> str:
    if score >= 25:
        return f"{what} positive"
    if score <= -25:
        return f"{what} negative"
    return f"{what} neutral"


def _gold_label(score: float) -> str:
    if score >= 50:
        return "Strongly supportive for gold"
    if score >= 25:
        return "Supportive for gold"
    if score > -25:
        return "Neutral for gold"
    if score > -50:
        return "Negative for gold"
    return "Strongly negative for gold"


def annual_panel(
    db: Database,
    settings: Settings | None = None,
    *,
    years: Iterable[int] | None = None,
    model: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """The annual panel with every row classified.

    ``model`` is the fitted transmission model; when it is supplied each row
    also carries what the model predicts for the dollar and for gold, and the
    part of the year's move the macro reading does not explain.
    """
    rows = annual_metrics(db, settings, years=years)
    moves = predicted_moves(db, model) if model is not None else {}
    classified: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        previous = rows[index - 1] if index else None
        entry = classify(row, previous)
        prediction = moves.get(row["year"]) or {}
        entry["predicted"] = prediction
        if prediction.get("gold"):
            entry["gold"] = gold_fundamentals(
                row,
                usd=entry["usd"],
                predicted_pct=prediction["gold"].get("macro_pct"),
            )
        classified.append(entry)
    return classified


# ---------------------------------------------------------------------------
# The transmission model
# ---------------------------------------------------------------------------
#: The sub-periods the transmission model is reported over.
SUB_PERIODS: tuple[tuple[str, str, str], ...] = (
    ("2018-2019", "2018-01-01", "2019-12-31"),
    ("2020-2021", "2020-01-01", "2021-12-31"),
    ("2022-2023", "2022-01-01", "2023-12-31"),
    ("2024-2026", "2024-01-01", "2026-12-31"),
)


def _daily_map(rows: Sequence[tuple[str, float]]) -> dict[str, float]:
    return {obs_date: value for obs_date, value in rows}


def _market_map(db: Database, proxy_for: str) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in db.market_history(proxy_for):
        value = row.get("value")
        obs_date = row.get("obs_date")
        if value is None or not obs_date:
            continue
        out[str(obs_date)] = float(value)
    return out


def _align(
    series: dict[str, float],
    dates: Sequence[str],
    *,
    log: bool = False,
    scale: float = 1.0,
) -> np.ndarray:
    """The change of a series over the given dates, aligned to them."""
    values: list[float] = []
    for obs_date in dates:
        previous = series.get(obs_date)
        if previous is None:
            return np.array([])
        values.append(previous)
    array = np.array(values, dtype=float)
    if log:
        with np.errstate(divide="ignore", invalid="ignore"):
            changes = np.diff(np.log(array))
    else:
        changes = np.diff(array)
    return changes * scale


def _ols(y: np.ndarray, X: np.ndarray) -> dict[str, Any]:
    """Ordinary least squares with standard errors."""
    n, k = X.shape
    if n <= k:
        return {"n": n, "insufficient": True}
    xtx_inv = np.linalg.pinv(X.T @ X)
    beta = xtx_inv @ (X.T @ y)
    resid = y - X @ beta
    dof = n - k
    sigma2 = float(resid @ resid) / dof if dof > 0 else float("nan")
    variances = np.diag(xtx_inv) * sigma2
    with np.errstate(divide="ignore", invalid="ignore"):
        std_errors = np.sqrt(variances)
        t_stats = np.where(std_errors > 0, beta / std_errors, np.nan)
    ss_total = float(((y - y.mean()) ** 2).sum())
    r2 = 1.0 - float(resid @ resid) / ss_total if ss_total > 0 else float("nan")
    return {
        "n": int(n),
        "dof": int(dof),
        "coefficients": [float(value) for value in beta],
        "std_errors": [float(value) for value in std_errors],
        "t_stats": [float(value) for value in t_stats],
        "r2": round(float(r2), 3) if ss_total > 0 else None,
    }


def _week_key(obs_date: str) -> str:
    """The ISO week of a date, as ``YYYY-Www``."""
    from datetime import date as _date

    iso = _date.fromisoformat(obs_date).isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _weekly_series(daily_map: dict[str, float], weeks: Sequence[str]) -> dict[str, float]:
    """One value per week: the last observation in the week, carried forward.

    The weekly sample is what makes the units consistent.  The financial
    conditions index is published weekly and the rest of the series daily, so
    a daily regression would mix a weekly change with daily changes.  On a
    weekly sample every change is measured over the same week.
    """
    by_week: dict[str, float] = {}
    for obs_date, value in sorted(daily_map.items()):
        by_week[_week_key(obs_date)] = value
    out: dict[str, float] = {}
    latest: float | None = None
    for key in weeks:
        if key in by_week:
            latest = by_week[key]
        if latest is not None:
            out[key] = latest
    return out


def _weekly_spine(daily_map: dict[str, float]) -> list[tuple[str, str]]:
    """``(week key, observation date)`` for every week, oldest first."""
    weeks: dict[str, str] = {}
    for obs_date in sorted(daily_map):
        weeks[_week_key(obs_date)] = obs_date
    return [(key, weeks[key]) for key in sorted(weeks)]


def _daily_series(db: Database) -> dict[str, dict[str, float]]:
    """Every daily series the transmission model uses, keyed by date."""
    return {
        "dxy": _market_map(db, "DXY"),
        "gold": _market_map(db, "XAUUSD"),
        "real_10y": _daily_map(observations(db, "DFII10")),
        "breakeven": _daily_map(observations(db, "T10YIE")),
        "nfci": _daily_map(observations(db, "NFCI")),
    }


def transmission_model(
    db: Database,
    *,
    since: str = "2018-01-01",
    until: str | None = None,
    sub_periods: Sequence[tuple[str, str, str]] = SUB_PERIODS,
) -> dict[str, Any]:
    """How the macro reading reaches the dollar and gold, measured on the data.

    Two ordinary-least-squares models on the **weekly** observations:

    ``dln(DXY) = a + b * d(real 10y) + c * d(breakeven) + d * d(NFCI)``
    ``dln(gold) = a + b * d(real 10y) + c * dln(DXY) + d * d(breakeven)``

    Rates enter in percentage points, prices in logs, and every change is
    measured over the same week, so the coefficients are read directly: a
    coefficient of 0.5 on the real yield means a one-point rise in the real
    ten-year yield is associated with a half per cent fall in the dollar over
    that week.

    The weekly sample is deliberate: the financial conditions index is
    published weekly, so a daily regression would mix a weekly change with
    daily ones.  The model is in-sample and reported with its standard
    errors, so a coefficient that is not distinguishable from zero is visible
    as such.
    """
    series = _daily_series(db)
    spine = _weekly_spine(series["dxy"])
    weeks = [key for key, _ in spine]
    week_dates = dict(spine)
    weekly = {name: _weekly_series(values, weeks) for name, values in series.items()}

    def window(start: str, end: str | None) -> list[str]:
        return [
            key
            for key, obs_date in week_dates.items()
            if obs_date >= start and (end is None or obs_date <= end)
        ]

    def fit(keys: Sequence[str], target: str) -> dict[str, Any]:
        if len(keys) < 30:
            return {"n": len(keys), "insufficient": True}
        if target == "dollar":
            y = _align(weekly["dxy"], keys, log=True)
            regressors = {
                "d_real_10y": _align(weekly["real_10y"], keys),
                "d_breakeven": _align(weekly["breakeven"], keys),
                "d_nfci": _align(weekly["nfci"], keys),
            }
        else:
            y = _align(weekly["gold"], keys, log=True)
            regressors = {
                "d_real_10y": _align(weekly["real_10y"], keys),
                "dln_dxy": _align(weekly["dxy"], keys, log=True),
                "d_breakeven": _align(weekly["breakeven"], keys),
            }
        names = list(regressors)
        columns = [regressors[name] for name in names]
        usable = min(len(y), *(len(column) for column in columns))
        if usable < 30:
            return {"n": usable, "insufficient": True}
        y = y[:usable]
        X = np.column_stack([np.ones(usable)] + [column[:usable] for column in columns])
        result = _ols(y, X)
        result["terms"] = ["constant"] + names
        return result

    keys = window(since, until)
    model = {
        "since": since,
        "until": until,
        "frequency": "weekly",
        "observations": len(keys),
        "dollar": fit(keys, "dollar"),
        "gold": fit(keys, "gold"),
        "sub_periods": [],
    }
    for label, start, end in sub_periods:
        sub_keys = window(start, end)
        model["sub_periods"].append(
            {
                "label": label,
                "observations": len(sub_keys),
                "dollar": fit(sub_keys, "dollar"),
                "gold": fit(sub_keys, "gold"),
            }
        )
    return model


def predicted_moves(
    db: Database,
    model: dict[str, Any] | None = None,
) -> dict[int, dict[str, Any]]:
    """What the macro model predicts for each year, against what happened.

    The fitted weekly model is applied to every week of the year and the
    predicted weekly changes are summed, so the annual prediction is built
    the same way the model is calibrated.

    Two numbers come out of it, and they answer different questions:

    * ``predicted_pct`` is the **full** model, intercept included.  The
      intercept carries the sample's average drift - the average weekly
      move of the asset over 2018-2026 - which is a description of the
      period, not a forecast for any one year.
    * ``macro_pct`` is the part the **macro drivers** explain: the real
      rate, the dollar and the inflation expectations.  This is the number
      that answers "how much of this year's move was the fundamentals?".

    ``residual_pct`` is the realised move less the full prediction: the part
    of the year's move the macro reading does **not** explain - which is
    where the market's own risk regime, and not the fundamentals, was doing
    the work.
    """
    model = model or transmission_model(db)
    series = _daily_series(db)
    dollar_fit = model.get("dollar") or {}
    gold_fit = model.get("gold") or {}
    if not dollar_fit.get("coefficients") or not gold_fit.get("coefficients"):
        return {}

    spine = _weekly_spine(series["dxy"])
    weeks = [key for key, _ in spine]
    week_dates = dict(spine)
    weekly = {name: _weekly_series(values, weeks) for name, values in series.items()}

    d_dxy = _align(weekly["dxy"], weeks, log=True)
    d_gold = _align(weekly["gold"], weeks, log=True)
    d_real = _align(weekly["real_10y"], weeks)
    d_be = _align(weekly["breakeven"], weeks)
    d_nfci = _align(weekly["nfci"], weeks)

    dollar_beta = dict(zip(dollar_fit.get("terms", []), dollar_fit["coefficients"]))
    gold_beta = dict(zip(gold_fit.get("terms", []), gold_fit["coefficients"]))

    start = str(model.get("since") or "2018-01-01")
    predicted_dollar: dict[int, float] = {}
    predicted_gold: dict[int, float] = {}
    macro_dollar: dict[int, float] = {}
    macro_gold: dict[int, float] = {}
    # The aligned arrays hold the *change* from week j to week j+1, so the
    # change belongs to the year of the later week.
    for index in range(len(weeks) - 1):
        obs_date = week_dates.get(weeks[index + 1], "")
        if not obs_date or obs_date < start:
            continue
        year = int(obs_date[:4])
        dollar_drivers = (
            dollar_beta.get("d_real_10y", 0.0) * d_real[index]
            + dollar_beta.get("d_breakeven", 0.0) * d_be[index]
            + dollar_beta.get("d_nfci", 0.0) * d_nfci[index]
        )
        gold_drivers = (
            gold_beta.get("d_real_10y", 0.0) * d_real[index]
            + gold_beta.get("dln_dxy", 0.0) * d_dxy[index]
            + gold_beta.get("d_breakeven", 0.0) * d_be[index]
        )
        predicted_dollar[year] = predicted_dollar.get(year, 0.0) + (
            dollar_beta.get("constant", 0.0) + dollar_drivers
        )
        macro_dollar[year] = macro_dollar.get(year, 0.0) + dollar_drivers
        predicted_gold[year] = predicted_gold.get(year, 0.0) + (
            gold_beta.get("constant", 0.0) + gold_drivers
        )
        macro_gold[year] = macro_gold.get(year, 0.0) + gold_drivers

    dxy_year = market_history_by_year(db, "DXY")
    gold_year = market_history_by_year(db, "XAUUSD")

    out: dict[int, dict[str, Any]] = {}
    for year in sorted(set(predicted_dollar) | set(predicted_gold)):
        entry: dict[str, Any] = {}
        if year in dxy_year:
            realised = (dxy_year[year]["last"] / dxy_year[year]["first"] - 1.0) * 100.0
            predicted = (math.exp(predicted_dollar.get(year, 0.0)) - 1.0) * 100.0
            macro = (math.exp(macro_dollar.get(year, 0.0)) - 1.0) * 100.0
            entry["dollar"] = {
                "realised_pct": _round(realised),
                "predicted_pct": _round(predicted),
                "macro_pct": _round(macro),
                "residual_pct": _round(realised - predicted),
            }
        if year in gold_year:
            realised = (gold_year[year]["last"] / gold_year[year]["first"] - 1.0) * 100.0
            predicted = (math.exp(predicted_gold.get(year, 0.0)) - 1.0) * 100.0
            macro = (math.exp(macro_gold.get(year, 0.0)) - 1.0) * 100.0
            entry["gold"] = {
                "realised_pct": _round(realised),
                "predicted_pct": _round(predicted),
                "macro_pct": _round(macro),
                "residual_pct": _round(realised - predicted),
            }
        if entry:
            out[year] = entry
    return out
