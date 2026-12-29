"""USD Economic Condition Command Center.

Synthesises the stored evidence into one assessment of the United States
economy - the level of activity, the direction of travel and the position in
the cycle - and states what it means for the US dollar.

Design principles
-----------------
* **Level and direction are separate.**  A strong economy that is slowing is
  classified ``STRONG`` with the direction ``DETERIORATING``.  A weak economy
  that is recovering is ``WEAKENING``/``RECOVERY`` with the direction
  ``IMPROVING``.
* **Eight dimensions**, each scored 0-100 (50 = neutral) from indicators that
  are normalised against their own trailing history:

  ====================  =====  ==================================================
  Dimension             Weight  Primary evidence
  ====================  =====  ==================================================
  growth                  20 %  GDPC1, PCEC96, GCEC1, NETEXC, INDPRO, ISM/PMI
  labor                   20 %  UNRATE, PAYEMS, ICSA, payroll/wage surprises
  inflation               15 %  CPIAUCSL, PCEPILFE, CPILFESL, PCEPI, PPIACO
  consumer                15 %  PCEC96, RSXFS, PSAVERT, UMCSENT, DSPIC96
  business                10 %  INDPRO, TCU, AMTMNO, DGORDER, NEWORDER, MANEMP
  monetary                10 %  FEDFUNDS, DFF, DGS2, DGS10, M2SL, DFII10
  fiscal_trade            10 %  GCEC1, MTSDS133FMS, GFDEBTN, NETEXC, BOPGSTB
  stability               10 %  T10Y2Y, NFCI, STLFSI4, BAMLH0A0HYM2, ICSA, UNRATE
  ====================  =====  ==================================================

* **Frequency aware.**  A "year on year" change is twelve monthly observations
  or four quarterly ones; the engine reads the publication frequency off the
  observation dates instead of assuming one.
* **Anchored where an anchor exists.**  Inflation is measured against the 2%
  target and growth against a reference rate of expansion; everything else is
  measured against its own trailing history.

* **Nothing is invented.**  A missing series is reported as missing, the
  dimension's coverage drops and the confidence falls.  Every number quoted in
  the executive assessment comes from a signal computed here.
* **Analytical, not official.**  The condition labels, the health score bands,
  the cycle position and the recession risk are this platform's own
  analytical framework.  They are not government declarations and must not be
  read as such.
"""

from __future__ import annotations

import bisect
import json
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from typing import Any, Iterable, Sequence

from config import Settings, get_settings
from db.database import Database
from analytics.frameworks import FrameworkLibrary, get_library
from analytics.frameworks import ground as _ground_framework
from analytics.frameworks import library_summary as _library_summary
from analytics.frameworks import theory_basis as _theory_basis

LOGGER = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Framework constants
# ---------------------------------------------------------------------------
DIMENSION_KEYS = (
    "growth",
    "labor",
    "inflation",
    "consumer",
    "business",
    "monetary",
    "fiscal_trade",
    "stability",
)

DIMENSION_LABELS = {
    "growth": "Economic Growth",
    "labor": "Labor Market",
    "inflation": "Inflation",
    "consumer": "Consumer Conditions",
    "business": "Business Conditions",
    "monetary": "Monetary & Financial",
    "fiscal_trade": "Fiscal & External Trade",
    "stability": "Financial Stability",
}

#: The specified dimension weights (percent).  The specification's table sums
#: to 110%, so the weights are normalised to 100% while preserving the
#: relative importance of every dimension.
DIMENSION_WEIGHT_SPEC: dict[str, float] = {
    "growth": 20.0,
    "labor": 20.0,
    "inflation": 15.0,
    "consumer": 15.0,
    "business": 10.0,
    "monetary": 10.0,
    "fiscal_trade": 10.0,
    "stability": 10.0,
}

_WEIGHT_TOTAL = sum(DIMENSION_WEIGHT_SPEC.values())

DIMENSION_WEIGHTS: dict[str, float] = {
    key: value / _WEIGHT_TOTAL for key, value in DIMENSION_WEIGHT_SPEC.items()
}

#: Health score bands (analytical, not official economic thresholds).
#: ``(lower bound, label)`` - the first band whose lower bound is not
#: exceeded wins.
HEALTH_BANDS = (
    (90, "Excellent"),
    (75, "Very Healthy"),
    (60, "Healthy"),
    (45, "Stable / Mixed"),
    (30, "Weakening"),
    (15, "Severely Weak"),
    (0, "Critical"),
)

CONDITION_VERY_STRONG = "VERY STRONG"
CONDITION_STRONG = "STRONG"
CONDITION_STABLE = "STABLE"
CONDITION_MODERATELY_WEAK = "MODERATELY WEAK"
CONDITION_WEAKENING = "WEAKENING"
CONDITION_SEVERE_WEAKNESS = "SEVERE WEAKNESS"
CONDITION_RECESSIONARY = "RECESSIONARY CONDITIONS"
CONDITION_RECOVERY = "RECOVERY"

#: The eight economic condition classifications, strongest first.
CONDITION_KEYS = (
    CONDITION_VERY_STRONG,
    CONDITION_STRONG,
    CONDITION_STABLE,
    CONDITION_MODERATELY_WEAK,
    CONDITION_WEAKENING,
    CONDITION_SEVERE_WEAKNESS,
    CONDITION_RECESSIONARY,
    CONDITION_RECOVERY,
)

DIRECTION_IMPROVING = "IMPROVING"
DIRECTION_STABLE = "STABLE"
DIRECTION_DETERIORATING = "DETERIORATING"
DIRECTION_MIXED = "MIXED"

CYCLE_EARLY = "Early Expansion"
CYCLE_MID = "Mid-Cycle Expansion"
CYCLE_LATE = "Late-Cycle Expansion"
CYCLE_SLOWDOWN = "Economic Slowdown"
CYCLE_CONTRACTION = "Contraction"
CYCLE_TROUGH = "Economic Trough"
CYCLE_RECOVERY = "Recovery"

RISK_LOW = "LOW"
RISK_MODERATE = "MODERATE"
RISK_ELEVATED = "ELEVATED"
RISK_HIGH = "HIGH"

#: Per-dimension classification strings.
DIMENSION_CONDITIONS = {
    "growth": (
        "Strong Expansion",
        "Moderate Expansion",
        "Slowing Growth",
        "Stagnation",
        "Contraction",
        "Recovery",
    ),
    "labor": ("Very Strong", "Healthy", "Cooling", "Weakening", "Severely Weak", "Recovering"),
    "inflation": (
        "Inflation Accelerating",
        "Inflation Elevated",
        "Inflation Stabilizing",
        "Disinflation",
        "Price Stability",
        "Deflationary Pressure",
    ),
    "consumer": (
        "Strong Consumer Conditions",
        "Healthy Consumer Conditions",
        "Mixed Consumer Conditions",
        "Weakening Consumers",
        "Financially Stressed Consumers",
    ),
    "business": (
        "Business Expansion",
        "Healthy Business Environment",
        "Mixed Business Conditions",
        "Business Slowdown",
        "Business Contraction",
    ),
    "monetary": (
        "Highly Restrictive",
        "Restrictive",
        "Moderately Restrictive",
        "Neutral",
        "Accommodative",
    ),
    "fiscal_trade": (
        "Supportive Fiscal Stance",
        "Neutral Fiscal Environment",
        "Fiscal Stress",
        "External Stress",
    ),
    "stability": ("Low Risk", "Moderate Risk", "Elevated Risk", "High Risk", "Severe Stress"),
}

#: Calendar surprise groups used as soft evidence per dimension.
CALENDAR_GROUPS: dict[str, tuple[str, ...]] = {
    "growth": ("ism", "pmi", "gdp", "industrial production"),
    "labor": ("nonfarm", "payroll", "claims", "unemployment", "wages", "hourly earnings"),
    "inflation": ("cpi", "pce", "ppi", "producer price"),
    "consumer": ("retail sales", "consumer confidence", "consumer sentiment", "personal income"),
    "business": ("ism", "pmi", "durable goods", "industrial production", "capacity utilization"),
}


# ---------------------------------------------------------------------------
# The reference frameworks
# ---------------------------------------------------------------------------
#: The distilled framework catalogue.  It is read once and shared; if the
#: catalogue is unavailable the engine still scores, and simply reports that
#: it has no theoretical basis to cite.
_FRAMEWORK_LIBRARY: FrameworkLibrary | None = None


def _framework_library() -> FrameworkLibrary:
    global _FRAMEWORK_LIBRARY
    if _FRAMEWORK_LIBRARY is None:
        try:
            _FRAMEWORK_LIBRARY = get_library()
        except Exception as exc:  # noqa: BLE001 - the catalogue must not break scoring
            LOGGER.warning("framework catalogue unavailable: %s", exc)
            _FRAMEWORK_LIBRARY = FrameworkLibrary({"frameworks": []}, {})
    return _FRAMEWORK_LIBRARY


