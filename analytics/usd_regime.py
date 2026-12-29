"""USD regime engine - institutional four-pillar scorecard.

The engine turns the hub's macro layer (FRED observations + calendar surprises)
into a single USD read.  It publishes **two scales** built from the same
numbers:

* the **legacy scale** - ``pillar.score`` / ``report.composite`` on ``0..100``
  where ``50`` is perfectly neutral.  This scale is unchanged since the first
  release; the dashboard badge and the existing test-suite depend on it.
* the **regime scale** - ``pillar.regime_score`` / ``report.regime_score`` on
  ``-100..+100`` where ``0`` is neutral, ``+100`` is an extremely bullish USD
  and ``-100`` an extremely bearish one.

For every pillar and for the composite
``regime_score = 2 * (score - 50)``, so the two scales can never disagree.

Pillars and weights
-------------------
=========================  ======  ============================================
Pillar                     Weight  Core inputs
=========================  ======  ============================================
``growth``                 0.30    GDPC1, PCEC96, GCEC1, NETEXC, ISM/PMI
``inflation``              0.30    CPIAUCSL, PCEPILFE, CPI/PCE surprises
``labor``                  0.20    UNRATE, PAYEMS, payroll & claims surprises
``liquidity``              0.20    M2SL, FEDFUNDS, 2s10s, RBUSBIS,
                                   DTWEXBGS, DXY
=========================  ======  ============================================

The weights live in :data:`PILLAR_WEIGHTS` and are used twice: to blend the
pillar scores into the composite and to blend the pillar coverages into the
report coverage.  They are plain module-level constants so a deployment can
override them at import time (``usd_regime.PILLAR_WEIGHTS["growth"] = 0.35``).

Optional (Phase-2) inputs are *additional* signals with their own, smaller
weights: ``INDPRO`` / ``AMTMNO`` (growth), ``CPILFESL`` / ``PCEPI``
(inflation), ``ICSA`` / ``DRCCLACBS`` (labor) and ``T10Y2Y`` / ``DFII10`` /
``NFCI`` / ``STLFSI4`` (liquidity).

Normalisation
-------------
Every signal is expressed on a common ``-1 .. +1`` scale where ``+1`` is
maximally bullish for the USD:

* *Level / momentum signals* are z-scored against their own trailing history
  (``settings.regime_lookback`` observations, default 60) and clipped at
  ``z / 2`` - a two-sigma deviation saturates the scale.  Signals whose
  history is too short or too flat return ``None`` and contribute ``0``.
* *Derived-rate signals* (YoY / QoQ / MoM) blend the z-score of the derived
  rate with the z-score of the level (50/50) so that both the direction and
  the deviation from the trend are captured.
* *Policy-rate signals* measure the gap to a 4.00 % neutral policy rate and
  clip it at +/- 1 pp.
* *Curve signals* measure the 2s10s spread in basis points and clip it at
  +/- 50 bp.
* *Payroll signals* read the three-month change in non-farm payroll
  employment on two axes: the level of that change against zero (jobs added
  are strength, jobs shed are weakness, +/- 500K is a full-range reading) and
  the same change against its own trailing history (is hiring running above
  or below its recent norm).  The two are averaged.  The *level* of payroll
  employment is never read directly: it trends upward, so its z-score is
  always positive.
* *Calendar-surprise signals* scale the raw surprise so that ``1.0`` means
  "a big miss or beat" (0.15 pp for percentage indicators, 5 % of the
  forecast for large unit indicators, 3 % of the forecast otherwise) and blend
  the matches with a 30-day exponential recency decay and the event impact
  rank.

Missing data
------------
A signal whose series is absent from the database is marked
``available = False`` and contributes nothing to its pillar - a value is
never fabricated.  Pillar **coverage** is the share of *core* signals that are
available, so the optional Phase-2 series can never dilute the coverage of a
pillar that is otherwise complete.  The report coverage is the weight-weighted
average of the four pillar coverages.

Confidence
----------
``confidence`` (0-1) expresses how well the published regime call is backed by
enough, sufficiently fresh data::

    confidence = 0.45 * coverage
               + 0.30 * freshness
               + 0.25 * breadth

* ``coverage`` - the report coverage described above.
* ``freshness`` - ``1.0`` while the newest observation is at most 7 days old,
  decaying linearly to ``0.0`` at 180 days (``0.5`` when the age of the data
  cannot be determined at all).
* ``breadth`` - available signals divided by expected signals.

When the report coverage falls below :data:`INSUFFICIENT_COVERAGE` (0.5) the
report is flagged ``insufficient_data = True``, the confidence is capped at
0.4 and a note states the limitation - a thin dataset never produces a
confident-looking score.

Regime labels and transitions
-----------------------------
The regime score is bucketed into nine labels:

=========================  ==================================
Regime score               Label
=========================  ==================================
``>= +80``                 Extremely Bullish USD
``>= +50``                 Strongly Bullish USD
``>= +25``                 Moderately Bullish USD
``>= +10``                 Mildly Bullish USD
``-10 .. +10``             Neutral
``-25 .. -10``             Mildly Bearish USD
``-50 .. -25``             Moderately Bearish USD
``-80 .. -50``             Strongly Bearish USD
``<= -80``                 Extremely Bearish USD
=========================  ==================================

Transitions compare the current label with the last row of the
``regime_history`` table.  That table is owned by another layer and may not
exist yet, so it is read defensively (inside ``try``/``except`` and by
inspecting ``PRAGMA table_info``); when it is missing the engine falls back to
"no prior regime recorded" and simply reports no transition.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from config import Settings, get_settings
from db.database import Database
from analytics.frameworks import get_library, ground_pillar

LOGGER = logging.getLogger(__name__)

PILLAR_KEYS = ("growth", "inflation", "labor", "liquidity")

PILLAR_LABELS = {
    "growth": "Growth",
    "inflation": "Inflation",
    "labor": "Labor",
    "liquidity": "Liquidity & FX",
}

#: Pillar weights - used for the composite *and* for the report coverage.
#: They are deliberately plain dict entries so a deployment can retune them.
PILLAR_WEIGHTS = {
    "growth": 0.30,
    "inflation": 0.30,
    "labor": 0.20,
    "liquidity": 0.20,
}

BIAS_HAWKISH = "Hawkish"
BIAS_NEUTRAL = "Neutral"
BIAS_DOVISH = "Dovish"

#: The three-month change in payroll employment, in thousands, that reads as
#: a full-range signal: +500K is as strong a labour market as this scale
#: reports, -500K as weak.  It is the level half of the payroll signal; the
#: pace half reads the same change against its own trailing history.
PAYROLL_JOB_CREATION_SCALE = 500.0

# --- regime scale labels ---------------------------------------------------
REGIME_EXTREME_BULLISH = "Extremely Bullish USD"
REGIME_STRONG_BULLISH = "Strongly Bullish USD"
REGIME_MODERATE_BULLISH = "Moderately Bullish USD"
REGIME_MILD_BULLISH = "Mildly Bullish USD"
REGIME_NEUTRAL = "Neutral"
REGIME_MILD_BEARISH = "Mildly Bearish USD"
REGIME_MODERATE_BEARISH = "Moderately Bearish USD"
REGIME_STRONG_BEARISH = "Strongly Bearish USD"
REGIME_EXTREME_BEARISH = "Extremely Bearish USD"

#: Ordered from the most bearish to the most bullish label.
REGIME_ORDER: tuple[str, ...] = (
    REGIME_EXTREME_BEARISH,
    REGIME_STRONG_BEARISH,
    REGIME_MODERATE_BEARISH,
    REGIME_MILD_BEARISH,
    REGIME_NEUTRAL,
    REGIME_MILD_BULLISH,
    REGIME_MODERATE_BULLISH,
    REGIME_STRONG_BULLISH,
    REGIME_EXTREME_BULLISH,
)

#: Rank of every label - used to describe a transition direction.
REGIME_RANK: dict[str, int] = {label: idx for idx, label in enumerate(REGIME_ORDER)}

#: Report coverage below this value means the regime call is not publishable
#: as a confident read.
INSUFFICIENT_COVERAGE = 0.5

#: Confidence ceiling applied when the coverage is insufficient.
INSUFFICIENT_CONFIDENCE_CAP = 0.4

#: Freshness window (days) used by the confidence formula.
FRESHNESS_FULL_DAYS = 7
FRESHNESS_ZERO_DAYS = 180


def regime_label_for(regime_score: float) -> str:
    """Bucket a ``-100..+100`` regime score into one of the nine labels."""
    score = float(regime_score)
    if score >= 80:
        return REGIME_EXTREME_BULLISH
    if score >= 50:
        return REGIME_STRONG_BULLISH
    if score >= 25:
        return REGIME_MODERATE_BULLISH
    if score >= 10:
        return REGIME_MILD_BULLISH
    if score > -10:
        return REGIME_NEUTRAL
    if score > -25:
        return REGIME_MILD_BEARISH
    if score > -50:
        return REGIME_MODERATE_BEARISH
    if score > -80:
        return REGIME_STRONG_BEARISH
    return REGIME_EXTREME_BEARISH


@dataclass
class Signal:
    """A single normalised indicator inside a pillar."""

    key: str
    label: str
    pillar: str
    value: float | None = None
    normalised: float = 0.0
    weight: float = 1.0
    detail: str = ""
    direction: str = "neutral"
    available: bool = True
    optional: bool = False
    as_of: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "pillar": self.pillar,
            "value": self.value,
            "normalised": self.normalised,
            "weight": self.weight,
            "detail": self.detail,
            "direction": self.direction,
            "available": self.available,
            "optional": self.optional,
            "as_of": self.as_of,
        }


@dataclass
class Pillar:
    """Aggregated score for one of the four pillars."""

    key: str
    label: str
    score: float = 50.0
    signals: list[Signal] = field(default_factory=list)
    coverage: float = 0.0
    regime_score: float = 0.0
    #: The framework this pillar was judged against, with its citations.
    framework: dict[str, Any] = field(default_factory=dict)
    #: The evidence that was observed before the reading was made.
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "score": round(self.score, 1),
            "regime_score": round(self.regime_score, 1),
            "coverage": round(self.coverage, 2),
            "signals": [s.to_dict() for s in self.signals],
            "framework": self.framework,
            "evidence": self.evidence,
        }


@dataclass
class RegimeReport:
    """The full USD regime assessment."""

    composite: float = 50.0
    bias: str = BIAS_NEUTRAL
    strength: str = "Mild"
    pillars: dict[str, Pillar] = field(default_factory=dict)
    generated_at: str = ""
    staleness_days: float | None = None
    notes: list[str] = field(default_factory=list)
    drivers: list[dict[str, Any]] = field(default_factory=list)
    # --- regime scale (new) ---------------------------------------------
    regime_score: float = 0.0
    regime_label: str = REGIME_NEUTRAL
    confidence: float = 0.0
    coverage: float = 0.0
    insufficient_data: bool = False
    transitions: list[dict[str, Any]] = field(default_factory=list)
    historical_regime: str | None = None
    #: Which leg is carrying the dollar: the scarcity read, attached to the
    #: regime as an attribution.  It never enters the score - the liquidity
    #: pillar already carries the scarcity drivers (NFCI, STLFSI4, DFII10,
    #: M2SL), so adding the scarcity index to the score would count the same
    #: four series twice.  It travels with the call so that no consumer can
    #: quote the regime without saying what is behind it.
    scarcity: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "composite": round(self.composite, 1),
            "bias": self.bias,
            "strength": self.strength,
            "regime_score": round(self.regime_score, 1),
            "regime_label": self.regime_label,
            "confidence": round(self.confidence, 3),
            "coverage": round(self.coverage, 2),
            "insufficient_data": self.insufficient_data,
            "transitions": self.transitions,
            "historical_regime": self.historical_regime,
            "scarcity": self.scarcity,
            "generated_at": self.generated_at,
            "staleness_days": self.staleness_days,
            "pillars": {k: v.to_dict() for k, v in self.pillars.items()},
            "notes": self.notes,
            "drivers": self.drivers,
        }

    def summary(self) -> str:
        return (
            f"{self.bias} ({self.strength}) - composite {self.composite:.1f}/100 "
            f"as of {self.generated_at}"
        )


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------
def _safe(values: Iterable[float | None]) -> list[float]:
    return [float(v) for v in values if v is not None]


def _pct_change(values: Sequence[float], periods: int) -> float | None:
    """Percentage change between the last value and ``periods`` observations back."""
    if len(values) <= periods:
        return None
    old, new = values[-1 - periods], values[-1]
    if old in (0, None) or old == 0:
        return None
    return (new - old) / abs(old) * 100.0


def _diff(values: Sequence[float], periods: int) -> float | None:
    """Absolute difference against ``periods`` observations back."""
    if len(values) <= periods:
        return None
    return values[-1] - values[-1 - periods]


def _zscore(values: Sequence[float], window: int) -> float | None:
    """Z-score of the latest value against its own trailing history.

    Returns ``None`` when the history is too short or too flat to be
    informative - the caller can then fall back to another representation.
    """
    sample = _safe(values)[-max(2, window):]
    if len(sample) < 4:
        return None
    latest = sample[-1]
    history = sample[:-1] if len(sample) > 4 else sample
    mean = sum(history) / len(history)
    variance = sum((v - mean) ** 2 for v in history) / len(history)
    std = math.sqrt(variance)
    if std < 1e-9:
        return None
    return (latest - mean) / std


def _clip(value: float, limit: float = 1.0) -> float:
    return max(-limit, min(limit, value))


def _sign_label(value: float, threshold: float = 0.05) -> str:
    if value > threshold:
        return "hawkish"
    if value < -threshold:
        return "dovish"
    return "neutral"


def _derived_series(history: Sequence[dict[str, Any]], kind: str) -> list[float]:
    """Build a derived series (YoY %, QoQ %, level diff) from raw observations."""
    values = [float(row["value"]) for row in history if row.get("value") is not None]
    series: list[float] = []
    if kind == "yoy":
        for i in range(12, len(values)):
            base = values[i - 12]
            if base:
                series.append((values[i] - base) / abs(base) * 100.0)
    elif kind == "qoq":
        for i in range(4, len(values)):
            base = values[i - 4]
            if base:
                series.append((values[i] - base) / abs(base) * 100.0)
    elif kind == "mom":
        for i in range(1, len(values)):
            base = values[i - 1]
            if base:
                series.append((values[i] - base) / abs(base) * 100.0)
    elif kind == "diff_mom":
        for i in range(1, len(values)):
            series.append(values[i] - values[i - 1])
    elif kind == "diff_3m":
        for i in range(3, len(values)):
            series.append(values[i] - values[i - 3])
    elif kind.startswith("diff_") and kind[5:].isdigit():
        # Difference against N observations back - used by the optional
        # Phase-2 series (weekly claims, quarterly delinquency rate, ...).
        periods = int(kind[5:])
        for i in range(periods, len(values)):
            series.append(values[i] - values[i - periods])
    else:  # level
        series = values
    return series


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
class UsdRegimeEngine:
    """Builds the four pillar USD regime scorecard from the hub database."""

    def __init__(
        self,
        db: Database,
        settings: Settings | None = None,
        *,
        lookback: int | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.lookback = lookback or self.settings.regime_lookback
        self.hawkish_threshold = self.settings.hawkish_threshold
        self.dovish_threshold = self.settings.dovish_threshold
        self.notes: list[str] = []

    # ------------------------------------------------------------------
    def build_report(self) -> RegimeReport:
        self.notes = []
        pillars = {
            "growth": self._growth_pillar(),
            "inflation": self._inflation_pillar(),
            "labor": self._labor_pillar(),
            "liquidity": self._liquidity_pillar(),
        }

        composite = 0.0
        regime_score = 0.0
        total_weight = 0.0
        for key, weight in PILLAR_WEIGHTS.items():
            pillar = pillars.get(key)
            if pillar is None or pillar.coverage <= 0:
                continue
            composite += pillar.score * weight
            regime_score += pillar.regime_score * weight
            total_weight += weight

        if total_weight > 0:
            composite = composite / total_weight
            regime_score = regime_score / total_weight
        else:
            composite = 50.0
            regime_score = 0.0
            self.notes.append("No macro data available - regime defaults to Neutral.")

        bias = (
            BIAS_HAWKISH
            if composite >= self.hawkish_threshold
            else BIAS_DOVISH
            if composite <= self.dovish_threshold
            else BIAS_NEUTRAL
        )
        distance = abs(composite - 50.0)
        strength = "Strong" if distance >= 20 else "Moderate" if distance >= 10 else "Mild"

        generated_at = (
            datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )

        coverage = self._report_coverage(pillars)
        confidence, insufficient = self._confidence(pillars, coverage)
        historical_regime, transitions = self._regime_transitions(
            regime_score, regime_label_for(regime_score), generated_at
        )

        report = RegimeReport(
            composite=composite,
            bias=bias,
            strength=strength,
            pillars=pillars,
            generated_at=generated_at,
            notes=self.notes,
            drivers=self._top_drivers(pillars),
            regime_score=regime_score,
            regime_label=regime_label_for(regime_score),
            confidence=confidence,
            coverage=coverage,
            insufficient_data=insufficient,
            transitions=transitions,
            historical_regime=historical_regime,
        )
        report.staleness_days = self._staleness_days()
        return report

    # ------------------------------------------------------------------
    # Pillars
    # ------------------------------------------------------------------
    def _growth_pillar(self) -> Pillar:
        signals: list[Signal] = [
            self._history_signal(
                key="real_gdp_qoq",
                label="Real GDP QoQ",
                series_id="GDPC1",
                kind="qoq",
                pillar="growth",
                weight=0.35,
                unit="%",
            ),
            self._history_signal(
                key="real_consumption_yoy",
                label="Real consumer spending YoY",
                series_id="PCEC96",
                kind="yoy",
                pillar="growth",
                weight=0.20,
                unit="%",
            ),
            self._history_signal(
                key="gov_consumption_yoy",
                label="Real gov't consumption YoY",
                series_id="GCEC1",
                kind="yoy",
                pillar="growth",
                weight=0.10,
                unit="%",
            ),
            self._history_signal(
                key="net_exports",
                label="Net exports trend",
                series_id="NETEXC",
                kind="yoy",
                pillar="growth",
                weight=0.10,
                unit="%",
            ),
            self._calendar_signal(
                key="ism_pmi_surprise",
                label="ISM / PMI surprises",
                keywords=("ism", "pmi"),
                pillar="growth",
                weight=0.25,
            ),
            # --- optional Phase-2 inputs ---------------------------------
            self._history_signal(
                key="industrial_production_yoy",
                label="Industrial production YoY",
                series_id="INDPRO",
                kind="yoy",
                pillar="growth",
                weight=0.08,
                unit="%",
                optional=True,
            ),
            self._history_signal(
                key="manufacturing_new_orders_yoy",
                label="Manufacturers' new orders YoY",
                series_id="AMTMNO",
                kind="yoy",
                pillar="growth",
                weight=0.07,
                unit="%",
                optional=True,
            ),
        ]
        return self._build_pillar("growth", signals)

    def _inflation_pillar(self) -> Pillar:
        signals: list[Signal] = [
            self._history_signal(
                key="cpi_yoy",
                label="CPI YoY",
                series_id="CPIAUCSL",
                kind="yoy",
                pillar="inflation",
                weight=0.40,
                unit="%",
            ),
            self._history_signal(
                key="core_pce_yoy",
                label="Core PCE YoY",
                series_id="PCEPILFE",
                kind="yoy",
                pillar="inflation",
                weight=0.35,
                unit="%",
            ),
            self._calendar_signal(
                key="inflation_surprise",
                label="CPI / PCE surprises",
                keywords=("cpi", "pce"),
                pillar="inflation",
                weight=0.25,
            ),
            # --- optional Phase-2 inputs ---------------------------------
            self._history_signal(
                key="core_cpi_yoy",
                label="Core CPI YoY",
                series_id="CPILFESL",
                kind="yoy",
                pillar="inflation",
                weight=0.15,
                unit="%",
                optional=True,
            ),
            self._history_signal(
                key="headline_pce_yoy",
                label="Headline PCE YoY",
                series_id="PCEPI",
                kind="yoy",
                pillar="inflation",
                weight=0.15,
                unit="%",
                optional=True,
            ),
        ]
        return self._build_pillar("inflation", signals)

    def _labor_pillar(self) -> Pillar:
        signals: list[Signal] = [
            self._history_signal(
                key="unemployment_trend",
                label="Unemployment vs trend",
                series_id="UNRATE",
                kind="level",
                pillar="labor",
                weight=0.30,
                unit="pp",
                invert=True,
            ),
            self._history_signal(
                key="unemployment_3m",
                label="Unemployment 3m change",
                series_id="UNRATE",
                kind="diff_3m",
                pillar="labor",
                weight=0.25,
                unit="pp",
                invert=True,
            ),
            self._calendar_signal(
                key="payroll_surprise",
                label="Payroll / wages surprises",
                keywords=("nonfarm", "payroll", "wages", "hourly earnings"),
                pillar="labor",
                weight=0.30,
            ),
            self._calendar_signal(
                key="claims_surprise",
                label="Jobless claims surprises",
                keywords=("claims",),
                pillar="labor",
                weight=0.15,
                invert=True,
            ),
            # --- optional Phase-2 inputs ---------------------------------
            self._payroll_signal(),
            self._history_signal(
                key="initial_claims_change",
                label="Initial claims 4w change",
                series_id="ICSA",
                kind="diff_4",
                pillar="labor",
                weight=0.12,
                unit="K",
                invert=True,
                optional=True,
            ),
            self._history_signal(
                key="credit_card_delinquency",
                label="Card delinquency 4q change",
                series_id="DRCCLACBS",
                kind="diff_4",
                pillar="labor",
                weight=0.08,
                unit="pp",
                invert=True,
                optional=True,
            ),
        ]
        return self._build_pillar("labor", signals)

    def _liquidity_pillar(self) -> Pillar:
        signals: list[Signal] = [
            self._history_signal(
                key="m2_yoy",
                label="M2 YoY",
                series_id="M2SL",
                kind="yoy",
                pillar="liquidity",
                weight=0.20,
                unit="%",
            ),
            self._policy_signal(),
            self._curve_signal(),
            self._history_signal(
                key="real_broad_dollar_yoy",
                label="Real broad dollar YoY",
                series_id="RBUSBIS",
                kind="yoy",
                pillar="liquidity",
                weight=0.15,
                unit="%",
            ),
            self._history_signal(
                key="nominal_broad_dollar_yoy",
                label="Nominal broad dollar YoY",
                series_id="DTWEXBGS",
                kind="yoy",
                pillar="liquidity",
                weight=0.15,
                unit="%",
            ),
            self._market_signal(),
            # --- optional Phase-2 inputs ---------------------------------
            self._t10y2y_signal(),
            self._history_signal(
                key="real_10y_yield",
                label="10Y real yield vs trend",
                series_id="DFII10",
                kind="level",
                pillar="liquidity",
                weight=0.10,
                unit="%",
                optional=True,
            ),
            self._history_signal(
                key="financial_conditions",
                label="National financial conditions",
                series_id="NFCI",
                kind="level",
                pillar="liquidity",
                weight=0.10,
                optional=True,
            ),
            self._history_signal(
                key="financial_stress",
                label="St. Louis financial stress",
                series_id="STLFSI4",
                kind="level",
                pillar="liquidity",
                weight=0.10,
                invert=True,
                optional=True,
            ),
        ]
        return self._build_pillar("liquidity", signals)

    # ------------------------------------------------------------------
    # Signal builders
    # ------------------------------------------------------------------
    def _history_signal(
        self,
        *,
        key: str,
        label: str,
        series_id: str,
        kind: str,
        pillar: str,
        weight: float,
        unit: str = "",
        invert: bool = False,
        optional: bool = False,
    ) -> Signal:
        history = self.db.macro_history(series_id)
        if not history:
            if not optional:
                self.notes.append(f"{label}: no {series_id} data in the database.")
            return Signal(
                key=key,
                label=label,
                pillar=pillar,
                weight=weight,
                detail="no data",
                available=False,
                optional=optional,
            )

        derived = _derived_series(history, kind)
        if not derived:
            if not optional:
                self.notes.append(f"{label}: insufficient history for {series_id}.")
            return Signal(
                key=key,
                label=label,
                pillar=pillar,
                weight=weight,
                detail="insufficient history",
                available=False,
                optional=optional,
            )

        latest = derived[-1]
        raw_values = [float(row["value"]) for row in history if row.get("value") is not None]
        z_derived = _zscore(derived, self.lookback)
        z_level = _zscore(raw_values, self.lookback)
        if z_derived is not None and z_level is not None:
            # Momentum (deviation of the derived rate) blended with pressure
            # (level versus its own trend).
            z = 0.5 * z_derived + 0.5 * z_level
        elif z_derived is not None:
            z = z_derived
        else:
            z = z_level
        normalised = 0.0 if z is None else _clip(z / 2.0)
        if invert:
            normalised = -normalised

        latest_obs = history[-1]
        obs_date = str(latest_obs.get("obs_date") or "")
        detail = f"{latest:+.2f}{unit} | {obs_date}"
        if kind in {"yoy", "qoq", "mom"}:
            detail = f"{latest:+.2f}% | {obs_date}"

        return Signal(
            key=key,
            label=label,
            pillar=pillar,
            value=latest,
            normalised=normalised,
            weight=weight,
            detail=detail,
            direction=_sign_label(normalised),
            optional=optional,
            as_of=obs_date or None,
        )

    def _payroll_signal(self) -> Signal:
        """Job creation: how many jobs, and at what pace.

        Two questions are answered at once, because neither alone is enough.

        The *level* of payroll employment trends upward, so a z-score of the
        level is always positive - reading it would make every growing
        economy look hawkish.  Only the change in employment is read: the
        three-month change is measured against zero, so jobs added are
        strength and jobs shed are weakness.

        The *pace* is read against its own trailing history, because the
        absolute number of jobs added has no published benchmark - a
        500K three-month swing is a full-range reading, while the pace
        against the last five years says whether hiring is running hot or
        cold relative to its own norm.

        The unemployment rate answers the state of the labour market badly
        and late; this is the timely half of the labour read.
        """
        history = self.db.macro_history("PAYEMS")
        if not history:
            return Signal(
                key="payrolls_3m",
                label="Non-farm payrolls 3m change",
                pillar="labor",
                weight=0.15,
                detail="no data",
                available=False,
                optional=True,
            )
        derived = _derived_series(history, "diff_3m")
        if not derived:
            return Signal(
                key="payrolls_3m",
                label="Non-farm payrolls 3m change",
                pillar="labor",
                weight=0.15,
                detail="insufficient history",
                available=False,
                optional=True,
            )
        latest = derived[-1]
        # The level: jobs added (positive) or shed (negative) over three
        # months, on a scale where +/-500K is a full-range reading.
        level = _clip(latest / PAYROLL_JOB_CREATION_SCALE)
        # The pace: the same change against its own trailing history.
        z = _zscore(derived, self.lookback)
        pace = 0.0 if z is None else _clip(z / 2.0)
        normalised = _clip(0.5 * level + 0.5 * pace)
        obs_date = str(history[-1].get("obs_date") or "") or None
        return Signal(
            key="payrolls_3m",
            label="Non-farm payrolls 3m change",
            pillar="labor",
            value=latest,
            normalised=normalised,
            weight=0.15,
            detail=(
                f"{latest:+,.0f}K over 3 months | {obs_date} "
                f"(level {level:+.2f}, pace {pace:+.2f})"
            ),
            direction=_sign_label(normalised),
            optional=True,
            as_of=obs_date,
        )

    def _policy_signal(self) -> Signal:
        """Effective fed funds relative to a 4.0% neutral policy rate."""
        history = self.db.macro_history("FEDFUNDS")
        if not history:
            return Signal(
                key="policy_rate",
                label="Policy rate vs neutral",
                pillar="liquidity",
                weight=0.20,
                detail="no data",
                available=False,
            )
        latest = float(history[-1]["value"])
        gap = latest - 4.0
        normalised = _clip(gap / 1.0)
        return Signal(
            key="policy_rate",
            label="Policy rate vs neutral",
            pillar="liquidity",
            value=latest,
            normalised=normalised,
            weight=0.20,
            detail=f"{latest:.2f}% ({gap:+.2f}pp vs 4.00% neutral)",
            direction=_sign_label(normalised),
            as_of=str(history[-1].get("obs_date") or "") or None,
        )

    def _curve_signal(self) -> Signal:
        """2s10s curve - steepening is read as hawkish (higher term premium)."""
        two = self.db.macro_history("DGS2")
        ten = self.db.macro_history("DGS10")
        if not two or not ten:
            return Signal(
                key="curve_2s10s",
                label="2s10s curve",
                pillar="liquidity",
                weight=0.15,
                detail="no data",
                available=False,
            )
        latest_2y = float(two[-1]["value"])
        latest_10y = float(ten[-1]["value"])
        spread_bp = (latest_10y - latest_2y) * 100.0
        normalised = _clip(spread_bp / 50.0)
        return Signal(
            key="curve_2s10s",
            label="2s10s curve",
            pillar="liquidity",
            value=spread_bp,
            normalised=normalised,
            weight=0.15,
            detail=f"{spread_bp:+.0f}bp (10Y {latest_10y:.2f}% / 2Y {latest_2y:.2f}%)",
            direction=_sign_label(normalised),
            as_of=str(ten[-1].get("obs_date") or "") or None,
        )

    def _t10y2y_signal(self) -> Signal:
        """FRED's own 10Y-2Y spread (optional Phase-2 input)."""
        history = self.db.macro_history("T10Y2Y")
        if not history:
            return Signal(
                key="curve_t10y2y",
                label="10Y-2Y spread (FRED)",
                pillar="liquidity",
                weight=0.08,
                detail="no data",
                available=False,
                optional=True,
            )
        latest = float(history[-1]["value"])
        spread_bp = latest * 100.0
        normalised = _clip(spread_bp / 50.0)
        return Signal(
            key="curve_t10y2y",
            label="10Y-2Y spread (FRED)",
            pillar="liquidity",
            value=spread_bp,
            normalised=normalised,
            weight=0.08,
            detail=f"{spread_bp:+.0f}bp",
            direction=_sign_label(normalised),
            optional=True,
            as_of=str(history[-1].get("obs_date") or "") or None,
        )

    def _market_signal(self) -> Signal:
        """DXY momentum from the fast market proxy layer."""
        quotes = {q["proxy_for"]: q for q in self.db.market_quotes()}
        quote = quotes.get("DXY")
        if quote is None or quote.get("value") is None:
            return Signal(
                key="dxy",
                label="DXY momentum",
                pillar="liquidity",
                weight=0.15,
                detail="no DXY quote",
                available=False,
            )
        value = float(quote["value"])
        prev = quote.get("prev_close")
        change_pct = quote.get("change_pct")
        if change_pct is None and prev:
            change_pct = (value - float(prev)) / float(prev) * 100.0
        change_pct = float(change_pct or 0.0)
        normalised = _clip(change_pct / 0.5)
        return Signal(
            key="dxy",
            label="DXY momentum",
            pillar="liquidity",
            value=value,
            normalised=normalised,
            weight=0.15,
            detail=f"{value:.3f} ({change_pct:+.2f}% d/d)",
            direction=_sign_label(normalised),
            as_of=str(quote.get("as_of") or "") or None,
        )

    def _calendar_signal(
        self,
        *,
        key: str,
        label: str,
        keywords: Sequence[str],
        pillar: str,
        weight: float,
        invert: bool = False,
        days: int = 45,
    ) -> Signal:
        """Aggregate the surprise signal of recent released calendar events."""
        events = self.db.calendar_events(currency=self.settings.currency, status="released")
        if not events:
            return Signal(
                key=key,
                label=label,
                pillar=pillar,
                weight=weight,
                detail="no released events",
                available=False,
            )

        now = datetime.now(timezone.utc)
        wanted = tuple(k.lower() for k in keywords)
        matches: list[tuple[float, float, str, str]] = []  # normalised, weight, name, stamp

        for event in events:
            name = str(event.get("event_name") or "").lower()
            if not any(k in name for k in wanted):
                continue
            if event.get("surprise") is None:
                continue
            try:
                stamp = datetime.fromisoformat(
                    str(event.get("release_time_utc")).replace("Z", "+00:00")
                )
            except (TypeError, ValueError):
                continue
            age_days = (now - stamp).days
            if age_days < 0 or age_days > days:
                continue

            normalised = self._normalise_surprise(
                float(event["surprise"]),
                event.get("forecast"),
                event.get("unit"),
            )
            if invert:
                normalised = -normalised
            recency = math.exp(-age_days / 30.0)
            impact = float(event.get("impact_rank") or 1)
            matches.append(
                (
                    normalised,
                    recency * max(1.0, impact),
                    str(event["event_name"]),
                    str(event.get("release_time_utc") or ""),
                )
            )

        if not matches:
            return Signal(
                key=key,
                label=label,
                pillar=pillar,
                weight=weight,
                detail="no matching releases",
                available=False,
            )

        total_weight = sum(w for _, w, _, _ in matches)
        blended = sum(v * w for v, w, _, _ in matches) / total_weight if total_weight else 0.0
        latest = max(matches, key=lambda m: m[1])
        return Signal(
            key=key,
            label=label,
            pillar=pillar,
            value=blended,
            normalised=_clip(blended),
            weight=weight,
            detail=f"{len(matches)} release(s), latest: {latest[2]}",
            direction=_sign_label(blended),
            as_of=latest[3] or None,
        )

    @staticmethod
    def _normalise_surprise(
        surprise: float, forecast: float | None, unit: str | None
    ) -> float:
        """Scale a raw surprise so that 1.0 means 'a big miss or beat'."""
        if unit and unit.strip() == "%":
            scale = 0.15
        elif unit and unit.strip().upper() in {"K", "M", "B", "T"}:
            scale = max(abs(float(forecast or 0.0)) * 0.05, 1e-6)
        else:
            scale = max(abs(float(forecast or 0.0)) * 0.03, 1.0)
        return _clip(surprise / scale)

    # ------------------------------------------------------------------
    def _build_pillar(self, key: str, signals: Sequence[Signal]) -> Pillar:
        available = [s for s in signals if s.available]
        weight_total = sum(s.weight for s in available)
        if weight_total > 0:
            blended = sum(s.normalised * s.weight for s in available) / weight_total
        else:
            blended = 0.0
        core = [s for s in signals if not s.optional]
        core_available = [s for s in core if s.available]
        coverage = len(core_available) / len(core) if core else 0.0
        pillar = Pillar(
            key=key,
            label=PILLAR_LABELS.get(key, key.title()),
            score=50.0 + 50.0 * blended,
            signals=list(signals),
            coverage=coverage,
            regime_score=100.0 * blended,
        )
        # The pillar is judged against a framework from the reference library,
        # and the evidence that was observed is carried with it.
        try:
            grounding = ground_pillar(key, [s.to_dict() for s in signals])
        except Exception as exc:  # noqa: BLE001 - the catalogue must not break the regime
            LOGGER.warning("framework grounding failed for pillar %s: %s", key, exc)
            return pillar
        library = get_library()
        pillar.framework = {
            "id": grounding.framework.id,
            "name": grounding.framework.name,
            "question": grounding.framework.question,
            "citations": [
                citation.render()
                for citation in library.resolved_citations(grounding.framework)
            ],
        }
        pillar.evidence = grounding.to_dict()
        return pillar

    def _top_drivers(self, pillars: dict[str, Pillar]) -> list[dict[str, Any]]:
        drivers: list[dict[str, Any]] = []
        for pillar in pillars.values():
            for signal in pillar.signals:
                if not signal.available:
                    continue
                drivers.append(
                    {
                        "label": signal.label,
                        "pillar": pillar.label,
                        "normalised": signal.normalised,
                        "weight": signal.weight,
                        "detail": signal.detail,
                        "direction": signal.direction,
                    }
                )
        drivers.sort(key=lambda d: abs(d["normalised"]) * d["weight"], reverse=True)
        return drivers[:8]

    # ------------------------------------------------------------------
    # Coverage / confidence
    # ------------------------------------------------------------------
    def _report_coverage(self, pillars: dict[str, Pillar]) -> float:
        """Weight-weighted average of the pillar coverages (0-1)."""
        total_weight = 0.0
        weighted = 0.0
        for key, weight in PILLAR_WEIGHTS.items():
            pillar = pillars.get(key)
            if pillar is None:
                continue
            weighted += pillar.coverage * weight
            total_weight += weight
        if total_weight <= 0:
            return 0.0
        return max(0.0, min(1.0, weighted / total_weight))

    def _confidence(
        self, pillars: dict[str, Pillar], coverage: float
    ) -> tuple[float, bool]:
        """Confidence (0-1) and the ``insufficient_data`` flag."""
        signals = [s for pillar in pillars.values() for s in pillar.signals]
        total_signals = len(signals)
        available_signals = len([s for s in signals if s.available])
        breadth = available_signals / total_signals if total_signals else 0.0

        freshness = self._freshness()
        confidence = 0.45 * coverage + 0.30 * freshness + 0.25 * breadth

        insufficient = coverage < INSUFFICIENT_COVERAGE
        if insufficient:
            confidence = min(confidence, INSUFFICIENT_CONFIDENCE_CAP)
            self.notes.append(
                f"Coverage {coverage:.0%} is below the {INSUFFICIENT_COVERAGE:.0%} "
                "threshold - the regime score is provisional and should not be read "
                "as a confident call."
            )
        elif confidence < 0.4:
            self.notes.append(
                f"Low confidence ({confidence:.2f}) - the regime call rests on "
                "limited or stale observations."
            )
        return max(0.0, min(1.0, confidence)), insufficient

    def _freshness(self) -> float:
        """Freshness factor (0-1) derived from the age of the newest observation."""
        age = self._staleness_days()
        if age is None:
            return 0.5
        if age <= FRESHNESS_FULL_DAYS:
            return 1.0
        span = max(1.0, FRESHNESS_ZERO_DAYS - FRESHNESS_FULL_DAYS)
        return max(0.0, min(1.0, 1.0 - (age - FRESHNESS_FULL_DAYS) / span))

    # ------------------------------------------------------------------
    # Regime history / transitions
    # ------------------------------------------------------------------
    def _regime_transitions(
        self, regime_score: float, regime_label: str, generated_at: str
    ) -> tuple[str | None, list[dict[str, Any]]]:
        """Compare the current regime with the last stored one.

        The ``regime_history`` table is owned by another layer and may not
        exist yet - every access is therefore defensive and the engine simply
        reports "no prior regime recorded" when it cannot find one.
        """
        prior_label, prior_score, prior_stamp = self._read_prior_regime()
        if not prior_label:
            self.notes.append("No prior regime recorded - first observation of the USD regime.")
            return None, []

        transitions: list[dict[str, Any]] = []
        if prior_label != regime_label:
            prior_rank = REGIME_RANK.get(prior_label)
            current_rank = REGIME_RANK.get(regime_label)
            if prior_rank is not None and current_rank is not None:
                direction = (
                    "bullish" if current_rank > prior_rank
                    else "bearish" if current_rank < prior_rank
                    else "unchanged"
                )
            else:
                direction = "unknown"
            transitions.append(
                {
                    "from": prior_label,
                    "to": regime_label,
                    "direction": direction,
                    "previous_score": prior_score,
                    "current_score": round(regime_score, 1),
                    "score_change": (
                        round(regime_score - prior_score, 1) if prior_score is not None else None
                    ),
                    "previous_recorded_at": prior_stamp,
                    "detected_at": generated_at,
                }
            )
        return prior_label, transitions

    def _read_prior_regime(self) -> tuple[str | None, float | None, str | None]:
        """Read the last stored regime row - ``(label, score, recorded_at)``.

        Returns ``(None, None, None)`` when the table is missing, unreadable
        or does not carry a recognisable label column.
        """
        try:
            conn = self.db.conn
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'regime_history'"
            ).fetchone()
            if not exists:
                return None, None, None

            columns = {str(row[1]).lower() for row in conn.execute("PRAGMA table_info(regime_history)")}
            label_col = _first_column(
                columns, ("regime_label", "regime", "label", "regime_name", "state")
            )
            if not label_col:
                return None, None, None
            score_col = _first_column(
                columns, ("regime_score", "score", "composite", "bias_score")
            )
            date_col = _first_column(
                columns,
                (
                    "recorded_at",
                    "generated_at",
                    "created_at",
                    "evaluated_at",
                    "as_of",
                    "timestamp",
                    "ts",
                    "id",
                ),
            )

            select = f"SELECT {label_col}"
            if score_col:
                select += f", {score_col}"
            if date_col:
                select += f", {date_col}"
            sql = f"{select} FROM regime_history"
            if date_col:
                sql += f" ORDER BY {date_col} DESC"
            sql += " LIMIT 1"

            row = conn.execute(sql).fetchone()
            if row is None:
                return None, None, None
            values = list(row)
            label = str(values[0]).strip() if values and values[0] else None
            score: float | None = None
            if score_col and len(values) > 1 and values[1] is not None:
                try:
                    score = float(values[1])
                except (TypeError, ValueError):
                    score = None
                # A stored 0-100 composite has to be converted onto the
                # -100..+100 regime scale before it can be compared.
                if score is not None and score_col in {"composite", "bias_score"}:
                    score = (score - 50.0) * 2.0
            stamp = str(values[2]) if date_col and len(values) > 2 and values[2] else None
            return label, score, stamp
        except Exception as exc:  # pragma: no cover - defensive only
            LOGGER.debug("regime_history unavailable: %s", exc)
            return None, None, None

    # ------------------------------------------------------------------
    def _staleness_days(self) -> float | None:
        series_ids = set(self.settings.fred_series)
        try:
            series_ids.update(self.db.all_macro_series_ids())
        except Exception:  # pragma: no cover - defensive only
            pass
        latest_dates: list[str] = []
        for series_id in sorted(series_ids):
            try:
                row = self.db.latest_observation(series_id)
            except Exception:  # pragma: no cover - defensive only
                continue
            if row and row.get("obs_date"):
                latest_dates.append(str(row["obs_date"]))
        if not latest_dates:
            return None
        newest = max(latest_dates)
        try:
            stamp = datetime.fromisoformat(newest)
        except ValueError:
            return None
        return (datetime.now(timezone.utc) - stamp.replace(tzinfo=timezone.utc)).total_seconds() / 86400.0


def _first_column(columns: set[str], candidates: Sequence[str]) -> str | None:
    """Return the first candidate column that exists in ``columns``."""
    for candidate in candidates:
        if candidate in columns:
            return candidate
    return None


def compute_regime(
    db: Database, settings: Settings | None = None, *, lookback: int | None = None
) -> RegimeReport:
    """Convenience wrapper around :class:`UsdRegimeEngine`."""
    return UsdRegimeEngine(db, settings, lookback=lookback).build_report()
