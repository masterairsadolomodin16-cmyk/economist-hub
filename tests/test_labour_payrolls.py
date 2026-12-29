"""Non-farm payrolls in the labour readings, and the scarcity attribution.

Payroll employment is the series the labour frameworks in the reference
library ask for and the terminal did not hold: four frameworks were marked
*partial* because ``PAYEMS`` was missing.  These tests are the guard on the
fix - that payrolls are tracked, that they reach both labour readings, that
the reading is not captured by the trending *level* of the series, and that
adding the series closed the coverage gap rather than merely hiding it.

They also guard the attribution: the scarcity read travels with the USD
regime so the two can never be quoted apart, and it does so *without*
entering the score, because the regime's liquidity pillar already carries
the same four scarcity drivers.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics import usd_scarcity as scarcity  # noqa: E402
from analytics.economic_condition import analyze_economy  # noqa: E402
from analytics.frameworks import get_library, indicator_coverage  # noqa: E402
from analytics.usd_regime import compute_regime  # noqa: E402
from config import (  # noqa: E402
    ECONOMIC_SERIES,
    FRED_LABELS,
    FRED_UNITS,
    INDICATOR_REGISTRY,
)

PAYROLL_SERIES = "PAYEMS"


def _seed_payrolls(db, values: list[float]) -> None:
    """A monthly payroll series, 48 observations."""
    db.upsert_macro_observations(
        PAYROLL_SERIES,
        [
            {
                "obs_date": f"{2022 + i // 12:04d}-{i % 12 + 1:02d}-01",
                "value": value,
                "vintage_date": "2026-12-01",
            }
            for i, value in enumerate(values)
        ],
    )


# ---------------------------------------------------------------------------
# The series is tracked
# ---------------------------------------------------------------------------
def test_payrolls_are_a_tracked_series() -> None:
    """The hub knows what payrolls are and where they come from."""
    assert PAYROLL_SERIES in ECONOMIC_SERIES
    assert FRED_LABELS[PAYROLL_SERIES]
    assert FRED_UNITS[PAYROLL_SERIES]
    entry = INDICATOR_REGISTRY[PAYROLL_SERIES]
    assert entry["category"] == "labor"
    assert entry["polarity"] == "higher_hawkish", "more jobs is a stronger dollar"
    assert entry["tier"] == "official"


def test_payrolls_close_the_framework_coverage_gap() -> None:
    """No framework may still be waiting for the series the hub now holds."""
    library = get_library()
    required_by = [
        framework
        for framework in library.frameworks.values()
        if PAYROLL_SERIES in framework.indicators
    ]
    assert required_by, "the catalogue must actually ask for payrolls"

    covered = indicator_coverage({PAYROLL_SERIES}, library=library)
    for framework in required_by:
        entry = next(item for item in covered if item["id"] == framework.id)
        assert PAYROLL_SERIES not in entry["missing"]


# ---------------------------------------------------------------------------
# The labour readings
# ---------------------------------------------------------------------------
def test_the_economic_condition_reads_payrolls(seeded_db) -> None:
    """The labour dimension carries payroll employment."""
    _seed_payrolls(seeded_db, [150000 + i * 200 for i in range(48)])
    assessment = analyze_economy(seeded_db)
    labour = assessment.dimensions["labor"]
    series = [signal.get("series_id") for signal in labour.signals]
    assert PAYROLL_SERIES in series, "the labour dimension must observe payrolls"
    assert labour.confidence > 0.0


def test_the_usd_regime_reads_payrolls(seeded_db) -> None:
    """The regime's labour pillar carries the change in payroll employment."""
    _seed_payrolls(seeded_db, [150000 + i * 200 for i in range(48)])
    regime = compute_regime(seeded_db)
    labour = regime.pillars["labor"]
    signals = {signal.key: signal for signal in labour.signals}
    assert "payrolls_3m" in signals
    assert signals["payrolls_3m"].available is True
    assert signals["payrolls_3m"].as_of


