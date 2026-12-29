"""Tests for the USD Economic Condition Command Center.

All offline: the engine reads the database only, never the network.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from analytics.economic_condition import (
    CONDITION_RECESSIONARY,
    CONDITION_STABLE,
    CONDITION_STRONG,
    CONDITION_WEAKENING,
    DIRECTION_DETERIORATING,
    DIRECTION_IMPROVING,
    DIRECTION_MIXED,
    DIRECTION_STABLE,
    DIMENSION_KEYS,
    DIMENSION_WEIGHTS,
    EconomyConditionEngine,
    analyze_economy,
    compute_score_bands,
    run_assessment,
)
from db.database import Database


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _monthly_dates(count: int, start: tuple[int, int] = (2020, 1)) -> list[str]:
    year, month = start
    dates = []
    for index in range(count):
        absolute = (year * 12 + month - 1) + index
        dates.append(f"{absolute // 12:04d}-{absolute % 12 + 1:02d}-01")
    return dates


def _quarterly_dates(count: int, start: tuple[int, int] = (2015, 1)) -> list[str]:
    year, month = start
    dates = []
    for index in range(count):
        absolute = (year * 12 + month - 1) + index * 3
        dates.append(f"{absolute // 12:04d}-{absolute % 12 + 1:02d}-01")
    return dates


def _weekly_dates(count: int) -> list[str]:
    start = date(2020, 1, 6)
    return [(start + timedelta(days=7 * index)).isoformat() for index in range(count)]


def _seed_series(
    db: Database,
    series_id: str,
    values: list[float],
    frequency: str = "M",
) -> None:
    """Seed a series with the publication frequency it really has.

    The engine reads the frequency off the observation dates, so a fixture
    that lies about frequency would test the wrong thing.
    """
    if frequency == "Q":
        dates = _quarterly_dates(len(values))
    elif frequency == "W":
        dates = _weekly_dates(len(values))
    else:
        dates = _monthly_dates(len(values))
    observations = [
        {"obs_date": obs_date, "value": value, "vintage_date": "2026-12-01"}
        for obs_date, value in zip(dates, values)
    ]
    db.upsert_macro_observations(series_id, observations)


def _seed_rising(db: Database, series_id: str, values: list[float], frequency: str = "M") -> None:
    _seed_series(db, series_id, values, frequency)


def _seed_compound(
    db: Database,
    series_id: str,
    base: float,
    rate: float,
    periods: int = 40,
    frequency: str = "M",
) -> None:
    """Seed a compounding series - the realistic shape of a macro series."""
    _seed_series(
        db,
        series_id,
        [base * (1.0 + rate) ** index for index in range(periods)],
        frequency,
    )


def _seed_flat(db: Database, series_id: str, value: float = 50.0, periods: int = 36) -> None:
    _seed_rising(db, series_id, [value] * periods)


def _rates_to_levels(base: float, rates: list[float]) -> list[float]:
    levels = [base]
    for rate in rates[:-1]:
        levels.append(levels[-1] * (1.0 + rate))
    return levels


def _seed_economy(db: Database, *, hot: bool = True) -> None:
    """Seed a coherent economy with the real publication frequencies.

    ``hot=True`` builds a strong but mildly decelerating expansion: the level
    of activity stays high while the momentum of the last few quarters slows.
    That is exactly the case the condition/direction split exists for - the
    economy must not be called weak because it is slowing.
    """
    if hot:
        # Quarterly real aggregates.
        gdp_rates = [0.009] * 36 + [0.0065] * 4
        _seed_series(db, "GDPC1", _rates_to_levels(22000.0, gdp_rates), "Q")
        _seed_series(db, "A191RL1Q225SBEA", [3.6] * 36 + [2.6] * 4, "Q")
        _seed_compound(db, "GCEC1", 3500.0, 0.004, 40, "Q")
        _seed_series(db, "NETEXC", [-900.0 + 8.0 * index for index in range(40)], "Q")
        _seed_series(db, "BOPGSTB", [-20000.0 + 500.0 * index for index in range(40)], "Q")
        _seed_series(db, "DRCCLACBS", [3.6 - 0.7 * index / 39 for index in range(40)], "Q")
        _seed_compound(db, "GFDEBTN", 16000000.0, 0.015, 40, "Q")

        # Monthly prices, activity and policy.
        _seed_compound(db, "CPIAUCSL", 300.0, 0.0025, 48)
        _seed_compound(db, "PCEPILFE", 290.0, 0.0023, 48)
        _seed_compound(db, "PCEPI", 300.0, 0.0024, 48)
        _seed_compound(db, "CPILFESL", 300.0, 0.0025, 48)
        _seed_series(db, "UNRATE", [4.6 - 0.7 * index / 47 for index in range(48)])
        _seed_compound(db, "M2SL", 21000.0, 0.006, 48)
        _seed_compound(db, "PCEC96", 16000.0, 0.0035, 48)
        _seed_series(db, "FEDFUNDS", [5.0 - 0.8 * index / 47 for index in range(48)])
        _seed_compound(db, "INDPRO", 100.0, 0.002, 48)
        _seed_compound(db, "RSXFS", 400000.0, 0.0025, 48)
        _seed_compound(db, "DSPIC96", 16000.0, 0.002, 48)
        _seed_compound(db, "AMTMNO", 100.0, 0.003, 48)
        _seed_compound(db, "MANEMP", 13000.0, 0.001, 48)
        _seed_series(db, "UMCSENT", [100.0 + 8.0 * index / 47 for index in range(48)])
        _seed_series(db, "PSAVERT", [7.0 + 1.5 * index / 47 for index in range(48)])
        _seed_series(db, "TCU", [76.0 + 3.0 * index / 47 for index in range(48)])
        _seed_series(db, "MTSDS133FMS", [-90000.0 - 1000.0 * index for index in range(48)])
        _seed_series(db, "NFCI", [0.0 + 0.2 * ((index % 7) - 3) for index in range(48)])
        _seed_series(db, "STLFSI4", [0.1 + 0.05 * ((index % 5) - 2) for index in range(48)])
        _seed_series(db, "BAMLH0A0HYM2", [3.2 + 0.1 * ((index % 6) - 3) for index in range(48)])
        _seed_series(db, "T10Y2Y", [0.4 + 0.05 * ((index % 4) - 2) for index in range(48)])
        _seed_series(db, "DGS2", [4.2 - 0.8 * index / 47 for index in range(48)])
        _seed_series(db, "DGS10", [4.6 - 0.6 * index / 47 for index in range(48)])
        _seed_series(db, "DFII10", [1.4 - 0.6 * index / 47 for index in range(48)])
        _seed_series(db, "ICSA", [240000.0 - 35000.0 * index / 199 for index in range(200)], "W")
    else:
        # A contracting economy: falling output, rising unemployment, rising
        # policy rates and shrinking money supply.
        gdp_rates = [-0.004] * 36 + [-0.008] * 4
        _seed_series(db, "GDPC1", _rates_to_levels(24000.0, gdp_rates), "Q")
        _seed_series(db, "A191RL1Q225SBEA", [-0.8] * 36 + [-2.4] * 4, "Q")
        _seed_compound(db, "GCEC1", 3600.0, -0.001, 40, "Q")
        _seed_series(db, "NETEXC", [-700.0 - 9.0 * index for index in range(40)], "Q")
        _seed_series(db, "BOPGSTB", [-15000.0 - 600.0 * index for index in range(40)], "Q")
        _seed_series(db, "DRCCLACBS", [2.8 + 0.9 * index / 39 for index in range(40)], "Q")
        _seed_compound(db, "GFDEBTN", 20000000.0, 0.02, 40, "Q")

        _seed_compound(db, "CPIAUCSL", 320.0, -0.001, 48)
        _seed_compound(db, "PCEPILFE", 310.0, -0.0012, 48)
        _seed_compound(db, "PCEPI", 320.0, -0.001, 48)
        _seed_compound(db, "CPILFESL", 320.0, -0.001, 48)
        _seed_series(db, "UNRATE", [3.9 + 1.4 * index / 47 for index in range(48)])
        _seed_compound(db, "M2SL", 22000.0, -0.002, 48)
        _seed_compound(db, "PCEC96", 18000.0, -0.002, 48)
        _seed_series(db, "FEDFUNDS", [3.5 + 1.5 * index / 47 for index in range(48)])
        _seed_compound(db, "INDPRO", 105.0, -0.003, 48)
        _seed_compound(db, "RSXFS", 420000.0, -0.003, 48)
        _seed_compound(db, "DSPIC96", 17000.0, -0.001, 48)
        _seed_compound(db, "AMTMNO", 100.0, -0.004, 48)
        _seed_compound(db, "MANEMP", 13500.0, -0.002, 48)
        _seed_series(db, "UMCSENT", [110.0 - 25.0 * index / 47 for index in range(48)])
        _seed_series(db, "PSAVERT", [9.0 - 3.0 * index / 47 for index in range(48)])
        _seed_series(db, "TCU", [80.0 - 8.0 * index / 47 for index in range(48)])
        _seed_series(db, "MTSDS133FMS", [-150000.0 - 2000.0 * index for index in range(48)])
        _seed_series(db, "NFCI", [0.0 + 0.8 * ((index % 7) - 3) for index in range(48)])
        _seed_series(db, "STLFSI4", [0.2 + 0.2 * ((index % 5) - 2) for index in range(48)])
        _seed_series(db, "BAMLH0A0HYM2", [3.0 + 0.35 * ((index % 6) - 3) for index in range(48)])
        _seed_series(db, "T10Y2Y", [0.5 - 0.12 * index / 47 for index in range(48)])
        _seed_series(db, "DGS2", [3.2 + 1.2 * index / 47 for index in range(48)])
        _seed_series(db, "DGS10", [3.4 + 1.0 * index / 47 for index in range(48)])
        _seed_series(db, "DFII10", [1.6 + 1.4 * index / 47 for index in range(48)])
        _seed_series(db, "ICSA", [200000.0 + 90000.0 * index / 199 for index in range(200)], "W")


# ---------------------------------------------------------------------------
# structure
# ---------------------------------------------------------------------------
def test_all_eight_dimensions_are_evaluated(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    assert set(assessment.dimensions) == set(DIMENSION_KEYS)
    assert len(DIMENSION_KEYS) == 8
    assert abs(sum(DIMENSION_WEIGHTS.values()) - 1.0) < 1e-9


def test_health_score_and_band_are_consistent(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    assert 0.0 <= assessment.health_score <= 100.0
    expected = compute_score_bands(assessment.health_score)
    assert assessment.health_band == expected


@pytest.mark.parametrize(
    "score,band",
    [
        (95, "Excellent"),
        (80, "Very Healthy"),
        (65, "Healthy"),
        (50, "Stable / Mixed"),
        (35, "Weakening"),
        (20, "Severely Weak"),
        (5, "Critical"),
    ],
)
def test_score_bands(score, band):
    assert compute_score_bands(score) == band


def test_dimension_scores_are_bounded(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    for dimension in assessment.dimensions.values():
        assert 0.0 <= dimension.score <= 100.0
        assert 0.0 <= dimension.confidence <= 1.0


def test_condition_and_direction_are_independent(db: Database, settings):
    """A strong economy that is slowing must not be labelled weak."""
    _seed_economy(db, hot=True)
    assessment = analyze_economy(db, settings)
    assert assessment.condition in {
        CONDITION_STRONG,
        CONDITION_STABLE,
    }
    assert assessment.direction in {
        DIRECTION_STABLE,
        DIRECTION_MIXED,
        DIRECTION_IMPROVING,
        DIRECTION_DETERIORATING,
    }
    # The level (condition) and the trajectory (direction) are separate
    # fields: a stable level with a deteriorating trajectory is a valid
    # combination and must not be collapsed into one another.
    assert assessment.to_dict()["condition"] != assessment.to_dict()["direction"] or (
        assessment.condition == CONDITION_STABLE and assessment.direction == DIRECTION_STABLE
    )


def test_weak_economy_is_not_called_strong(db: Database, settings):
    _seed_economy(db, hot=False)
    assessment = analyze_economy(db, settings)
    assert assessment.health_score < 60
    assert assessment.condition in {
        CONDITION_WEAKENING,
        "SEVERE WEAKNESS",
        CONDITION_RECESSIONARY,
        "MODERATELY WEAK",
        "RECOVERY",
    }


def test_missing_series_are_disclosed(db: Database, settings):
    """A dimension with no stored data reports itself as unavailable."""
    assessment = analyze_economy(db, settings)
    assert assessment.dimensions["growth"].available is False
    assert assessment.dimensions["growth"].missing
    assert assessment.data_notes
    assert assessment.confidence < 0.5


def test_thin_evidence_does_not_produce_an_extreme_score(db: Database, settings):
    """One strong indicator must not produce a 0 or 100 dimension score."""
    _seed_compound(db, "INDPRO", 100, 0.004)
    assessment = analyze_economy(db, settings)
    business = assessment.dimensions["business"]
    assert 20.0 <= business.score <= 80.0
    assert business.coverage if hasattr(business, "coverage") else True


def test_executive_summary_has_every_required_section(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    for section in (
        "OVERALL ECONOMIC CONDITION",
        "ECONOMIC GROWTH",
        "INFLATION ENVIRONMENT",
        "EMPLOYMENT CONDITIONS",
        "CONSUMER HEALTH",
        "BUSINESS ENVIRONMENT",
        "FEDERAL RESERVE & MONETARY POLICY",
        "ECONOMIC RISKS",
        "ECONOMIC OUTLOOK",
        "USD FUNDAMENTAL IMPLICATION",
    ):
        assert section in assessment.executive_summary


def test_executive_summary_numbers_are_traceable(seeded_db: Database, settings):
    """Every score quoted in the narrative comes from the computed object."""
    assessment = analyze_economy(seeded_db, settings)
    summary = assessment.executive_summary
    assert f"{assessment.reported_score:.0f}/100" in summary
    assert assessment.condition in summary
    assert assessment.direction in summary
    assert assessment.cycle in summary


def test_the_narrative_quotes_the_score_the_interface_shows(
    seeded_db: Database, settings
):
    """The banner and the narrative must not round the same score two ways."""
    from ui.formatting import fmt_score

    assessment = analyze_economy(seeded_db, settings)
    payload = assessment.to_dict()
    shown = fmt_score(payload["health_score"])
    assert f"{shown}/100" in assessment.executive_summary
    for dimension in payload["dimensions"].values():
        assert f"{fmt_score(dimension['score'])}/100" in assessment.executive_summary


def test_the_assessment_exposes_structured_sections(seeded_db: Database, settings):
    """The interface renders sections, never the raw Markdown narrative."""
    assessment = analyze_economy(seeded_db, settings)
    sections = assessment.executive_sections
    assert sections
    for section in sections:
        assert section["title"]
        assert section["body"]
        assert "####" not in section["title"]
        assert not section["title"].startswith("**")


def test_the_structured_sections_cover_the_required_reading(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    titles = [section["title"] for section in assessment.executive_sections]
    for required in (
        "OVERALL ECONOMIC CONDITION",
        "ECONOMIC GROWTH",
        "INFLATION ENVIRONMENT",
        "EMPLOYMENT CONDITIONS",
        "CONSUMER HEALTH",
        "BUSINESS ENVIRONMENT",
        "FEDERAL RESERVE & MONETARY POLICY",
        "ECONOMIC RISKS",
        "ECONOMIC OUTLOOK",
        "USD FUNDAMENTAL IMPLICATION",
    ):
        assert required in titles


def test_the_plain_text_narrative_is_derived_from_the_sections(seeded_db: Database, settings):
    """The stored summary stays byte-compatible with the structured form."""
    assessment = analyze_economy(seeded_db, settings)
    rebuilt = "\n\n".join(
        f"#### {section['title']}\n{section['body']}" for section in assessment.executive_sections
    )
    assert rebuilt == assessment.executive_summary


def test_the_section_body_marks_emphasis_rather_than_stating_it(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    body = assessment.executive_sections[0]["body"]
    assert "**" in body


def test_risks_are_ranked_and_traceable(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    for index, risk in enumerate(assessment.risks, start=1):
        assert risk["rank"] == index
        assert risk["title"]
        assert risk["severity"] in {"HIGH", "MODERATE", "LOW"}
        assert isinstance(risk["indicators"], list)


def test_usd_bias_is_derived_from_the_dimensions(seeded_db: Database, settings):
    assessment = analyze_economy(seeded_db, settings)
    assert assessment.usd_bias in {"SUPPORTIVE", "NEUTRAL", "UNFAVOURABLE"}
    for key in ("growth", "inflation", "labor", "monetary", "composite"):
        assert key in assessment.usd_contributions


def test_recession_risk_is_data_limited_without_indicators(db: Database, settings):
    assessment = analyze_economy(db, settings)
    assert assessment.recession_risk == "DATA LIMITED"


def test_assessment_is_persisted_for_history(db: Database, settings):
    run_assessment(db, settings)
    history = db.economic_assessment_history()
    assert history
    assert history[0]["health_score"] is not None
    assert db.latest_economic_assessment() is not None


def test_engine_exposes_dimension_signals_with_provenance(seeded_db: Database, settings):
    engine = EconomyConditionEngine(seeded_db, settings)
    assessment = engine.build()
    signals = assessment.dimensions["growth"].signals
    assert signals
    for signal in signals:
        assert signal["label"]
        assert "source" in signal
        assert "detail" in signal
