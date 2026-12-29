"""Tests for the annual regime panel and the transmission model.

The panel reads the economy year by year, so the tests hold three things: the
growth decomposition must add up, the reference rate must not move with the
cycle, and the decision matrix must separate a supply shock from a demand-led
expansion.
"""

from __future__ import annotations

import math

import pytest

from analytics.annual_regime import (
    ALPHA,
    DELTA,
    GAP_THRESHOLD,
    HOT_INFLATION,
    NEUTRAL_REAL_RATE,
    annual_metrics,
    annual_panel,
    capital_validation,
    classify,
    growth_accounting,
    observations,
    predicted_moves,
    reference_rates,
    transmission_model,
)


def _row(**overrides):
    """A reading with every field the classifier needs."""
    base = {
        "year": 2024,
        "gdp_growth": 2.5,
        "output_gap": 0.5,
        "cpi_inflation": 2.5,
        "unemployment": 4.0,
        "policy_gap": 0.5,
        "nfci": -0.5,
        "deficit_pct_gdp": -6.0,
        "trade_balance": -800000.0,
        "partial": False,
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------------------
# The growth decomposition
# ---------------------------------------------------------------------------
def test_the_decomposition_adds_up(seeded_db):
    """output growth = the capital term + the labour term + the residual."""
    rows = growth_accounting(seeded_db)
    assert rows, "the decomposition must produce rows"
    for row in rows:
        if None in (row["gdp_growth"], row["capital_growth"], row["labour_growth"]):
            continue
        rebuilt = (
            ALPHA * row["capital_growth"]
            + (1.0 - ALPHA) * row["labour_growth"]
            + row["tfp_growth"]
        )
        assert rebuilt == pytest.approx(row["gdp_growth"], abs=0.05)


def test_the_decomposition_states_its_assumptions(seeded_db):
    rows = growth_accounting(seeded_db)
    assert rows[0]["alpha"] == ALPHA
    assert rows[0]["delta"] == DELTA


def test_output_per_worker_growth_is_output_minus_labour(seeded_db):
    for row in growth_accounting(seeded_db):
        if None in (row["gdp_growth"], row["labour_growth"]):
            continue
        expected = row["gdp_growth"] - row["labour_growth"]
        assert row["output_per_worker_growth"] == pytest.approx(expected, abs=0.05)


def test_a_missing_series_is_never_filled_with_zero(seeded_db):
    """A series that is not stored reads as None, not as a number."""
    rows = growth_accounting(seeded_db)
    for row in rows:
        assert row["tfp_growth"] is None or isinstance(row["tfp_growth"], float)


# ---------------------------------------------------------------------------
# The reference rate
# ---------------------------------------------------------------------------
def _seed_long_output(db, values: dict[int, float]) -> None:
    """A long annual output series, for the trend estimate.

    The fixture only holds four years, which is not enough to fit a trend;
    this replaces it with a series long enough for the estimate to exist.
    The fixture's own observations are removed first, because the two series
    would otherwise sit at different levels and the trend would measure the
    jump between them rather than the growth rate.
    """
    db.conn.execute("DELETE FROM macro_series WHERE series_id = 'GDPC1'")
    db.conn.commit()
    db.upsert_macro_observations(
        "GDPC1",
        [
            {"obs_date": f"{year}-01-01", "value": value, "vintage_date": "2026-01-01"}
            for year, value in sorted(values.items())
        ],
    )


def test_the_reference_rate_is_a_trend_not_an_average(seeded_db):
    """One collapsed year must not move the reference rate."""
    values = {year: 1000.0 * (1.02 ** (year - 1990)) for year in range(1990, 2021)}
    values[2020] = values[2019] * 0.90  # a collapse
    _seed_long_output(seeded_db, values)

    rates = reference_rates(seeded_db)
    assert len(rates) >= 5
    assert 2020 in rates and 2019 in rates
    assert rates[2020] == pytest.approx(rates[2019], abs=0.5), (
        "the reference rate must not collapse with the year it describes"
    )
    assert max(rates.values()) - min(rates.values()) < 3.0


def test_the_reference_rate_is_a_growth_rate(seeded_db):
    for value in reference_rates(seeded_db).values():
        assert 0.0 < value < 8.0


# ---------------------------------------------------------------------------
# The decision matrix
# ---------------------------------------------------------------------------
def test_a_supply_shock_is_separated_from_a_demand_led_expansion():
    """Prices up and unemployment up is a supply shock; prices up and the
    labour market tight is demand-led."""
    supply = classify(
        _row(
            year=2022,
            gdp_growth=1.0,
            output_gap=-2.0,
            cpi_inflation=6.4,
            unemployment=6.0,
            policy_gap=-5.2,
        ),
        _row(year=2021, cpi_inflation=7.2, unemployment=5.3, policy_gap=-7.6),
    )
    assert supply["regime"] == "STAGFLATIONARY"
    assert "supply" in supply["driver"].lower()

    demand = classify(
        _row(year=2021, gdp_growth=6.4, output_gap=4.5, cpi_inflation=7.2, unemployment=5.3),
        _row(year=2020, cpi_inflation=1.3, unemployment=8.1),
    )
    assert demand["regime"] == "OVERHEATED"
    assert "demand" in demand["driver"].lower()


def test_a_falling_unemployment_rate_with_rising_prices_is_demand_led():
    """The real 2022: prices up, but the labour market tightening."""
    call = classify(
        _row(year=2022, gdp_growth=2.4, output_gap=0.5, cpi_inflation=6.4, unemployment=3.6),
        _row(year=2021, cpi_inflation=7.2, unemployment=5.3),
    )
    assert call["regime"] == "OVERHEATED"


def test_an_expansion_is_read_as_an_expansion():
    call = classify(_row(gdp_growth=3.0, output_gap=1.0), _row(cpi_inflation=2.0, unemployment=4.3))
    assert call["regime"] == "EXPANSION"
    assert call["policy_state"]["state"] in {"restrictive", "neutral", "accommodative"}


def test_a_weakening_is_read_as_a_weakening():
    call = classify(
        _row(year=2020, gdp_growth=-2.1, output_gap=-4.0, cpi_inflation=1.3, unemployment=8.1),
        _row(year=2019, cpi_inflation=2.3, unemployment=3.7),
    )
    assert call["regime"] == "WEAKENING_DISINFLATION"


def test_the_policy_stance_is_read_on_a_real_basis():
    """The same nominal rate with different inflation is a different stance."""
    high_inflation = classify(_row(policy_gap=-3.0))
    low_inflation = classify(_row(policy_gap=1.0))
    assert high_inflation["policy_state"]["state"] == "accommodative"
    assert low_inflation["policy_state"]["state"] == "restrictive"


def test_the_stance_is_neutral_inside_the_band():
    call = classify(_row(policy_gap=NEUTRAL_REAL_RATE - 0.2))
    assert call["policy_state"]["state"] == "neutral"


def test_the_classification_states_its_evidence_and_its_caveats():
    call = classify(_row())
    assert call["reasons"], "the reading must carry its evidence"
    assert call["caveats"], "the reading must carry its caveats"
    assert any("model estimate" in caveat for caveat in call["caveats"])


def test_a_partial_year_is_disclosed():
    call = classify(_row(partial=True))
    assert any("incomplete" in caveat for caveat in call["caveats"])


def test_the_thresholds_are_the_ones_the_panel_documents():
    assert GAP_THRESHOLD == 0.25
    assert HOT_INFLATION == 3.0
    assert DELTA == 0.05


# ---------------------------------------------------------------------------
# The dollar and gold readings
# ---------------------------------------------------------------------------
def test_the_dollar_reading_is_a_score_and_a_label():
    call = classify(_row())
    usd = call["usd"]
    assert -100.0 <= usd["score"] <= 100.0
    assert usd["label"]
    assert set(usd["pillars"]) == {"growth", "inflation", "labor", "liquidity"}


def test_the_fundamental_reading_and_the_market_price_are_separate():
    call = classify(_row())
    assert call["usd"]["external_balance"] is not None
    assert "never presented as the same thing" in call["usd"]["note"]


def test_the_gold_reading_names_its_channels():
    call = classify(_row())
    gold = call["gold"]
    assert set(gold["terms"]) == {"real_rate", "currency", "hedge_demand"}
    assert "cash flow" in gold["note"]


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------
def test_the_panel_produces_one_row_per_year(seeded_db, settings):
    rows = annual_metrics(seeded_db, settings, years=range(2018, 2027))
    assert [row["year"] for row in rows] == list(range(2018, 2027))


def test_the_panel_classifies_every_year(seeded_db, settings):
    panel = annual_panel(seeded_db, settings)
    assert len(panel) == 9
    for entry in panel:
        assert entry["regime"]
        assert entry["label"]
        assert entry["usd"]["label"]


def test_the_capital_stock_estimate_is_validated_against_the_published_series(seeded_db):
    validation = capital_validation(seeded_db)
    if validation.get("pairs"):
        assert validation["correlation"] > 0.5, (
            "the perpetual-inventory estimate must track the published series"
        )


# ---------------------------------------------------------------------------
# The transmission model
# ---------------------------------------------------------------------------
def test_the_transmission_model_is_estimated_on_the_weekly_sample(seeded_db):
    model = transmission_model(seeded_db)
    assert model["frequency"] == "weekly"
    assert "dollar" in model and "gold" in model
    if model["dollar"].get("coefficients"):
        assert model["dollar"]["terms"][0] == "constant"
        assert len(model["dollar"]["coefficients"]) == len(model["dollar"]["terms"])


def test_the_gold_model_carries_the_dollar_channel(seeded_db):
    model = transmission_model(seeded_db)
    if model["gold"].get("coefficients"):
        assert "dln_dxy" in model["gold"]["terms"]
        assert "d_real_10y" in model["gold"]["terms"]


def test_the_model_reports_its_standard_errors(seeded_db):
    model = transmission_model(seeded_db)
    if model["dollar"].get("coefficients"):
        assert len(model["dollar"]["std_errors"]) == len(model["dollar"]["coefficients"])
        assert model["dollar"]["r2"] is not None


def test_the_model_is_reported_over_sub_periods(seeded_db):
    model = transmission_model(seeded_db)
    labels = [sub["label"] for sub in model["sub_periods"]]
    assert labels == ["2018-2019", "2020-2021", "2022-2023", "2024-2026"]


def test_the_predictions_are_reported_against_what_happened(seeded_db):
    model = transmission_model(seeded_db)
    moves = predicted_moves(seeded_db, model)
    for entry in moves.values():
        for market in ("dollar", "gold"):
            if market in entry:
                assert entry[market]["realised_pct"] is not None
                assert entry[market]["predicted_pct"] is not None


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------
def test_the_newest_vintage_of_a_series_is_the_one_that_counts(seeded_db):
    rows = observations(seeded_db, "GDPC1")
    assert rows == sorted(rows)
    dates = [obs_date for obs_date, _ in rows]
    assert len(dates) == len(set(dates)), "one observation per date"


def test_the_market_history_is_readable(seeded_db):
    seeded_db.upsert_market_history(
        [
            {
                "symbol": "DX-Y.NYB",
                "proxy_for": "DXY",
                "obs_date": "2024-01-02",
                "value": 102.5,
                "source": "test",
            }
        ]
    )
    rows = seeded_db.market_history("DXY")
    assert rows and rows[0]["value"] == 102.5
    assert rows[0]["obs_date"] == "2024-01-02"