def test_a_labour_market_without_payrolls_is_reported_as_missing(seeded_db) -> None:
    """With no payroll series stored, the reading says so instead of guessing."""
    regime = compute_regime(seeded_db)
    signals = {signal.key: signal for signal in regime.pillars["labor"].signals}
    assert signals["payrolls_3m"].available is False
    assert signals["payrolls_3m"].detail == "no data"


def test_falling_payrolls_weaken_the_read(seeded_db) -> None:
    """Losing jobs must not read like gaining them."""
    # A downturn that steepens: the three-month change is falling, so both
    # halves of the signal - the level of job creation and the pace against
    # the series' own norm - are negative.
    _seed_payrolls(seeded_db, [160000 - i * i * 8 for i in range(48)])
    regime = compute_regime(seeded_db)
    signals = {signal.key: signal for signal in regime.pillars["labor"].signals}
    payrolls = signals["payrolls_3m"]
    assert payrolls.value < 0, "the three-month change must be negative"
    assert payrolls.normalised < 0, "a shrinking payroll base is dovish"


def test_the_reading_follows_the_change_not_the_level(seeded_db) -> None:
    """A large payroll base that is not growing is not a strong labour market.

    The level of payroll employment trends upward, so the z-score of the
    level is always positive; reading it would make every growing economy
    look hawkish.  The reading follows the change in employment instead.
    """
    # A very large payroll base that is standing still.
    _seed_payrolls(seeded_db, [400000.0] * 48)
    flat = compute_regime(seeded_db)
    flat_signal = {s.key: s for s in flat.pillars["labor"].signals}["payrolls_3m"]

    # A much smaller payroll base that is adding 300K jobs a month.
    _seed_payrolls(seeded_db, [150000 + i * 300 for i in range(48)])
    growing = compute_regime(seeded_db)
    growing_signal = {s.key: s for s in growing.pillars["labor"].signals}["payrolls_3m"]

    assert flat_signal.value == pytest.approx(0.0)
    assert flat_signal.normalised == 0.0, "a standing-still payroll base is neutral"
    assert growing_signal.value == pytest.approx(900.0)  # a constant 300K a month
    assert growing_signal.normalised > flat_signal.normalised
    assert "pace +0.00" in growing_signal.detail, "a constant pace carries no pace signal"


# ---------------------------------------------------------------------------
# The scarcity attribution
# ---------------------------------------------------------------------------
def test_the_regime_carries_the_scarcity_attribution(seeded_db) -> None:
    """The dollar's call travels with the answer to "what is carrying it"."""
    regime = compute_regime(seeded_db)
    assert regime.scarcity is None

    read = scarcity.compute_scarcity(seeded_db, regime=regime)
    assert regime.scarcity is not None
    assert regime.scarcity["verdict"] == read.verdict
    assert regime.scarcity["observed"]
    assert regime.scarcity["implication"]


def test_the_attribution_does_not_change_the_regime_score(seeded_db) -> None:
    """The scarcity index never enters the score.

    The regime's liquidity pillar already carries the scarcity drivers
    (NFCI, STLFSI4, DFII10, M2SL), so adding the scarcity index to the
    score would count the same four series twice.
    """
    regime = compute_regime(seeded_db)
    before = regime.composite
    before_regime = regime.regime_score
    before_pillars = {key: pillar.score for key, pillar in regime.pillars.items()}

    scarcity.compute_scarcity(seeded_db, regime=regime)

    assert regime.composite == before
    assert regime.regime_score == before_regime
    assert {key: pillar.score for key, pillar in regime.pillars.items()} == before_pillars


def test_the_attribution_is_serialised_with_the_regime(seeded_db) -> None:
    regime = compute_regime(seeded_db)
    scarcity.compute_scarcity(seeded_db, regime=regime)
    payload = regime.to_dict()
    assert payload["scarcity"]["verdict"]
    assert payload["scarcity"]["scarcity_index"] is not None
    assert payload["scarcity"]["fundamentals_index"] is not None