def _ground_dimension(
    key: str,
    signals: Sequence[dict[str, Any]],
    *,
    condition: str = "",
    direction: str = DIRECTION_STABLE,
) -> dict[str, Any]:
    """Ground a dimension in its frameworks: observe, compare, then conclude.

    The grounding carries the observations the score was built from, so a
    reader can check the assessment against the data that produced it.
    """
    library = _framework_library()
    try:
        grounding = _ground_framework(
            key,
            signals,
            condition=condition,
            direction=direction,
            library=library,
        )
    except KeyError:
        return {"framework": {}, "evidence": {}}
    return {
        "framework": {
            "id": grounding.framework.id,
            "name": grounding.framework.name,
            "question": grounding.framework.question,
            "mechanism": grounding.framework.mechanism,
            "rules": [rule.statement for rule in grounding.framework.rules],
            "horizons": dict(grounding.framework.horizons),
            "citations": [
                citation.render()
                for citation in library.resolved_citations(grounding.framework)
            ],
        },
        "evidence": grounding.to_dict(),
    }


# ---------------------------------------------------------------------------
# Indicator registry
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Indicator:
    """One economic indicator used by a dimension.

    ``kind`` selects how the raw series is turned into a rate
    (``yoy``/``qoq``/``mom``/``diff_yoy``/``avg_y``/``level``).  The year-on-year
    and quarter-on-quarter lags follow the series' own publication frequency.

    ``scale`` is the number of percentage points that counts as a "full"
    reading for a rate indicator.  ``target`` is the anchor the reading is
    compared against - the 2% inflation target, a reference rate of expansion
    for growth, zero for a change that should be improving.  When ``target`` is
    set the reading is blended 60/40 between its distance from that anchor and
    its momentum against its own trailing history; when it is not set the
    reading is measured against its own history alone.

    A level indicator has no scale and is scored with a z-score against its own
    history instead.
    """

    series_id: str
    label: str
    kind: str  # yoy | qoq | mom | level | policy | diff_yoy | avg_y
    polarity: int  # +1 higher is stronger, -1 higher is weaker
    weight: float
    unit: str = ""
    note: str = ""
    scale: float | None = None
    window: int | None = None
    target: float | None = None


#: Indicators that measure the same underlying aggregate share a single voice.
#: Real GDP and its published growth rate are the same number in two forms, so
#: they are averaged inside their group before the group is weighted - a
#: correlated set must not be able to dominate a dimension.
CORRELATION_GROUPS: dict[str, str] = {
    "GDPC1": "real_gdp",
    "A191RL1Q225SBEA": "real_gdp",
    "PCEC96": "real_consumption",
    "GCEC1": "government_spending",
    "NETEXC": "net_exports",
    "INDPRO": "industrial_output",
    "TCU": "industrial_output",
}


#: dimension -> indicators.  Correlation groups (documented in the README and
#: the methodology note) share a single voice so a highly correlated set does
#: not dominate the dimension.
DIMENSION_INDICATORS: dict[str, tuple[Indicator, ...]] = {
    "growth": (
        # Reference rate of expansion: 0.7% a quarter is roughly 2.8%
        # annualised, the conventional estimate of US potential growth.  The
        # scale is the tolerance around that reference.
        Indicator("GDPC1", "Real GDP", "qoq", +1, 0.40, "%", "real GDP, quarterly", 1.5, 20, 0.7),
        Indicator(
            "A191RL1Q225SBEA",
            "Real GDP growth rate",
            "level",
            +1,
            0.15,
            "%",
            "BEA annualised rate",
            5.0,
            20,
            2.0,
        ),
        Indicator("PCEC96", "Real consumption", "yoy", +1, 0.20, "%", "", 2.5, None, 2.0),
        Indicator("GCEC1", "Government consumption", "yoy", +1, 0.05, "%", "", 2.5, None, 1.5),
        Indicator("NETEXC", "Net exports", "diff_yoy", +1, 0.05, "bn", "", 400.0, None, 0.0),
        Indicator("INDPRO", "Industrial production", "yoy", +1, 0.15, "%", "", 3.0, None, 1.5),
    ),
    "labor": (
        # The window matters: what makes a labour market tight is where
        # unemployment sits against its own recent path, not against a
        # decade of history.
        #
        # Payroll employment sits beside unemployment because the two answer
        # different questions: unemployment says how much slack is in the
        # market, payrolls say whether anyone is being hired.  Job creation
        # is read as the three-month change against its own ten-year path -
        # the level of employment trends, so only the change has content,
        # and the absolute number of jobs added has no published benchmark.
        Indicator("UNRATE", "Unemployment rate", "level", -1, 0.35, "%", "vs its 12-month path", None, 12),
        Indicator("PAYEMS", "Non-farm payrolls", "diff3m", +1, 0.20, "K", "3-month job creation vs its own 10-year path", 500.0),
        Indicator("ICSA", "Initial jobless claims", "level", -1, 0.20, "", "vs its 52-week path", None, 52),
        Indicator("MANEMP", "Manufacturing employment", "yoy", +1, 0.05, "%", "", 6.0),
        Indicator("DRCCLACBS", "Credit card delinquency", "yoy", -1, 0.20, "%", "", 30.0),
    ),
    "inflation": (
        # Anchored to the Federal Reserve's 2% target with a 1.5 percentage
        # point tolerance.  Producer prices are volatile and sit structurally
        # above the target, so they are measured against their own history.
        Indicator("CPIAUCSL", "CPI", "yoy", +1, 0.35, "%", "", 1.5, None, 2.0),
        Indicator("PCEPILFE", "Core PCE", "yoy", +1, 0.30, "%", "", 1.5, None, 2.0),
        Indicator("CPILFESL", "Core CPI", "yoy", +1, 0.15, "%", "", 1.5, None, 2.0),
        Indicator("PCEPI", "Headline PCE", "yoy", +1, 0.10, "%", "", 1.5, None, 2.0),
        Indicator("PPIACO", "Producer prices", "yoy", +1, 0.10, "%", "", 15.0),
    ),
    "consumer": (
        # Real series are compared with a 2% reference rate of expansion.
        # Nominal series are volatile and have no stable anchor, so they are
        # measured against their own history instead.
        Indicator("PCEC96", "Real consumption", "yoy", +1, 0.30, "%", "", 2.5, None, 2.0),
        Indicator("RSXFS", "Retail sales", "yoy", +1, 0.25, "%", "nominal, volatile", 10.0),
        Indicator("DSPIC96", "Real disposable income", "yoy", +1, 0.20, "%", "", 3.0, None, 2.0),
        Indicator("PSAVERT", "Saving rate", "level", +1, 0.10, "%", "higher = more buffer", None, 12),
        Indicator("UMCSENT", "Consumer sentiment", "level", +1, 0.15, "", "vs its 12-month path", None, 12),
    ),
    "business": (
        Indicator("INDPRO", "Industrial production", "yoy", +1, 0.30, "%", "", 3.0, None, 1.5),
        Indicator("TCU", "Capacity utilisation", "level", +1, 0.25, "%", "vs its 12-month path", None, 12),
        Indicator("AMTMNO", "Manufacturing new orders", "yoy", +1, 0.20, "%", "nominal, volatile", 20.0),
        Indicator("DGORDER", "Durable goods orders", "yoy", +1, 0.10, "%", "nominal, volatile", 24.0),
        Indicator("NEWORDER", "Core capital goods orders", "yoy", +1, 0.10, "%", "nominal, volatile", 18.0),
        Indicator("MANEMP", "Manufacturing employment", "yoy", +1, 0.05, "%", "", 6.0),
    ),
    "monetary": (
        Indicator("FEDFUNDS", "Effective fed funds", "policy", -1, 0.30, "%", "real rate vs neutral"),
        Indicator("DGS2", "2Y Treasury", "level", -1, 0.20, "%"),
        Indicator("DGS10", "10Y Treasury", "level", -1, 0.15, "%"),
        Indicator("M2SL", "M2 money supply", "yoy", +1, 0.25, "%", "", 8.0),
        Indicator("DFII10", "10Y real yield", "level", -1, 0.10, "%"),
    ),
    "fiscal_trade": (
        # The monthly Treasury print is dominated by the tax-filing calendar,
        # so the twelve-month average (the annual balance) is used and the
        # reading is the change in that annual balance; a larger balance and a
        # smaller deficit are both better fiscal news.
        Indicator("MTSDS133FMS", "Federal balance", "avg_y_diff", +1, 0.30, "mn", "", 100000.0),
        Indicator("GFDEBTN", "Federal debt", "yoy", -1, 0.25, "%", "", 8.0),
        Indicator("GCEC1", "Government consumption", "yoy", +1, 0.20, "%", "", 2.5, None, 1.5),
        Indicator("BOPGSTB", "Trade balance", "diff_yoy", +1, 0.15, "mn", "", 60000.0, None, 0.0),
        Indicator("NETEXC", "Net exports", "diff_yoy", +1, 0.10, "bn", "", 400.0, None, 0.0),
    ),
    "stability": (
        # Each of these has a published reference point, so the reading is
        # taken against it rather than against its own history:
        # the curve is a warning when it is inverted, the financial
        # conditions index is zero when conditions are normal, the stress
        # index is zero when stress is absent, and a high-yield spread above
        # 4% is where credit starts to bite.
        Indicator("T10Y2Y", "2s10s curve", "level", +1, 0.25, "%", "inverted = warning", 1.0, None, 0.0),
        Indicator("NFCI", "Financial conditions", "level", -1, 0.20, "", "zero = normal", 0.75, None, 0.0),
        Indicator("STLFSI4", "Financial stress index", "level", -1, 0.20, "", "zero = no stress", 1.0, None, 0.0),
        Indicator("BAMLH0A0HYM2", "High yield spread", "level", -1, 0.15, "%", "", 1.5, None, 4.0),
        Indicator("UNRATE", "Unemployment rate", "level", -1, 0.10, "%", "", None, 12),
        Indicator("ICSA", "Initial jobless claims", "level", -1, 0.10, "", "", None, 52),
    ),
}

