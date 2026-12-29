"""The scarcity effect in the USD economy.

The dollar's price is set by two forces.  The first is **fundamentals**: what the
United States economy is doing - growth, inflation and employment - which is
what the USD regime engine already scores.  The second is **scarcity**: how much
dollar liquidity the world has to work with.  When dollars are scarce - funding
stress, real yields that make holding dollars attractive, a thin supply of
dollar money - the dollar appreciates *regardless* of what the US economy is
doing, and that premium is a liquidity phenomenon which tends to reverse once
conditions ease.

A strong dollar is therefore not, by itself, a vote on the US economy, and this
module exists to say which of the two forces is carrying it.

The read follows the discipline of the rest of the terminal.  It observes first
(every number carries its series, value, observation date and source), compares
second (each driver is placed against its own trailing history, because these
series have no published target), and concludes third (with the framework and
the page it comes from stated alongside the conclusion).  Where the evidence is
missing, the read says so instead of filling the gap.

The scarcity drivers are read from the **stored** series:

===========================  ==========================================
Driver                       Reading
===========================  ==========================================
``NFCI``                     Tight financial conditions mean a higher
                             price for dollar liquidity.  The index is
                             standardised: zero is average conditions, so
                             the level itself is the reading.
``STLFSI4``                  Funding stress makes holders hoard dollars.
                             This index is standardised the same way, so
                             the level is read against zero.
``BAMLH0A0HYM2``             A wide credit spread is stress, and stress
                             makes holders hoard the safe currency.
``DFII10``                   A higher real return is the carry demand for
                             dollars; it has no published zero, so it is
                             read against its own trailing history.
``M2SL``                     Faster dollar money growth is abundant
                             liquidity, not scarcity - so it is read the
                             other way round.
===========================  ==========================================

The price itself - the dollar index, the broad dollar, gold and the curve - is
kept out of the index and used as **confirmation**: the index explains the
price, so the price cannot also be its own explanation.  Gold is the classic
tell: a dollar and gold rising together is a liquidity episode, not a growth
episode, and an inverted curve has marked dollar-funding stress episodes.

The scarcity leg is judged against *Financial economics: present value, risk and
required return* (McConnell, ch. 37) - the price of an asset against the return
and the risk being priced - and the fundamentals leg against *The dollar:
fundamentals and the external balance* (McConnell, ch. 41).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Sequence

from config import Settings
from db.database import Database

from analytics.frameworks import Citation, Framework, FrameworkLibrary, get_library

LOGGER = logging.getLogger(__name__)

#: The scarcity drivers, in the order they are shown.  ``invert`` reads the
#: series the other way round: for those, a *lower* value means more scarcity.
#: ``basis`` says how a driver is read: ``zero`` for the standardised indices,
#: whose published zero is the reference, and ``history`` for the rest, which
#: are read against their own trailing history.
SCARCITY_DRIVERS: tuple[dict[str, Any], ...] = (
    {
        "key": "financial_conditions",
        "label": "National financial conditions",
        "series_id": "NFCI",
        "kind": "level",
        "basis": "zero",
        "unit": "",
        "weight": 0.30,
        "invert": False,
        "note": (
            "Zero is average conditions; a positive reading means tight conditions "
            "and a higher price for dollar liquidity."
        ),
    },
    {
        "key": "financial_stress",
        "label": "St. Louis Fed financial stress",
        "series_id": "STLFSI4",
        "kind": "level",
        "basis": "zero",
        "unit": "",
        "weight": 0.25,
        "invert": False,
        "note": (
            "Zero is average stress; a positive reading means funding stress, and "
            "stress makes holders hoard dollars."
        ),
    },
    {
        "key": "real_yield",
        "label": "10Y real yield",
        "series_id": "DFII10",
        "kind": "level",
        "basis": "history",
        "unit": "%",
        "weight": 0.20,
        "invert": False,
        "note": (
            "A higher real return is the carry demand for dollars, so it is read "
            "against its own trailing history."
        ),
    },
    {
        "key": "dollar_supply",
        "label": "M2 growth (YoY)",
        "series_id": "M2SL",
        "kind": "yoy",
        "basis": "history",
        "unit": "%",
        "weight": 0.15,
        "invert": True,
        "note": "Faster dollar money growth is abundant liquidity, not scarcity.",
    },
    {
        "key": "credit_spread",
        "label": "US high-yield credit spread",
        "series_id": "BAMLH0A0HYM2",
        "kind": "level",
        "basis": "history",
        "unit": "%",
        "weight": 0.10,
        "invert": False,
        "note": (
            "A wide credit spread is stress, and stress makes holders hoard the "
            "safe currency."
        ),
    },
)

#: How many observations of a driver form its own reference history.
SCARCITY_WINDOW = 60

#: The gap between the two legs that decides which one is carrying the dollar.
SCARCITY_GAP_THRESHOLD = 10.0

VERDICT_SCARCITY = "Scarcity-led"
VERDICT_FUNDAMENTALS = "Fundamentals-led"
VERDICT_TWO_WAY = "Two-way"

#: The pillars that carry the fundamentals leg.  The liquidity pillar is
#: excluded: it is the scarcity leg, and counting it twice would let the
#: scarcity premium explain itself.
FUNDAMENTAL_PILLARS = ("growth", "inflation", "labor")


# ---------------------------------------------------------------------------
# Data objects
# ---------------------------------------------------------------------------
@dataclass
class ScarcityComponent:
    """One scarcity driver, as observed and as read."""

    key: str
    label: str
    series_id: str
    value: float | None = None
    unit: str = ""
    #: Pressure on dollar liquidity, 0-100, where 50 is this series' own
    #: average over the reference window.
    pressure: float = 50.0
    weight: float = 0.0
    direction: str = "higher means scarcer"
    obs_date: str | None = None
    source: str = "FRED"
    detail: str = ""
    note: str = ""
    available: bool = True

    @property
    def reading(self) -> str:
        """How this driver reads, in words."""
        if not self.available or self.value is None:
            return "not observed"
        if self.pressure >= 70:
            return "scarce"
        if self.pressure >= 55:
            return "tightening"
        if self.pressure <= 30:
            return "ample"
        if self.pressure <= 45:
            return "easing"
        return "neutral"

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "series_id": self.series_id,
            "value": self.value,
            "unit": self.unit,
            "pressure": round(self.pressure, 1),
            "weight": self.weight,
            "direction": self.direction,
            "obs_date": self.obs_date,
            "source": self.source,
            "detail": self.detail,
            "note": self.note,
            "available": self.available,
            "reading": self.reading,
        }


@dataclass
class ScarcityRead:
    """The scarcity leg of the dollar, compared with the fundamentals leg."""

    scarcity_index: float = 50.0
    fundamentals_index: float = 50.0
    gap: float = 0.0
    verdict: str = VERDICT_TWO_WAY
    implication: str = ""
    components: list[ScarcityComponent] = field(default_factory=list)
    observations: list[dict[str, Any]] = field(default_factory=list)
    confirmation: list[dict[str, Any]] = field(default_factory=list)
    coverage: float = 0.0
    assessable: bool = False
    missing: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    framework: dict[str, Any] = field(default_factory=dict)
    contrast_framework: dict[str, Any] = field(default_factory=dict)

    @property
    def observed_text(self) -> str:
        """The evidence, stated before the conclusion."""
        if not self.observations:
            return "No stored observations were available for the scarcity read."
        return "; ".join(item["text"] for item in self.observations)

    def to_dict(self) -> dict[str, Any]:
        return {
            "scarcity_index": round(self.scarcity_index, 1),
            "fundamentals_index": round(self.fundamentals_index, 1),
            "gap": round(self.gap, 1),
            "verdict": self.verdict,
            "implication": self.implication,
            "components": [component.to_dict() for component in self.components],
            "observations": list(self.observations),
            "confirmation": list(self.confirmation),
            "observed_text": self.observed_text,
            "coverage": round(self.coverage, 2),
            "assessable": self.assessable,
            "missing": list(self.missing),
            "notes": list(self.notes),
            "framework": self.framework,
            "contrast_framework": self.contrast_framework,
        }


# ---------------------------------------------------------------------------
# Numeric helpers
# ---------------------------------------------------------------------------
def _values(history: Sequence[dict[str, Any]]) -> list[float]:
    return [float(row["value"]) for row in history if row.get("value") is not None]


def _yoy(history: Sequence[dict[str, Any]], periods: int = 12) -> list[float]:
    """Year-on-year growth of a monthly series."""
    values = _values(history)
    out: list[float] = []
    for index in range(periods, len(values)):
        base = values[index - periods]
        if base:
            out.append((values[index] / base - 1.0) * 100.0)
    return out


def _zscore(values: Sequence[float], window: int) -> float | None:
    """How far the newest value sits from its own recent average."""
    if len(values) < 6:
        return None
    sample = list(values)[-window:]
    if len(sample) < 6:
        return None
    mean = sum(sample) / len(sample)
    variance = sum((value - mean) ** 2 for value in sample) / (len(sample) - 1)
    deviation = variance**0.5
    if deviation <= 1e-12:
        return 0.0
    return (float(values[-1]) - mean) / deviation


def _clip(value: float, limit: float = 2.0) -> float:
    return max(-limit, min(limit, value))


# ---------------------------------------------------------------------------
# The read
# ---------------------------------------------------------------------------
def _driver_history(
    db: Database, series_id: str, kind: str
) -> tuple[list[float], list[str]]:
    """The derived series of a driver, with the date of each observation."""
    history = db.macro_history(series_id)
    rows = [row for row in history if row.get("value") is not None]
    if not rows:
        return [], []
    if kind == "yoy":
        values = _yoy(rows)
        dates = [row["obs_date"] for row in rows][12:]
        return values, dates
    return _values(rows), [row["obs_date"] for row in rows]


def _framework_payload(
    framework: Framework | None, library: FrameworkLibrary
) -> dict[str, Any]:
    """A framework with its citations, for the interface and the report."""
    if framework is None:
        return {}
    return {
        "id": framework.id,
        "name": framework.name,
        "question": framework.question,
        "mechanism": framework.mechanism,
        "rules": [rule.statement for rule in framework.rules],
        "horizons": dict(framework.horizons),
        "citations": [
            citation.render() for citation in library.resolved_citations(framework)
        ],
        "indicator_list": list(framework.indicators),
    }


def _confirmation(db: Database) -> list[dict[str, Any]]:
    """The price evidence: what the dollar did, and what gold did with it."""
    items: list[dict[str, Any]] = []
    quotes = {row.get("proxy_for"): row for row in db.market_quotes()}
    dxy = quotes.get("DXY")
    if dxy:
        items.append(
            {
                "key": "dxy",
                "label": "Dollar index (DXY)",
                "value": dxy.get("value"),
                "unit": "",
                "change_pct": dxy.get("change_pct"),
                "as_of": dxy.get("as_of"),
                "source": dxy.get("source", "market"),
                "text": (
                    f"Dollar index {float(dxy.get('value')):.2f}"
                    + (
                        f", {float(dxy.get('change_pct')):+.2f}% on the session"
                        if dxy.get("change_pct") is not None
                        else ""
                    )
                    + f" ({dxy.get('source', 'market')})"
                ),
            }
        )
    gold = quotes.get("XAUUSD")
    if gold:
        items.append(
            {
                "key": "gold",
                "label": "Gold",
                "value": gold.get("value"),
                "unit": "",
                "change_pct": gold.get("change_pct"),
                "as_of": gold.get("as_of"),
                "source": gold.get("source", "market"),
                "text": (
                    f"Gold {float(gold.get('value')):,.2f}"
                    + (
                        f", {float(gold.get('change_pct')):+.2f}% on the session"
                        if gold.get("change_pct") is not None
                        else ""
                    )
                    + f" ({gold.get('source', 'market')})"
                ),
            }
        )
    for series_id, label, kind in (
        ("DTWEXBGS", "Nominal broad dollar", "yoy"),
        ("RBUSBIS", "Real broad dollar", "yoy"),
    ):
        values, dates = _driver_history(db, series_id, kind)
        if not values:
            continue
        items.append(
            {
                "key": series_id,
                "label": label,
                "value": values[-1],
                "unit": "%",
                "change_pct": None,
                "as_of": dates[-1] if dates else None,
                "source": "FRED",
                "text": f"{label} {values[-1]:+.2f}% YoY ({dates[-1] if dates else 'n/a'}, FRED)",
            }
        )
    curve_values, curve_dates = _driver_history(db, "T10Y2Y", "level")
    if curve_values:
        inverted = curve_values[-1] < 0
        items.append(
            {
                "key": "T10Y2Y",
                "label": "10Y-2Y curve",
                "value": curve_values[-1],
                "unit": "%",
                "change_pct": None,
                "as_of": curve_dates[-1] if curve_dates else None,
                "source": "FRED",
                "text": (
                    f"10Y-2Y curve {curve_values[-1]:+.2f}% on "
                    f"{curve_dates[-1] if curve_dates else 'n/a'} (FRED) - "
                    + ("inverted" if inverted else "not inverted")
                ),
            }
        )
    return items


def scarcity_attribution(read: ScarcityRead) -> dict[str, Any]:
    """The attribution attached to the USD regime.

    This is deliberately compact: it says *which leg is carrying the dollar*
    and what was observed, so the regime call is never published without it.
    It never enters the score - the regime's liquidity pillar already carries
    the scarcity drivers, so adding the scarcity index to the score would
    count the same four series twice.
    """
    return {
        "verdict": read.verdict,
        "scarcity_index": round(read.scarcity_index, 1),
        "fundamentals_index": round(read.fundamentals_index, 1),
        "gap": round(read.gap, 1),
        "observed": read.observed_text,
        "implication": read.implication,
        "assessable": read.assessable,
    }


def compute_scarcity(
    db: Database,
    settings: Settings | None = None,
    *,
    regime: Any | None = None,
    library: FrameworkLibrary | None = None,
) -> ScarcityRead:
    """Read the scarcity leg of the dollar and compare it with fundamentals.

    ``regime`` is an existing :class:`~analytics.usd_regime.RegimeReport`; when
    it is not supplied the fundamentals leg is computed from the database.
    """
    lib = library or get_library()
    if regime is None:
        from analytics.usd_regime import compute_regime  # local import: no cycle

        regime = compute_regime(db, settings)

    read = ScarcityRead()

    # -- the scarcity drivers -------------------------------------------
    weighted_total = 0.0
    weighted_sum = 0.0
    for driver in SCARCITY_DRIVERS:
        values, dates = _driver_history(db, driver["series_id"], driver["kind"])
        if not values:
            read.components.append(
                ScarcityComponent(
                    key=driver["key"],
                    label=driver["label"],
                    series_id=driver["series_id"],
                    unit=driver["unit"],
                    weight=driver["weight"],
                    direction=(
                        "lower means scarcer"
                        if driver["invert"]
                        else "higher means scarcer"
                    ),
                    available=False,
                    note=driver["note"],
                    detail="no data stored",
                )
            )
            read.missing.append(driver["series_id"])
            read.notes.append(
                f"{driver['label']}: no {driver['series_id']} data in the database."
            )
            continue

        z = _zscore(values, SCARCITY_WINDOW)
        if z is None and driver.get("basis") != "zero":
            read.components.append(
                ScarcityComponent(
                    key=driver["key"],
                    label=driver["label"],
                    series_id=driver["series_id"],
                    value=values[-1],
                    unit=driver["unit"],
                    weight=driver["weight"],
                    direction=(
                        "lower means scarcer"
                        if driver["invert"]
                        else "higher means scarcer"
                    ),
                    obs_date=dates[-1] if dates else None,
                    available=False,
                    note=driver["note"],
                    detail="insufficient history",
                )
            )
            read.missing.append(driver["series_id"])
            continue

        if driver.get("basis") == "zero":
            # A standardised index: the publisher's zero is the reference, so
            # the level itself is the reading.  One point of the index is one
            # quarter of the pressure scale.
            pressure = 50.0 + 25.0 * (-values[-1] if driver["invert"] else values[-1])
            comparison = (
                f"{pressure:.0f}/100 against the index's published zero"
            )
        else:
            z = _clip(z if z is not None else 0.0)
            pressure = 50.0 + 25.0 * (-z if driver["invert"] else z)
            comparison = (
                f"{pressure:.0f}/100 against its own {SCARCITY_WINDOW}-observation history"
            )
        pressure = max(0.0, min(100.0, pressure))
        value = values[-1]
        obs_date = dates[-1] if dates else None
        component = ScarcityComponent(
            key=driver["key"],
            label=driver["label"],
            series_id=driver["series_id"],
            value=value,
            unit=driver["unit"],
            pressure=pressure,
            weight=driver["weight"],
            direction=(
                "lower means scarcer" if driver["invert"] else "higher means scarcer"
            ),
            obs_date=obs_date,
            source="FRED",
            detail=f"{value:+.2f}{driver['unit']} on {obs_date}, {comparison}",
            note=driver["note"],
        )
        read.components.append(component)
        weighted_sum += pressure * driver["weight"]
        weighted_total += driver["weight"]
        read.observations.append(
            {
                "key": component.key,
                "label": component.label,
                "series_id": component.series_id,
                "value": value,
                "unit": component.unit,
                "obs_date": obs_date,
                "source": "FRED",
                "text": component.detail,
            }
        )

    read.coverage = (weighted_total / sum(d["weight"] for d in SCARCITY_DRIVERS)) if weighted_total else 0.0
    read.scarcity_index = (weighted_sum / weighted_total) if weighted_total else 50.0

    # -- the fundamentals leg -------------------------------------------
    pillar_scores = {
        key: float(pillar.score)
        for key, pillar in (regime.pillars or {}).items()
        if key in FUNDAMENTAL_PILLARS
    }
    if pillar_scores:
        weights = {"growth": 0.30, "inflation": 0.30, "labor": 0.20}
        total = sum(weights[key] for key in pillar_scores)
        read.fundamentals_index = (
            sum(pillar_scores[key] * weights[key] for key in pillar_scores) / total
            if total
            else 50.0
        )
    else:
        read.notes.append(
            "No pillar scores were available, so the fundamentals leg is reported at "
            "its neutral midpoint."
        )

    read.gap = read.scarcity_index - read.fundamentals_index
    if read.gap >= SCARCITY_GAP_THRESHOLD:
        read.verdict = VERDICT_SCARCITY
    elif read.gap <= -SCARCITY_GAP_THRESHOLD:
        read.verdict = VERDICT_FUNDAMENTALS
    else:
        read.verdict = VERDICT_TWO_WAY

    read.implication = _implication(read)
    read.confirmation = _confirmation(db)
    read.assessable = bool(read.observations)
    read.framework = _framework_payload(lib.by_id("financial_pricing"), lib)
    read.contrast_framework = _framework_payload(lib.by_id("usd_fundamentals"), lib)

    if not read.assessable:
        read.implication = (
            "No stored observations are available for the scarcity drivers, so the "
            "dollar's scarcity cannot be assessed from the evidence held."
        )

    # The regime carries the attribution, so the dollar call cannot be
    # published without saying what is behind it.
    if hasattr(regime, "scarcity"):
        regime.scarcity = scarcity_attribution(read)
    return read


def _implication(read: ScarcityRead) -> str:
    """What the reading means for a decision about the dollar."""
    scarcity = read.scarcity_index
    fundamentals = read.fundamentals_index
    if read.verdict == VERDICT_SCARCITY:
        return (
            f"The dollar is being carried by scarcity rather than by the US economy: "
            f"liquidity pressure reads {scarcity:.0f}/100 against a fundamentals leg of "
            f"{fundamentals:.0f}/100. A scarcity premium is a liquidity phenomenon - it "
            "builds while funding is tight and reverses when it eases - so a decision "
            "that leans on dollar strength should discount it and watch the financial "
            "conditions, the stress index and the growth of dollar money."
        )
    if read.verdict == VERDICT_FUNDAMENTALS:
        return (
            f"The dollar's strength is earned by the US economy rather than by scarcity: "
            f"the fundamentals leg reads {fundamentals:.0f}/100 against a liquidity "
            f"pressure of {scarcity:.0f}/100. The premium therefore persists only while "
            "growth and inflation hold, and the dollar's direction should be read off "
            "the US data rather than off the funding market."
        )
    return (
        f"Both legs are present and close: liquidity pressure reads {scarcity:.0f}/100 "
        f"against a fundamentals leg of {fundamentals:.0f}/100. The dollar's direction "
        "is therefore a two-way call between the US economy and the supply of dollar "
        "liquidity, and neither side deserves the whole weight."
    )


def scarcity_read_payload(read: ScarcityRead) -> dict[str, Any]:
    """The read as the interface and the report consume it."""
    return read.to_dict()