#: Neutral *real* policy rate used for the monetary stance gap (percentage
#: points).  The stance is measured in real terms: a nominal policy rate can
#: only be called restrictive relative to inflation and to an estimate of the
#: natural rate, which is why the inflation reading is folded into the gap.
NEUTRAL_REAL_RATE = 1.0

#: Fallback neutral *nominal* policy rate, used only when no inflation
#: reading is stored.
NEUTRAL_POLICY_RATE = 4.0

#: Reference level of the 2s10s spread below which the curve is inverted.
INVERTED_SPREAD = 0.0


# ---------------------------------------------------------------------------
# Result objects
# ---------------------------------------------------------------------------
#: The precision a score is reported at.  One rounding, applied once, so the
#: banner, the cards, the risks and the narrative can never quote the same
#: score two ways on the same screen.
REPORTED_PRECISION = 3


def report_score(value: float | None) -> float:
    """A score as the terminal reports it, before it is shown as a whole number."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(number, REPORTED_PRECISION)


def report_confidence(value: float | None) -> float:
    """A coverage ratio as the terminal reports it."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return round(number, REPORTED_PRECISION)


@dataclass
class DimensionScore:
    """The score of one economic dimension."""

    key: str
    label: str
    score: float = 50.0
    condition: str = ""
    direction: str = DIRECTION_STABLE
    change: float | None = None
    confidence: float = 0.0
    detail: str = ""
    signals: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    available: bool = True
    updated: str | None = None
    #: The framework this dimension was judged against.
    framework: dict[str, Any] = field(default_factory=dict)
    #: The evidence that was observed before the judgement was made.
    evidence: dict[str, Any] = field(default_factory=dict)

    @property
    def reported_score(self) -> float:
        """The score as the interface shows it."""
        return report_score(self.score)

    @property
    def reported_confidence(self) -> float:
        """The coverage ratio as the interface shows it."""
        return report_confidence(self.confidence)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "score": self.reported_score,
            "condition": self.condition,
            "direction": self.direction,
            "change": None if self.change is None else round(self.change, 1),
            "confidence": self.reported_confidence,
            "detail": self.detail,
            "signals": self.signals,
            "missing": self.missing,
            "available": self.available,
            "updated": self.updated,
            "framework": self.framework,
            "evidence": self.evidence,
        }


@dataclass
class EconomyAssessment:
    """A complete assessment of the US economy."""

    generated_at: str = ""
    health_score: float = 50.0
    health_band: str = "Stable / Mixed"
    condition: str = CONDITION_STABLE
    direction: str = DIRECTION_STABLE
    momentum: float = 0.0
    cycle: str = CYCLE_MID
    recession_risk: str = RISK_MODERATE
    dimensions: dict[str, DimensionScore] = field(default_factory=dict)
    risks: list[dict[str, Any]] = field(default_factory=list)
    improving: list[dict[str, Any]] = field(default_factory=list)
    deteriorating: list[dict[str, Any]] = field(default_factory=list)
    usd_bias: str = "NEUTRAL"
    usd_contributions: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0
    executive_summary: str = ""
    executive_sections: list[dict[str, Any]] = field(default_factory=list)
    data_notes: list[str] = field(default_factory=list)
    previous_health_score: float | None = None
    #: The framework each dimension was judged against, with its citations.
    theoretical_basis: list[dict[str, Any]] = field(default_factory=list)

    @property
    def reported_score(self) -> float:
        """The health score as the interface shows it."""
        return report_score(self.health_score)

    @property
    def reported_confidence(self) -> float:
        """The coverage ratio as the interface shows it."""
        return report_confidence(self.confidence)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "health_score": self.reported_score,
            "health_band": self.health_band,
            "condition": self.condition,
            "direction": self.direction,
            "momentum": round(self.momentum, 1),
            "cycle": self.cycle,
            "recession_risk": self.recession_risk,
            "dimensions": {key: value.to_dict() for key, value in self.dimensions.items()},
            "risks": self.risks,
            "improving": self.improving,
            "deteriorating": self.deteriorating,
            "usd_bias": self.usd_bias,
            "usd_contributions": self.usd_contributions,
            "confidence": self.reported_confidence,
            "executive_summary": self.executive_summary,
            "executive_sections": self.executive_sections,
            "data_notes": self.data_notes,
            "previous_health_score": self.previous_health_score,
            "theoretical_basis": self.theoretical_basis,
        }


# ---------------------------------------------------------------------------
# Numeric helpers
# ---------------------------------------------------------------------------
def _values(history: Sequence[dict[str, Any]]) -> list[float]:
    return [float(row["value"]) for row in history if row.get("value") is not None]


def _periods_per_year(history: Sequence[dict[str, Any]]) -> int:
    """Estimate the number of observations per year from the observation dates.

    A "year on year" change is twelve observations for a monthly series but four
    for a quarterly one.  The publication frequency is read off the data rather
    than assumed, because guessing it silently turns a one-year change into a
    three-year one.
    """
    dates: list[str] = []
    for row in history:
        raw = str(row.get("obs_date") or "")[:10]
        if raw:
            dates.append(raw)
    if len(dates) < 3:
        return 12

    gaps: list[int] = []
    for previous, current in zip(dates, dates[1:]):
        try:
            gap = (date.fromisoformat(current) - date.fromisoformat(previous)).days
        except ValueError:
            continue
        if gap > 0:
            gaps.append(gap)
    if not gaps:
        return 12

    gaps.sort()
    median = gaps[len(gaps) // 2]
    if median <= 3:
        return 252  # daily
    if median <= 10:
        return 52  # weekly
    if median <= 45:
        return 12  # monthly
    if median <= 120:
        return 4  # quarterly
    return 1  # annual or irregular


def _derive(values: Sequence[float], kind: str, periods_per_year: int = 12) -> list[float]:
    """Build the indicator series used for normalisation."""
    series: list[float] = []
    if kind == "yoy":
        lag = max(1, periods_per_year)
        for index in range(lag, len(values)):
            base = values[index - lag]
            if base:
                series.append((values[index] - base) / abs(base) * 100.0)
    elif kind == "qoq":
        lag = max(1, periods_per_year // 4)
        for index in range(lag, len(values)):
            base = values[index - lag]
            if base:
                series.append((values[index] - base) / abs(base) * 100.0)
    elif kind == "mom":
        for index in range(1, len(values)):
            base = values[index - 1]
            if base:
                series.append((values[index] - base) / abs(base) * 100.0)
    elif kind == "diff3m":
        lag = max(1, periods_per_year // 4)
        for index in range(lag, len(values)):
            series.append(values[index] - values[index - lag])
    elif kind == "diff_yoy":
        # Absolute change over one year - the right construction for series
        # whose level can be negative (net exports), where a percentage
        # change is meaningless.
        lag = max(1, periods_per_year)
        for index in range(lag, len(values)):
            series.append(values[index] - values[index - lag])
    elif kind == "avg_y":
        # Trailing one-year average of the level.  Used for the federal
        # balance, whose monthly print is dominated by the tax-filing
        # calendar: the twelve-month average is the deficit, and it is the
        # deficit that has an economic meaning.
        window = max(1, periods_per_year)
        for index in range(window - 1, len(values)):
            series.append(sum(values[index - window + 1 : index + 1]) / window)
    elif kind == "avg_y_diff":
        # Year-on-year change of that trailing annual average: how much the
        # annual deficit has widened or narrowed over the past year.
        window = max(1, periods_per_year)
        averages: list[float] = []
        for index in range(window - 1, len(values)):
            averages.append(sum(values[index - window + 1 : index + 1]) / window)
        for index in range(window, len(averages)):
            series.append(averages[index] - averages[index - window])
    elif kind == "level":
        series = list(values)
    else:
        series = list(values)
    return series


def _zscore(series: Sequence[float], window: int = 60) -> float | None:
    """Z-score of the latest observation against its own trailing history."""
    sample = [float(v) for v in series][-max(4, window):]
    if len(sample) < 5:
        return None
    latest = sample[-1]
    history = sample[:-1]
    mean = sum(history) / len(history)
    variance = sum((v - mean) ** 2 for v in history) / len(history)
    std = math.sqrt(variance)
    if std < 1e-9:
        return None
    return (latest - mean) / std


def _clip(value: float, limit: float = 1.0) -> float:
    return max(-limit, min(limit, value))


def _band(score: float) -> str:
    for lower, label in HEALTH_BANDS:
        if score >= lower:
            return label
    return HEALTH_BANDS[-1][1]


def compute_score_bands(score: float) -> str:
    """Public helper: the health band a score falls into.

    The bands are this platform's own analytical framework, not official
    economic thresholds.
    """
    return _band(score)


def _condition_from_score(score: float, direction: str) -> str:
    """Map the health score and the direction onto the condition labels.

    The thresholds are the health-band boundaries, so the condition label can
    never contradict the health band printed beside it: the "Healthy" band
    (60-74) reads ``STRONG`` because a healthy economy with sound
    fundamentals is expanding; the "Stable / Mixed" band splits between
    ``STABLE`` above 55 and ``MODERATELY WEAK`` below it.
    """
    if score >= 90:
        return CONDITION_VERY_STRONG
    if score >= 60:
        return CONDITION_STRONG
    if score >= 55:
        return CONDITION_STABLE
    if score >= 45:
        return CONDITION_MODERATELY_WEAK
    if score >= 30:
        return CONDITION_WEAKENING
    if score >= 15:
        return CONDITION_SEVERE_WEAKNESS
    if direction == DIRECTION_IMPROVING:
        return CONDITION_RECOVERY
    return CONDITION_RECESSIONARY


def _growth_condition(score: float, momentum: float) -> str:
    if score >= 65 and momentum > 1:
        return "Strong Expansion"
    if score >= 55:
        return "Moderate Expansion"
    if score >= 45 and momentum < -1:
        return "Slowing Growth"
    if score >= 42:
        return "Stagnation"
    if score < 38 and momentum > 1:
        return "Recovery"
    if score < 42:
        return "Contraction"
    return "Slowing Growth"


def _inflation_condition(score: float, momentum: float) -> str:
    if score >= 70 and momentum > 1:
        return "Inflation Accelerating"
    if score >= 65:
        return "Inflation Elevated"
    if score >= 55:
        return "Inflation Stabilizing"
    if score >= 45:
        return "Disinflation"
    if score >= 35:
        return "Price Stability"
    return "Deflationary Pressure"


def _labor_condition(score: float, momentum: float) -> str:
    if score >= 68:
        return "Very Strong"
    if score >= 58:
        return "Healthy"
    if score >= 48 and momentum < -1:
        return "Cooling"
    if score >= 40 and momentum > 1:
        return "Recovering"
    if score >= 40:
        return "Weakening"
    return "Severely Weak"


def _consumer_condition(score: float) -> str:
    if score >= 65:
        return "Strong Consumer Conditions"
    if score >= 55:
        return "Healthy Consumer Conditions"
    if score >= 45:
        return "Mixed Consumer Conditions"
    if score >= 33:
        return "Weakening Consumers"
    return "Financially Stressed Consumers"


def _business_condition(score: float, momentum: float) -> str:
    if score >= 65 and momentum > 0:
        return "Business Expansion"
    if score >= 55:
        return "Healthy Business Environment"
    if score >= 45:
        return "Mixed Business Conditions"
    if score >= 38:
        return "Business Slowdown"
    return "Business Contraction"


def _monetary_condition(score: float) -> str:
    if score >= 68:
        return "Highly Restrictive"
    if score >= 57:
        return "Restrictive"
    if score >= 47:
        return "Moderately Restrictive"
    if score >= 38:
        return "Neutral"
    return "Accommodative"


def _fiscal_condition(score: float) -> str:
    if score >= 58:
        return "Supportive Fiscal Stance"
    if score >= 45:
        return "Neutral Fiscal Environment"
    if score >= 33:
        return "External Stress"
    return "Fiscal Stress"


def _stability_condition(score: float) -> str:
    if score >= 62:
        return "Low Risk"
    if score >= 52:
        return "Moderate Risk"
    if score >= 42:
        return "Elevated Risk"
    if score >= 32:
        return "High Risk"
    return "Severe Stress"


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
class EconomyConditionEngine:
    """Builds the economic condition assessment from the stored database."""

    def __init__(
        self,
        db: Database,
        settings: Settings | None = None,
        *,
        lookback: int | None = None,
        as_of: date | None = None,
        history_cache: dict[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.lookback = lookback or self.settings.regime_lookback
        self.notes: list[str] = []
        self._collect_notes = True
        self._histories: dict[str, list[dict[str, Any]]] = {}
        self._inflation_cache: float | None = None
        self._inflation_probed = False
        # An as-of date turns the engine into a *historical* evaluator: it sees
        # only the observations that existed on that day, and its "now" is that
        # day, so the calendar evidence is filtered the same way.  It is what
        # lets the terminal show a real history line instead of the single
        # assessment the stored log holds.
        self.as_of = as_of
        self._now = (
            datetime.combine(as_of, time(23, 59, 59), tzinfo=timezone.utc)
            if as_of is not None
            else datetime.now(timezone.utc)
        )
        # A preloaded history avoids re-reading the database for every date of
        # a recomputed series.
        self._history_cache = history_cache

    # ------------------------------------------------------------------
    def _note(self, message: str) -> None:
        """Record a data note unless notes are suppressed (momentum runs)."""
        if self._collect_notes:
            self.notes.append(message)

    def history(self, series_id: str) -> list[dict[str, Any]]:
        if series_id not in self._histories:
            if self._history_cache is not None and series_id in self._history_cache:
                rows = list(self._history_cache[series_id])
            else:
                rows = self.db.macro_history(series_id)
            if self.as_of is not None:
                # Only the evidence that existed on the as-of day.  The rows are
                # ordered by observation date, so the cut is a binary search.
                limit = self.as_of.isoformat()
                dates = [str(row.get("obs_date") or "") for row in rows]
                cut = bisect.bisect_right(dates, limit)
                rows = rows[:cut]
            self._histories[series_id] = rows
        return self._histories[series_id]

    # ------------------------------------------------------------------
    def _latest_inflation(self) -> float | None:
        """Latest year-on-year inflation, used to turn the policy rate real.

        Core PCE is preferred because the Fed targets it; headline CPI is the
        fallback.  ``None`` means no inflation reading is stored, in which case
        the policy gap is computed on nominal terms and labelled as such.
        """
        if self._inflation_probed:
            return self._inflation_cache
        self._inflation_probed = True
        for series_id in ("PCEPILFE", "CPIAUCSL"):
            history = self.history(series_id)
            if not history:
                continue
            values = _values(history)
            derived = _derive(values, "yoy", _periods_per_year(history))
            if derived:
                self._inflation_cache = derived[-1]
                return self._inflation_cache
        return None

    # ------------------------------------------------------------------
    def _indicator_signal(self, indicator: Indicator) -> dict[str, Any] | None:
        """Compute one normalised signal, or ``None`` when unavailable."""
        if indicator.kind == "calendar":
            return None

        history = self.history(indicator.series_id)
        if not history:
            self._note(f"{indicator.label}: no {indicator.series_id} observations stored.")
            return None

        values = _values(history)
        if len(values) < 5:
            self._note(
                f"{indicator.label}: only {len(values)} observations - not enough history."
            )
            return None

        if indicator.kind == "policy":
            latest = values[-1]
            inflation = self._latest_inflation()
            if inflation is None:
                # Without an inflation reading the real policy rate cannot be
                # formed; fall back to the nominal rate and say so.
                gap = latest - NEUTRAL_POLICY_RATE
                basis = (
                    f"{latest:.2f}% ({gap:+.2f}pp vs {NEUTRAL_POLICY_RATE:.2f}% nominal neutral; "
                    "no inflation reading stored)"
                )
            else:
                real_rate = latest - inflation
                gap = real_rate - NEUTRAL_REAL_RATE
                basis = (
                    f"{latest:.2f}% nominal less {inflation:.2f}% inflation = {real_rate:.2f}% real "
                    f"({gap:+.2f}pp vs {NEUTRAL_REAL_RATE:.2f}% real neutral)"
                )
            normalised = _clip(gap / 1.0) * indicator.polarity
            return {
                "label": indicator.label,
                "series_id": indicator.series_id,
                "value": latest,
                "unit": "%",
                "normalised": normalised,
                "detail": basis,
                "source": "FRED",
                "obs_date": history[-1]["obs_date"],
                "weight": indicator.weight,
            }

        derived = _derive(values, indicator.kind, _periods_per_year(history))
        if not derived:
            return None

        if indicator.scale:
            # Rate indicator: the level of the rate is compared with an anchor
            # and the momentum against the indicator's own trailing average.
            #
            # The anchor matters.  A steadily expanding economy has a trailing
            # average equal to its own trend, so measuring growth against that
            # average alone would score every expanding economy as neutral.
            # Growth is therefore measured against a reference rate of
            # expansion, inflation against the policy target, and everything
            # else against its own history.
            window_size = indicator.window or (20 if indicator.kind == "qoq" else 120)
            window = derived[-window_size:]
            baseline_series = window[:-1] if len(window) > 4 else window
            if len(baseline_series) < 3:
                return None
            own_average = sum(baseline_series) / len(baseline_series)
            latest = derived[-1]
            unit = indicator.unit or "%"

            if indicator.target is not None:
                # The reading is a level: how far the latest observation sits
                # from the anchor.  The trajectory is carried by the
                # dimension's change column, not by a second term here,
                # because for a trending level the "versus its own average"
                # term mostly measures the trend itself.
                deviation = latest - indicator.target
                normalised = _clip(deviation / indicator.scale) * indicator.polarity
                detail = (
                    f"{latest:+.2f}{unit} ({deviation:+.2f}{unit} vs "
                    f"{indicator.target:.2f}{unit} reference)"
                )
            else:
                deviation = latest - own_average
                normalised = _clip(deviation / indicator.scale) * indicator.polarity
                # A deviation measured in a percentage rate is in percentage
                # points; a deviation measured in thousands of jobs is in
                # thousands of jobs.
                deviation_unit = "pp" if unit == "%" else unit
                detail = (
                    f"{latest:+.2f}{unit} "
                    f"({deviation:+.2f}{deviation_unit} vs its own "
                    f"{len(baseline_series)}-period average)"
                )
            return {
                "label": indicator.label,
                "series_id": indicator.series_id,
                "value": latest,
                "unit": unit,
                "normalised": normalised,
                "detail": detail,
                "source": "FRED",
                "obs_date": history[-1]["obs_date"],
                "weight": indicator.weight,
            }

        z = _zscore(derived, indicator.window or self.lookback)
        z_level = _zscore(values, indicator.window or self.lookback)
        if z is not None and z_level is not None:
            # Momentum (deviation of the derived rate) blended with level
            # pressure (position against the series' own trend).
            z = 0.5 * z + 0.5 * z_level
        elif z is None:
            z = z_level
        if z is None:
            self._note(f"{indicator.label}: history too flat to normalise.")
            return None

        normalised = _clip(z / 2.5) * indicator.polarity
        latest = derived[-1]
        unit = indicator.unit
        window = indicator.window or self.lookback
        detail = (
            f"{latest:,.2f}{unit} "
            f"({z:+.2f} std dev vs its own {window}-observation history)"
        )
        return {
            "label": indicator.label,
            "series_id": indicator.series_id,
            "value": latest,
            "unit": unit,
            "normalised": normalised,
            "detail": detail,
            "source": "FRED",
            "obs_date": history[-1]["obs_date"],
            "weight": indicator.weight,
        }

    # ------------------------------------------------------------------
    def _calendar_signal(self, dimension: str) -> dict[str, Any] | None:
        """Recency and impact weighted surprise evidence for a dimension."""
        keywords = CALENDAR_GROUPS.get(dimension)
        if not keywords:
            return None
        events = self.db.calendar_events(currency=self.settings.currency, status="released")
        if not events:
            return None

        now = self._now
        matches: list[tuple[float, float, str]] = []
        for event in events:
            name = str(event.get("event_name") or "").lower()
            if not any(keyword in name for keyword in keywords):
                continue
            if event.get("surprise") is None:
                continue
            try:
                stamp = datetime.fromisoformat(str(event.get("release_time_utc")).replace("Z", "+00:00"))
            except (TypeError, ValueError):
                continue
            age_days = (now - stamp).days
            if age_days < 0 or age_days > 60:
                continue
            normalised = self._normalise_surprise(event)
            if normalised is None:
                continue
            recency = math.exp(-age_days / 30.0)
            impact = float(event.get("impact_rank") or 1)
            matches.append((normalised, recency * max(1.0, impact), str(event.get("event_name"))))

        if not matches:
            return None

        total_weight = sum(weight for _, weight, _ in matches)
        blended = sum(value * weight for value, weight, _ in matches) / total_weight
        latest = max(matches, key=lambda item: item[1])[2]
        return {
            "label": "Release surprises",
            "series_id": "calendar",
            "value": blended,
            "unit": "",
            "normalised": _clip(blended),
            "detail": f"{len(matches)} release(s), latest: {latest}",
            "source": "calendar",
            "obs_date": None,
            "weight": 0.20,
        }

    def _normalise_surprise(self, event: dict[str, Any]) -> float | None:
        """Scale a stored surprise so 1.0 means a large miss or beat."""
        surprise = event.get("surprise")
        if surprise is None:
            return None
        forecast = event.get("forecast")
        unit = (event.get("unit") or "").strip()
        try:
            value = float(surprise)
        except (TypeError, ValueError):
            return None
        if unit == "%":
            scale = 0.15
        elif unit.upper() in {"K", "M", "B", "T"}:
            scale = max(abs(float(forecast or 0.0)) * 0.05, 1e-6)
        else:
            scale = max(abs(float(forecast or 0.0)) * 0.03, 1.0)
        normalised = _clip(value / scale)
        polarity = event.get("polarity_signal")
        if polarity == "bearish_usd":
            normalised = -normalised
        return normalised

    # ------------------------------------------------------------------
    def _dimension(self, key: str, previous: dict[str, DimensionScore] | None) -> DimensionScore:
        signals: list[dict[str, Any]] = []
        missing: list[str] = []
        updated: str | None = None

        for indicator in DIMENSION_INDICATORS.get(key, ()):
            signal = self._indicator_signal(indicator)
            if signal is None:
                missing.append(f"{indicator.label} ({indicator.series_id})")
                continue
            signals.append(signal)
            obs_date = signal.get("obs_date")
            if obs_date and (updated is None or str(obs_date) > updated):
                updated = str(obs_date)

        calendar_signal = self._calendar_signal(key)
        if calendar_signal is not None:
            signals.append(calendar_signal)

        if not signals:
            self._note(f"{DIMENSION_LABELS.get(key, key)}: no usable evidence.")
            grounding = _ground_dimension(key, [], condition="n/a", direction=DIRECTION_STABLE)
            return DimensionScore(
                key=key,
                label=DIMENSION_LABELS.get(key, key.title()),
                score=50.0,
                condition="n/a",
                direction=DIRECTION_STABLE,
                confidence=0.0,
                detail="No indicator data available.",
                signals=[],
                missing=missing,
                available=False,
                framework=grounding["framework"],
                evidence=grounding["evidence"],
            )

        weight_total = sum(float(signal.get("weight", 1.0)) for signal in signals)
        # Correlated indicators share a single voice: real GDP and its
        # published growth rate are the same aggregate, so they are averaged
        # inside a group before the group is weighted.
        groups: dict[str, list[dict[str, Any]]] = {}
        for signal in signals:
            series_id = str(signal.get("series_id"))
            groups.setdefault(CORRELATION_GROUPS.get(series_id, series_id), []).append(signal)
        blended = 0.0
        for members in groups.values():
            member_weight = sum(float(member.get("weight", 1.0)) for member in members)
            if member_weight <= 0:
                continue
            group_value = (
                sum(float(member["normalised"]) * float(member.get("weight", 1.0)) for member in members)
                / member_weight
            )
            blended += group_value * member_weight
        blended = blended / weight_total if weight_total else 0.0
        coverage = len(signals) / max(1, len(DIMENSION_INDICATORS.get(key, ())) + 1)
        # A dimension built on thin evidence is shrunk towards neutral: one
        # strong indicator must never produce an extreme 0 or 100 score.
        shrink = 0.5 + 0.5 * _clip(coverage)
        score = 50.0 + 50.0 * _clip(blended) * shrink
        confidence = _clip(coverage) * (0.6 + 0.4 * _clip(abs(blended) + 0.5))
        condition = self._dimension_condition(key, score, blended)
        grounding = _ground_dimension(key, signals, condition=condition)

        return DimensionScore(
            key=key,
            label=DIMENSION_LABELS.get(key, key.title()),
            score=score,
            condition=condition,
            direction=DIRECTION_STABLE,
            confidence=confidence,
            detail=self._dimension_detail(key, score, signals),
            signals=signals,
            missing=missing,
            available=True,
            updated=updated,
            framework=grounding["framework"],
            evidence=grounding["evidence"],
        )

    def _dimension_condition(self, key: str, score: float, blended: float) -> str:
        if key == "growth":
            return _growth_condition(score, blended * 50)
        if key == "inflation":
            return _inflation_condition(score, blended * 50)
        if key == "labor":
            return _labor_condition(score, blended * 50)
        if key == "consumer":
            return _consumer_condition(score)
        if key == "business":
            return _business_condition(score, blended * 50)
        if key == "monetary":
            return _monetary_condition(score)
        if key == "fiscal_trade":
            return _fiscal_condition(score)
        if key == "stability":
            return _stability_condition(score)
        return f"{report_score(score):.0f}/100"

    def _dimension_detail(self, key: str, score: float, signals: Sequence[dict[str, Any]]) -> str:
        strongest = sorted(signals, key=lambda s: abs(float(s.get("normalised", 0.0))), reverse=True)
        if not strongest:
            return "No evidence."
        lead = strongest[0]
        trail = strongest[-1]
        return (
            f"{lead['label']} {lead['detail']} dominates; "
            f"{trail['label']} {trail['detail']} is the mildest reading."
        )

    # ------------------------------------------------------------------
    def _previous_dimension_scores(self, trim: int = 1) -> dict[str, DimensionScore]:
        """Recompute the dimension scores without the newest observations.

        This is the momentum reference used when no stored assessment exists
        yet: the same evidence, ``trim`` observation periods older.
        """
        # Make sure the history cache is populated before it is trimmed.
        for key in DIMENSION_KEYS:
            for indicator in DIMENSION_INDICATORS.get(key, ()):
                self.history(indicator.series_id)

        loaded = dict(self._histories)
        trimmed = {
            series_id: (rows[:-trim] if len(rows) > trim else rows)
            for series_id, rows in loaded.items()
        }
        self._histories = trimmed
        collect = self._collect_notes
        self._collect_notes = False
        try:
            return {key: self._dimension(key, None) for key in DIMENSION_KEYS}
        finally:
            self._histories = loaded
            self._collect_notes = collect

    # ------------------------------------------------------------------
    def build(self) -> EconomyAssessment:
        # Two momentum horizons: one observation period (for the "change"
        # column) and three periods (for the direction of travel, which is
        # less noisy on monthly and quarterly data).
        previous = self._previous_dimension_scores(trim=1)
        previous_3 = self._previous_dimension_scores(trim=3)
        dimensions = {key: self._dimension(key, previous) for key in DIMENSION_KEYS}

        health_score = sum(
            DIMENSION_WEIGHTS[key] * dimension.score for key, dimension in dimensions.items()
        )
        changes = {
            key: dimension.score - previous[key].score for key, dimension in dimensions.items()
        }
        changes_3 = {
            key: dimensions[key].score - previous_3[key].score for key in dimensions
        }
        momentum = sum(DIMENSION_WEIGHTS[key] * changes_3[key] for key in dimensions)

        direction = self._direction(changes_3)
        for key, dimension in dimensions.items():
            change = changes[key]
            if change > 1.5:
                dimension.direction = DIRECTION_IMPROVING
            elif change < -1.5:
                dimension.direction = DIRECTION_DETERIORATING
            elif abs(change) > 0.5:
                dimension.direction = DIRECTION_MIXED
            else:
                dimension.direction = DIRECTION_STABLE
            dimension.change = change

        self._refine_conditions(dimensions, changes)

        condition = _condition_from_score(health_score, direction)
        # A weak economy that is improving is a recovery, not a weakness: the
        # level stays in the narrative, the trajectory gets its own label.
        if direction == DIRECTION_IMPROVING and health_score < 45:
            condition = CONDITION_RECOVERY

        cycle = self._cycle(dimensions, momentum)
        recession_risk = self._recession_risk(dimensions)
        usd_bias, usd_contributions = self._usd_bias(dimensions, direction)

        improving = self._moving(dimensions, changes, positive=True)
        deteriorating = self._moving(dimensions, changes, positive=False)
        risks = self._risks(dimensions)

        confidence = _clip(
            sum(DIMENSION_WEIGHTS[key] * dimension.confidence for key, dimension in dimensions.items())
        )

        assessment = EconomyAssessment(
            generated_at=datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            health_score=health_score,
            health_band=_band(health_score),
            condition=condition,
            direction=direction,
            momentum=momentum,
            cycle=cycle,
            recession_risk=recession_risk,
            dimensions=dimensions,
            risks=risks,
            improving=improving,
            deteriorating=deteriorating,
            usd_bias=usd_bias,
            usd_contributions=usd_contributions,
            confidence=confidence,
            data_notes=list(dict.fromkeys(self.notes)),
        )
        # The theoretical basis is computed first: the executive sections quote
        # it, so it has to exist before they are written.
        assessment.theoretical_basis = self._theoretical_basis(assessment)
        assessment.executive_sections = self._executive_sections(assessment)
        assessment.executive_summary = self._executive_summary(assessment)
        return assessment

    # ------------------------------------------------------------------
    def _theoretical_basis(self, assessment: EconomyAssessment) -> list[dict[str, Any]]:
        """The frameworks the assessment rests on, with their citations.

        Every dimension contributes the framework it was judged against, and
        the cross-cutting frameworks that govern the composite reading and the
        cycle classification are added so that the basis of the whole
        assessment is visible in one place.
        """
        library = _framework_library()
        basis: list[dict[str, Any]] = []
        seen: set[str] = set()

        for key in DIMENSION_KEYS:
            dimension = assessment.dimensions.get(key)
            if dimension is None:
                continue
            framework = dimension.framework or {}
            identifier = str(framework.get("id") or "")
            if not identifier or identifier in seen:
                continue
            seen.add(identifier)
            basis.append(
                {
                    "dimension": key,
                    "label": dimension.label,
                    "id": identifier,
                    "name": framework.get("name", ""),
                    "question": framework.get("question", ""),
                    "mechanism": framework.get("mechanism", ""),
                    "rules": framework.get("rules", []),
                    "horizons": framework.get("horizons", {}),
                    "citations": framework.get("citations", []),
                    "observed": dimension.evidence.get("observed_text", ""),
                    "assessable": bool(dimension.evidence.get("assessable")),
                }
            )

        for scope in ("composite", "cycle"):
            for framework in library.for_scope(scope):
                if framework.id in seen:
                    continue
                seen.add(framework.id)
                basis.append(
                    {
                        "dimension": None,
                        "label": scope.replace("_", " ").title(),
                        "id": framework.id,
                        "name": framework.name,
                        "question": framework.question,
                        "mechanism": framework.mechanism,
                        "rules": [rule.statement for rule in framework.rules],
                        "horizons": dict(framework.horizons),
                        "citations": [
                            citation.render()
                            for citation in library.resolved_citations(framework)
                        ],
                        "observed": "",
                        "assessable": True,
                    }
                )
        return basis

    # ------------------------------------------------------------------
    def _refine_conditions(self, dimensions: dict[str, DimensionScore], changes: dict[str, float]) -> None:
        """Re-read the level conditions with the momentum in hand.

        A dimension can be *high* without being *accelerating* - inflation
        above target but stable is "elevated", not "accelerating".  The
        distinction is only possible once the change is known, so it is
        applied here rather than inside ``_dimension``.

        A dimension with no observed evidence is left as it is: a condition
        label is a conclusion, and a conclusion needs something to have been
        observed first.
        """
        growth = dimensions["growth"]
        growth_score, growth_change = growth.score, changes["growth"]
        if growth.available and growth.signals:
            if growth_score >= 65 and growth_change > 1.5:
                growth.condition = "Strong Expansion"
            elif growth_score >= 55:
                growth.condition = "Moderate Expansion"
            elif growth_score < 42 and growth_change > 1.5:
                growth.condition = "Recovery"
            elif growth_score < 42:
                growth.condition = "Contraction"
            elif growth_change < -1.5:
                growth.condition = "Slowing Growth"
            elif growth_score < 48:
                growth.condition = "Stagnation"
            else:
                growth.condition = "Moderate Expansion"

        inflation = dimensions["inflation"]
        inflation_score, inflation_change = inflation.score, changes["inflation"]
        if inflation.available and inflation.signals:
            if inflation_score >= 65 and inflation_change > 1.5:
                inflation.condition = "Inflation Accelerating"
            elif inflation_score >= 65:
                inflation.condition = "Inflation Elevated"
            elif inflation_score >= 55:
                inflation.condition = "Inflation Stabilizing"
            elif inflation_score >= 45:
                inflation.condition = "Disinflation"
            elif inflation_score >= 35:
                inflation.condition = "Price Stability"
            else:
                inflation.condition = "Deflationary Pressure"

        labor = dimensions["labor"]
        labor_score, labor_change = labor.score, changes["labor"]
        if labor.available and labor.signals:
            if labor_score >= 68:
                labor.condition = "Very Strong"
            elif labor_score >= 58:
                labor.condition = "Healthy"
            elif labor_change < -1.5:
                labor.condition = "Cooling"
            elif labor_change > 1.5 and labor_score < 55:
                labor.condition = "Recovering"
            elif labor_score < 40:
                labor.condition = "Weakening"
            else:
                labor.condition = "Cooling"

        business = dimensions["business"]
        business_score, business_change = business.score, changes["business"]
        if business.available and business.signals:
            if business_score >= 65 and business_change > 0:
                business.condition = "Business Expansion"
            elif business_score >= 55:
                business.condition = "Healthy Business Environment"
            elif business_change < -1.5:
                business.condition = "Business Slowdown"
            elif business_score < 42:
                business.condition = "Business Contraction"
            else:
                business.condition = "Mixed Business Conditions"

    # ------------------------------------------------------------------
    def _direction(self, changes: dict[str, float]) -> str:
        positives = [value for value in changes.values() if value > 1.5]
        negatives = [value for value in changes.values() if value < -1.5]
        if not positives and not negatives:
            return DIRECTION_STABLE
        if positives and not negatives:
            return DIRECTION_IMPROVING
        if negatives and not positives:
            return DIRECTION_DETERIORATING
        weighted_positive = sum(DIMENSION_WEIGHTS[k] * v for k, v in changes.items() if v > 0)
        weighted_negative = sum(DIMENSION_WEIGHTS[k] * abs(v) for k, v in changes.items() if v < 0)
        if abs(weighted_positive - weighted_negative) < 0.4:
            return DIRECTION_MIXED
        return DIRECTION_IMPROVING if weighted_positive > weighted_negative else DIRECTION_DETERIORATING

    # ------------------------------------------------------------------
    def _cycle(self, dimensions: dict[str, DimensionScore], momentum: float) -> str:
        growth = dimensions["growth"].score
        labor = dimensions["labor"].score
        inflation = dimensions["inflation"].score
        business = dimensions["business"].score
        monetary = dimensions["monetary"].score

        if growth < 40 and momentum < 0:
            return CYCLE_CONTRACTION
        if growth < 45 and momentum > 0.5:
            return CYCLE_TROUGH if labor < 50 else CYCLE_RECOVERY
        if growth >= 55 and momentum < -1 and inflation >= 55:
            return CYCLE_LATE
        if growth >= 60 and momentum > 0 and labor >= 55:
            return CYCLE_EARLY
        if growth >= 48 and momentum < -1:
            return CYCLE_SLOWDOWN
        if growth >= 52:
            return CYCLE_MID
        return CYCLE_SLOWDOWN

    # ------------------------------------------------------------------
    def _recession_risk(self, dimensions: dict[str, DimensionScore]) -> str:
        """Multi-indicator recession risk - never a single-indicator call."""
        triggers: list[str] = []
        score = 0.0
        evaluated = 0

        stability = dimensions["stability"]
        for signal in stability.signals:
            series_id = signal.get("series_id")
            value = signal.get("value")
            if value is None:
                continue
            evaluated += 1
            if series_id == "T10Y2Y" and float(value) < INVERTED_SPREAD:
                triggers.append(f"yield curve inverted ({float(value):+.2f}pp)")
                score += 22
            if series_id == "STLFSI4" and float(value) > 0:
                triggers.append(f"financial stress index elevated ({float(value):.2f})")
                score += 18
            if series_id == "NFCI" and float(value) > 0:
                triggers.append(f"financial conditions tight ({float(value):.2f})")
                score += 12
            if series_id == "BAMLH0A0HYM2" and float(value) > 4.0:
                triggers.append(f"high yield spread wide ({float(value):.2f}%)")
                score += 14
            if series_id == "UNRATE" and float(value) > 4.6:
                triggers.append(f"unemployment elevated ({float(value):.2f}%)")
                score += 12
            if series_id == "ICSA" and float(value) > 260000:
                triggers.append(f"initial claims elevated ({float(value):,.0f})")
                score += 12

        if dimensions["growth"].score < 42:
            triggers.append(f"growth dimension weak ({dimensions['growth'].reported_score:.0f}/100)")
            score += 16
        if dimensions["labor"].score < 45:
            triggers.append(f"labour dimension weak ({dimensions['labor'].reported_score:.0f}/100)")
            score += 14
        if dimensions["business"].score < 42:
            triggers.append(f"business conditions weak ({dimensions['business'].reported_score:.0f}/100)")
            score += 10

        if evaluated < 3:
            # Too few risk indicators stored to say anything meaningful.
            self._note(
                f"Recession risk is data limited: only {evaluated} of the risk indicators "
                "are stored - the level below is not a low-risk reading."
            )
            return "DATA LIMITED"

        if score >= 55:
            level = RISK_HIGH
        elif score >= 35:
            level = RISK_ELEVATED
        elif score >= 18:
            level = RISK_MODERATE
        else:
            level = RISK_LOW

        self._note(
            "Recession risk is a multi-indicator model output, not an official determination "
            f"({'; '.join(triggers) if triggers else 'no warning triggers'})."
        )
        return level

    # ------------------------------------------------------------------
    def _moving(
        self, dimensions: dict[str, DimensionScore], changes: dict[str, float], positive: bool
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for key, dimension in dimensions.items():
            change = changes[key]
            if positive and change > 1.5:
                rows.append(
                    {
                        "dimension": dimension.label,
                        "detail": dimension.detail,
                        "evidence": f"{dimension.condition} ({change:+.1f} pts)",
                        "score": round(dimension.score, 1),
                    }
                )
            elif not positive and change < -1.5:
                rows.append(
                    {
                        "dimension": dimension.label,
                        "detail": dimension.detail,
                        "evidence": f"{dimension.condition} ({change:+.1f} pts)",
                        "score": round(dimension.score, 1),
                    }
                )
        rows.sort(key=lambda row: abs(row["score"] - 50.0), reverse=True)
        return rows

    # ------------------------------------------------------------------
    def _risks(self, dimensions: dict[str, DimensionScore]) -> list[dict[str, Any]]:
        """Ranked risks, each traceable to the supporting indicators."""
        risks: list[dict[str, Any]] = []

        def add(title: str, severity: str, detail: str, indicators: Sequence[str]) -> None:
            risks.append(
                {
                    "title": title,
                    "severity": severity,
                    "detail": detail,
                    "indicators": list(indicators),
                }
            )

        inflation = dimensions["inflation"]
        if inflation.score >= 65:
            add(
                "Persistent inflation pressure",
                "HIGH" if inflation.score >= 75 else "MODERATE",
                f"Inflation dimension reads {inflation.condition} at {inflation.reported_score:.0f}/100.",
                [s["label"] for s in inflation.signals[:3]],
            )
        labor = dimensions["labor"]
        if labor.score < 48:
            add(
                "Labor market deterioration",
                "HIGH" if labor.score < 38 else "MODERATE",
                f"Labor dimension reads {labor.condition} at {labor.reported_score:.0f}/100.",
                [s["label"] for s in labor.signals[:3]],
            )
        consumer = dimensions["consumer"]
        if consumer.score < 45:
            add(
                "Consumer credit stress",
                "HIGH" if consumer.score < 35 else "MODERATE",
                f"Consumer dimension reads {consumer.condition} at {consumer.reported_score:.0f}/100.",
                [s["label"] for s in consumer.signals[:3]],
            )
        business = dimensions["business"]
        if business.score < 45:
            add(
                "Business contraction",
                "HIGH" if business.score < 36 else "MODERATE",
                f"Business dimension reads {business.condition} at {business.reported_score:.0f}/100.",
                [s["label"] for s in business.signals[:3]],
            )
        monetary = dimensions["monetary"]
        if monetary.score >= 68:
            add(
                "Restrictive financial conditions",
                "MODERATE",
                f"Monetary dimension reads {monetary.condition} at {monetary.reported_score:.0f}/100.",
                [s["label"] for s in monetary.signals[:3]],
            )
        fiscal = dimensions["fiscal_trade"]
        if fiscal.score < 42:
            add(
                "Fiscal vulnerabilities",
                "MODERATE",
                f"Fiscal and external dimension reads {fiscal.condition} at {fiscal.reported_score:.0f}/100.",
                [s["label"] for s in fiscal.signals[:3]],
            )
        stability = dimensions["stability"]
        if stability.score < 45:
            add(
                "Financial stability risk",
                "HIGH" if stability.score < 35 else "MODERATE",
                f"Stability dimension reads {stability.condition} at {stability.reported_score:.0f}/100.",
                [s["label"] for s in stability.signals[:3]],
            )
        growth = dimensions["growth"]
        if growth.score < 45:
            add(
                "Economic contraction",
                "HIGH" if growth.score < 36 else "MODERATE",
                f"Growth dimension reads {growth.condition} at {growth.reported_score:.0f}/100.",
                [s["label"] for s in growth.signals[:3]],
            )

        order = {"HIGH": 0, "MODERATE": 1, "LOW": 2}
        risks.sort(key=lambda risk: order.get(risk["severity"], 3))
        for index, risk in enumerate(risks, start=1):
            risk["rank"] = index
        return risks

    # ------------------------------------------------------------------
    def _usd_bias(
        self, dimensions: dict[str, DimensionScore], direction: str
    ) -> tuple[str, dict[str, float]]:
        """How the economic backdrop supports or threatens the dollar."""
        contributions = {
            "growth": round((dimensions["growth"].score - 50.0) / 10.0, 1),
            "inflation": round((dimensions["inflation"].score - 50.0) / 10.0, 1),
            "labor": round((dimensions["labor"].score - 50.0) / 10.0, 1),
            "monetary": round((dimensions["monetary"].score - 50.0) / 10.0, 1),
        }
        composite = sum(contributions.values()) / len(contributions)
        if composite >= 8:
            bias = "SUPPORTIVE"
        elif composite <= -8:
            bias = "UNFAVOURABLE"
        else:
            bias = "NEUTRAL"
        contributions["composite"] = round(composite, 1)
        return bias, contributions

    # ------------------------------------------------------------------
    def _executive_sections(self, assessment: EconomyAssessment) -> list[dict[str, str]]:
        """The assessment as structured sections.

        Each entry is ``{"title": ..., "body": ...}``.  The body may carry
        ``**emphasis**`` markers, which the interface renders as real
        typography rather than as literal Markdown.
        """
        dimensions = assessment.dimensions

        def signal_text(key: str, count: int = 2) -> str:
            signals = [s for s in dimensions[key].signals if s.get("value") is not None]
            if not signals:
                return "no stored observations"
            parts = []
            for signal in signals[:count]:
                parts.append(f"{signal['label']} {signal['detail']}")
            return "; ".join(parts)

        def basis_text(key: str) -> str:
            """The observed evidence and the framework the reading rests on."""
            dimension = dimensions[key]
            framework = dimension.framework or {}
            if not framework:
                return ""
            observed = str(dimension.evidence.get("observed_text") or "").strip()
            citations = list(framework.get("citations") or [])
            parts: list[str] = []
            if observed:
                parts.append(f"Observed first: {observed.rstrip('.')}.")
            missing = [str(item) for item in (dimension.evidence.get("missing") or [])]
            if missing:
                shown = ", ".join(missing[:3])
                if len(missing) > 3:
                    shown += f" and {len(missing) - 3} more"
                parts.append(
                    "Series this framework asks for that this reading does not observe: "
                    f"{shown}. The judgement therefore rests on the evidence observed "
                    "for this dimension."
                )
            if citations:
                parts.append(
                    f"Judged against *{framework.get('name', '')}* "
                    f"({citations[0]}), which asks: {framework.get('question', '')}"
                )
            return " ".join(parts)

        def unassessable(key: str, label: str) -> str:
            """The wording used when a dimension has no observed evidence."""
            dimension = dimensions[key]
            missing = dimension.missing or []
            detail = (
                f" {', '.join(missing[:3])} are not stored, so this dimension cannot be "
                "assessed from the evidence held and no condition is assigned."
                if missing
                else " No observations are stored, so this dimension cannot be assessed "
                "from the evidence held and no condition is assigned."
            )
            return (
                f"The {label.lower()} dimension could not be assessed.{detail} "
                "The framework that would judge it is recorded, and the gap is disclosed "
                "in the data notes."
            )

        def outlook_text() -> str:
            """Past, present and future, in the terms the frameworks use."""
            library = _framework_library()
            frameworks = library.for_scope("outlook")
            if not frameworks:
                return ""
            parts: list[str] = []
            for framework in frameworks[:2]:
                horizons = framework.horizons or {}
                past = horizons.get("past")
                present = horizons.get("present")
                future = horizons.get("future")
                if not (past or present or future):
                    continue
                parts.append(
                    f"On the framework of {framework.name}: past - {past}. "
                    f"Present - {present}. Forward view (conditional, not a forecast) - {future}."
                )
            return " " + " ".join(parts) if parts else ""

        sections: list[dict[str, str]] = [
            {
                "title": "OVERALL ECONOMIC CONDITION",
                "body": (
                    f"The United States economy is assessed as **{assessment.condition}** with an "
                    f"economic health score of **{assessment.reported_score:.0f}/100** "
                    f"({assessment.health_band}). The direction of travel is "
                    f"**{assessment.direction}** and the cycle position is assessed as "
                    f"**{assessment.cycle}**. Recession risk on the platform's multi-indicator "
                    "model is **"
                    f"{assessment.recession_risk}**. These labels are this platform's own "
                    "analytical framework and are not official government determinations."
                ),
            },
        ]

        def dimension_body(key: str, label: str, assessed: str) -> str:
            """The body of a dimension section, or the reason it has none."""
            if not dimensions[key].signals:
                return unassessable(key, label)
            return assessed + (" " + basis_text(key) if basis_text(key) else "")

        sections.extend(
            [
            {
                "title": "ECONOMIC GROWTH",
                "body": dimension_body(
                    "growth",
                    "Growth",
                    f"The growth dimension reads **{dimensions['growth'].condition}** at "
                    f"{dimensions['growth'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('growth')}. Growth momentum contributes {assessment.momentum:+.1f} "
                    "points to the overall score relative to the previous observation period.",
                ),
            },
            {
                "title": "INFLATION ENVIRONMENT",
                "body": dimension_body(
                    "inflation",
                    "Inflation",
                    f"The inflation dimension reads **{dimensions['inflation'].condition}** at "
                    f"{dimensions['inflation'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('inflation')}. Inflation momentum is therefore judged "
                    + (
                        "accelerating"
                        if dimensions["inflation"].score >= 65
                        else "stabilizing"
                        if dimensions["inflation"].score >= 50
                        else "easing"
                    )
                    + ", which shapes the Federal Reserve reaction function discussed below.",
                ),
            },
            {
                "title": "EMPLOYMENT CONDITIONS",
                "body": dimension_body(
                    "labor",
                    "Labor",
                    f"The labor dimension reads **{dimensions['labor'].condition}** at "
                    f"{dimensions['labor'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('labor')}. A tighter labor market raises wage and inflation "
                    "pressure; a looser one argues for policy support.",
                ),
            },
            {
                "title": "CONSUMER HEALTH",
                "body": dimension_body(
                    "consumer",
                    "Consumer",
                    f"The consumer dimension reads **{dimensions['consumer'].condition}** at "
                    f"{dimensions['consumer'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('consumer')}. Household purchasing power and the spending trend "
                    "are the two channels through which consumer weakness reaches GDP.",
                ),
            },
            {
                "title": "BUSINESS ENVIRONMENT",
                "body": dimension_body(
                    "business",
                    "Business",
                    f"The business dimension reads **{dimensions['business'].condition}** at "
                    f"{dimensions['business'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('business')}. Manufacturing and services activity, orders and "
                    "capacity utilisation are the indicators that separate expansion from contraction.",
                ),
            },
            {
                "title": "FEDERAL RESERVE & MONETARY POLICY",
                "body": dimension_body(
                    "monetary",
                    "Monetary",
                    f"The monetary dimension reads **{dimensions['monetary'].condition}** at "
                    f"{dimensions['monetary'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('monetary')}. Policy restrictiveness is judged against a "
                    f"{NEUTRAL_REAL_RATE:.1f}% real neutral rate assumption; the inflation reading "
                    "above is the counterweight that determines whether high rates are "
                    "demand-driven or inflation-driven.",
                ),
            },
            {
                "title": "FISCAL POSITION & EXTERNAL BALANCE",
                "body": dimension_body(
                    "fiscal_trade",
                    "Fiscal and external",
                    f"The fiscal and external dimension reads "
                    f"**{dimensions['fiscal_trade'].condition}** at "
                    f"{dimensions['fiscal_trade'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('fiscal_trade')}. The budget balance is read on a cyclically "
                    "adjusted basis, so an automatic stabiliser is not mistaken for a policy "
                    "decision.",
                ),
            },
            {
                "title": "FINANCIAL STABILITY",
                "body": dimension_body(
                    "stability",
                    "Stability",
                    f"The stability dimension reads **{dimensions['stability'].condition}** at "
                    f"{dimensions['stability'].reported_score:.0f}/100. Supporting evidence: "
                    f"{signal_text('stability')}. Credit spreads and financial conditions are "
                    "read against their reference points, because the credit channel leads the "
                    "cycle.",
                ),
            },
            {
                "title": "ECONOMIC RISKS",
                "body": self._risk_paragraph(assessment),
            },
            {
                "title": "ECONOMIC OUTLOOK",
                "body": (
                    f"The balance of evidence points to a {assessment.direction.lower()} near-term "
                    f"trajectory, with the composite assessment moving {assessment.momentum:+.1f} "
                    "points versus the previous observation period. Data coverage is "
                    f"{assessment.reported_confidence * 100:.0f}% and the weakest-covered dimensions are "
                    "disclosed in the data notes."
                    + outlook_text()
                ),
            },
            {
                "title": "USD FUNDAMENTAL IMPLICATION",
                "body": (
                    f"The economic backdrop is **{assessment.usd_bias}** for the US dollar. Growth "
                    f"contributes {assessment.usd_contributions.get('growth', 0):+.1f}, inflation "
                    f"{assessment.usd_contributions.get('inflation', 0):+.1f}, labor "
                    f"{assessment.usd_contributions.get('labor', 0):+.1f} and monetary policy "
                    f"{assessment.usd_contributions.get('monetary', 0):+.1f}, for a composite of "
                    f"{assessment.usd_contributions.get('composite', 0):+.1f}. These are structural "
                    "fundamentals and are distinct from observed market pricing, which can diverge "
                    "from fundamentals for extended periods."
                ),
            },
            ]
        )

        if assessment.theoretical_basis:
            lines: list[str] = []
            for entry in assessment.theoretical_basis:
                citations = entry.get("citations") or []
                citation = f" ({citations[0]})" if citations else ""
                lines.append(
                    f"- **{entry.get('label', '')}** - {entry.get('name', '')}{citation}. "
                    f"{entry.get('question', '')}"
                )
            sections.append(
                {
                    "title": "ANALYTICAL BASIS",
                    "body": (
                        "Every reading above was made against a framework distilled from the "
                        "reference library, and every framework was applied to observed data "
                        "before a conclusion was drawn. The frameworks behind this assessment:\n"
                        + "\n".join(lines)
                    ),
                    "kind": "bullets",
                }
            )

        if assessment.data_notes:
            sections.append(
                {
                    "title": "DATA LIMITATIONS",
                    "body": "\n".join(f"- {note}" for note in assessment.data_notes[:8]),
                    "kind": "bullets",
                }
            )
        return sections

    def _executive_summary(self, assessment: EconomyAssessment) -> str:
        """Deterministic, evidence-based narrative.

        The plain-text form is kept for the API, the stored assessments and the
        tests; it is a faithful mirror of :meth:`_executive_sections`, so the
        interface can render the structured form without ever showing a raw
        Markdown marker.
        """
        blocks = [
            f"#### {section['title']}\n{section['body']}"
            for section in self._executive_sections(assessment)
        ]
        return "\n\n".join(blocks)

    def _risk_paragraph(self, assessment: EconomyAssessment) -> str:
        if not assessment.risks:
            return (
                "No dimension is currently below its neutral reading, so no economy-wide risk "
                "is flagged by the scoring framework. This is a statement about the absence of "
                "weak readings, not a claim that risks are absent."
            )
        top = assessment.risks[:3]
        lines = ", ".join(f"{risk['title']} ({risk['severity']})" for risk in top)
        detail = " ".join(risk["detail"] for risk in top)
        return f"The highest ranked risks are {lines}. {detail}"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def analyze_economy(
    db: Database,
    settings: Settings | None = None,
    *,
    lookback: int | None = None,
    as_of: date | None = None,
    history_cache: dict[str, list[dict[str, Any]]] | None = None,
) -> EconomyAssessment:
    """Assess the current condition of the US economy from stored evidence.

    ``as_of`` evaluates the economy as it stood on that date: only the
    observations published by then are visible.  It is the historical reading,
    not the current one.
    """
    return EconomyConditionEngine(
        db, settings, lookback=lookback, as_of=as_of, history_cache=history_cache
    ).build()


def run_assessment(
    db: Database, settings: Settings | None = None, *, persist: bool = True
) -> EconomyAssessment:
    """Compute the assessment and store it for historical comparison."""
    assessment = analyze_economy(db, settings)
    if persist:
        try:
            db.upsert_economic_assessment(assessment.to_dict())
        except Exception as exc:  # noqa: BLE001 - persistence must not break the read
            LOGGER.warning("Could not persist the economic assessment: %s", exc)
    return assessment


