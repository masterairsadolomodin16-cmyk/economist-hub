"""Surprise engine.

Computes, for every released event:

``surprise = actual - forecast``

and converts it into a **USD directional bias** using the polarity of the
indicator.  Higher CPI / payrolls / GDP are hawkish (bullish USD); higher
unemployment / jobless claims are dovish (bearish USD).

Advanced layer
--------------
When the caller supplies the *history* of previous raw surprises for the same
indicator, the engine also computes:

* ``zscore``    - the surprise in standard deviations of that history,
  ``(actual - forecast) / stdev(history)``;
* ``percentile``- where the current surprise sits inside the history (0-100);
* ``magnitude`` - ``INSIGNIFICANT`` / ``MODERATE`` / ``LARGE`` / ``EXTREME``,
  bucketed on the absolute z-score;
* ``confidence``- a 0-1 score combining how much history is available with
  how extreme the surprise is;
* ``reasoning`` - a one-sentence USD interpretation of the print.

All of these fields default to ``None``: without a history the engine behaves
exactly as it did before the upgrade.

Polarity is configurable
------------------------
:class:`POLARITY_OVERRIDES` maps a *keyword* to a polarity and takes
precedence over the built-in :data:`POLARITY_RULES`.  Use
:func:`set_polarity_overrides` to install a mapping (the module-level dict is
mutated in place, so importers keep seeing the change) and
:func:`polarity_for` to resolve a single event name.

Inline handling
---------------
A print without a consensus forecast cannot be a beat or a miss: the engine
keeps returning ``direction = "neutral_surprise"`` (no value, no percentage)
and says so in the notes of the caller.  A print that lands inside the
tolerance is reported as ``inline`` instead of a beat/miss.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

# ---------------------------------------------------------------------------
# Polarity registry
# ---------------------------------------------------------------------------
# "higher_hawkish" -> a higher-than-expected print is bullish/hawkish for USD
# "higher_dovish"  -> a higher-than-expected print is bearish/dovish for USD
# "neutral"        -> no meaningful directional implication
POLARITY_HIGHER_HAWKISH = "higher_hawkish"
POLARITY_HIGHER_DOVISH = "higher_dovish"
POLARITY_NEUTRAL = "neutral"
POLARITY_UNKNOWN = "unknown"

#: Ordered rules - the first matching keyword wins, so specific rules are
#: listed before generic ones (e.g. "core cpi" before "cpi").
POLARITY_RULES: list[tuple[str, str]] = [
    # ---- inflation ------------------------------------------------------
    ("core cpi", POLARITY_HIGHER_HAWKISH),
    ("cpi", POLARITY_HIGHER_HAWKISH),
    ("consumer price index", POLARITY_HIGHER_HAWKISH),
    ("core pce", POLARITY_HIGHER_HAWKISH),
    ("pce price index", POLARITY_HIGHER_HAWKISH),
    ("pce", POLARITY_HIGHER_HAWKISH),
    ("ppi", POLARITY_HIGHER_HAWKISH),
    ("producer price", POLARITY_HIGHER_HAWKISH),
    ("inflation rate", POLARITY_HIGHER_HAWKISH),
    ("cpi y/y", POLARITY_HIGHER_HAWKISH),
    # ---- labour ---------------------------------------------------------
    ("initial jobless claims", POLARITY_HIGHER_DOVISH),
    ("continuing jobless claims", POLARITY_HIGHER_DOVISH),
    ("jobless claims", POLARITY_HIGHER_DOVISH),
    ("claims", POLARITY_HIGHER_DOVISH),
    ("unemployment rate", POLARITY_HIGHER_DOVISH),
    ("unemployment", POLARITY_HIGHER_DOVISH),
    ("nonfarm payroll", POLARITY_HIGHER_HAWKISH),
    ("non farm payroll", POLARITY_HIGHER_HAWKISH),
    ("non-farm payroll", POLARITY_HIGHER_HAWKISH),
    ("payroll", POLARITY_HIGHER_HAWKISH),
    ("average hourly earnings", POLARITY_HIGHER_HAWKISH),
    ("wages", POLARITY_HIGHER_HAWKISH),
    ("labor cost", POLARITY_HIGHER_HAWKISH),
    ("layoffs", POLARITY_HIGHER_DOVISH),
    # ---- growth ---------------------------------------------------------
    ("ism services", POLARITY_HIGHER_HAWKISH),
    ("ism manufacturing", POLARITY_HIGHER_HAWKISH),
    ("ism", POLARITY_HIGHER_HAWKISH),
    ("pmi", POLARITY_HIGHER_HAWKISH),
    ("gdp", POLARITY_HIGHER_HAWKISH),
    ("retail sales", POLARITY_HIGHER_HAWKISH),
    ("industrial production", POLARITY_HIGHER_HAWKISH),
    ("capacity utilization", POLARITY_HIGHER_HAWKISH),
    ("durable goods", POLARITY_HIGHER_HAWKISH),
    ("core capital goods", POLARITY_HIGHER_HAWKISH),
    ("housing starts", POLARITY_HIGHER_HAWKISH),
    ("building permits", POLARITY_HIGHER_HAWKISH),
    ("new home sales", POLARITY_HIGHER_HAWKISH),
    ("existing home sales", POLARITY_HIGHER_HAWKISH),
    # --- Phase-2: household spending / income ---------------------------
    ("consumer spending", POLARITY_HIGHER_HAWKISH),
    ("personal consumption", POLARITY_HIGHER_HAWKISH),
    ("personal spending", POLARITY_HIGHER_HAWKISH),
    ("personal income", POLARITY_HIGHER_HAWKISH),
    # --- Phase-2: sentiment (dovish - higher confidence means more spending
    #     pressure on the Fed, i.e. a softer dollar) ------------------------
    ("consumer confidence", POLARITY_HIGHER_DOVISH),
    ("consumer sentiment", POLARITY_HIGHER_DOVISH),
    ("retail confidence", POLARITY_HIGHER_DOVISH),
    ("business inventories", POLARITY_HIGHER_HAWKISH),
    # ---- policy ---------------------------------------------------------
    ("fed interest rate", POLARITY_HIGHER_HAWKISH),
    ("interest rate decision", POLARITY_HIGHER_HAWKISH),
    ("fed rate", POLARITY_HIGHER_HAWKISH),
    ("discount rate", POLARITY_HIGHER_HAWKISH),
    ("fomc statement", POLARITY_NEUTRAL),
    ("fomc minutes", POLARITY_NEUTRAL),
    ("fomc", POLARITY_NEUTRAL),
    ("fed chair", POLARITY_NEUTRAL),
    ("fed speak", POLARITY_NEUTRAL),
    # ---- mixed / neutral -------------------------------------------------
    ("trade balance", POLARITY_NEUTRAL),
    ("current account", POLARITY_NEUTRAL),
    ("fiscal deficit", POLARITY_NEUTRAL),
    ("treasury", POLARITY_NEUTRAL),
    ("auction", POLARITY_NEUTRAL),
]

#: Runtime polarity overrides - ``keyword -> polarity``.  They take
#: precedence over :data:`POLARITY_RULES` and are installed through
#: :func:`set_polarity_overrides`.
POLARITY_OVERRIDES: dict[str, str] = {}

#: Tolerances used when classifying a surprise as a miss/beat/inline.
RELATIVE_TOLERANCE = 0.02  # 2% of the forecast value
PERCENT_ABSOLUTE_TOLERANCE = 0.03  # 0.03 percentage points for % indicators

DIRECTION_BULLISH = "bullish_usd"
DIRECTION_BEARISH = "bearish_usd"
DIRECTION_INLINE = "inline"
DIRECTION_NEUTRAL = "neutral_surprise"
DIRECTION_PENDING = "pending"

# --- magnitude buckets ------------------------------------------------------
MAGNITUDE_INSIGNIFICANT = "INSIGNIFICANT"
MAGNITUDE_MODERATE = "MODERATE"
MAGNITUDE_LARGE = "LARGE"
MAGNITUDE_EXTREME = "EXTREME"

#: Absolute z-score thresholds (descending) used to bucket the magnitude.
MAGNITUDE_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (2.5, MAGNITUDE_EXTREME),
    (1.5, MAGNITUDE_LARGE),
    (0.5, MAGNITUDE_MODERATE),
)

#: Number of historical surprises that earns a full confidence score.
HISTORY_CONFIDENCE_TARGET = 20

_CLEAN_RE = re.compile(r"[^a-z0-9% ]+")


def canonical_event_name(name: str) -> str:
    """Lower-case, punctuation-free version of an event name."""
    if not name:
        return ""
    text = name.lower().replace("&", " and ")
    text = text.replace("m/m", " mom ").replace("y/y", " yoy ")
    text = text.replace("q/q", " qoq ").replace("q1/q1", " qoq ")
    text = _CLEAN_RE.sub(" ", text)
    return " ".join(text.split())


def set_polarity_overrides(mapping: Mapping[str, str] | None) -> dict[str, str]:
    """Install the module-level :data:`POLARITY_OVERRIDES` mapping.

    The mapping is *replaced* (pass ``None`` or ``{}`` to clear it) and the
    module-level dict is mutated in place so every importer keeps sharing the
    same object.  Keys are lower-cased keywords, values are polarity codes.
    The active mapping is returned.
    """
    POLARITY_OVERRIDES.clear()
    if mapping:
        for keyword, polarity in mapping.items():
            key = str(keyword).strip().lower()
            if key:
                POLARITY_OVERRIDES[key] = str(polarity)
    return POLARITY_OVERRIDES


def polarity_for(
    event_name: str, overrides: Mapping[str, str] | None = None
) -> str:
    """Return the USD polarity of an indicator.

    ``overrides`` defaults to the module-level :data:`POLARITY_OVERRIDES`;
    when it is empty the built-in :data:`POLARITY_RULES` decide, exactly as
    before the upgrade.  Overrides are matched on the canonicalised keyword
    and win over the built-in rules; the longest keyword wins so a specific
    override ("core cpi") beats a generic one ("cpi").
    """
    name = canonical_event_name(event_name)
    if not name:
        return POLARITY_UNKNOWN

    active = POLARITY_OVERRIDES if overrides is None else overrides
    for keyword, polarity in _ordered_overrides(active):
        if keyword in name:
            return polarity

    for keyword, polarity in POLARITY_RULES:
        if keyword in name:
            return polarity
    return POLARITY_UNKNOWN


def _ordered_overrides(overrides: Mapping[str, str]) -> list[tuple[str, str]]:
    """Overrides sorted by descending keyword length (specific first)."""
    items: list[tuple[str, str]] = []
    for keyword, polarity in overrides.items():
        key = str(keyword).strip().lower()
        if key:
            items.append((key, str(polarity)))
    items.sort(key=lambda item: len(item[0]), reverse=True)
    return items


@dataclass
class Surprise:
    """Result of the surprise computation for one event."""

    actual: float | None = None
    forecast: float | None = None
    previous: float | None = None
    value: float | None = None
    pct: float | None = None
    direction: str = DIRECTION_PENDING
    polarity: str = POLARITY_UNKNOWN
    tolerance: float = 0.0
    # --- advanced layer (None when no history was supplied) --------------
    zscore: float | None = None
    percentile: float | None = None
    magnitude: str | None = None
    confidence: float | None = None
    reasoning: str | None = None

    @property
    def is_directional(self) -> bool:
        return self.direction in {DIRECTION_BULLISH, DIRECTION_BEARISH}

    def to_dict(self) -> dict[str, Any]:
        return {
            "actual": self.actual,
            "forecast": self.forecast,
            "previous": self.previous,
            "surprise": self.value,
            "surprise_pct": self.pct,
            "direction": self.direction,
            "polarity": self.polarity,
            "zscore": self.zscore,
            "percentile": self.percentile,
            "magnitude": self.magnitude,
            "confidence": self.confidence,
            "reasoning": self.reasoning,
        }


def _tolerance(forecast: float | None, unit: str | None) -> float:
    tolerance = 0.0
    if forecast is not None:
        tolerance = abs(forecast) * RELATIVE_TOLERANCE
    if unit and unit.strip() == "%":
        tolerance = max(tolerance, PERCENT_ABSOLUTE_TOLERANCE)
    return tolerance


def magnitude_for(zscore: float | None) -> str | None:
    """Bucket an absolute z-score into a magnitude label."""
    if zscore is None:
        return None
    magnitude = abs(float(zscore))
    for threshold, label in MAGNITUDE_THRESHOLDS:
        if magnitude >= threshold:
            return label
    return MAGNITUDE_INSIGNIFICANT


def _stdev(values: Sequence[float]) -> float:
    """Population standard deviation of ``values`` (0.0 for a single value)."""
    if not values:
        return 0.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return math.sqrt(variance)


def compute_surprise(
    actual: float | None,
    forecast: float | None,
    previous: float | None = None,
    event_name: str = "",
    unit: str | None = None,
    history: Sequence[float] | None = None,
) -> Surprise:
    """Compute the surprise metric and the USD bias for a released event.

    ``history`` is optional and holds the previous raw surprise values of the
    same indicator.  When it is supplied the engine adds the z-score, the
    historical percentile, the magnitude label, a confidence score and a
    short reasoning sentence.  Without it the result is identical to the
    pre-upgrade behaviour.
    """
    polarity = polarity_for(event_name)
    tolerance = _tolerance(forecast, unit)

    if actual is None:
        return Surprise(
            actual=actual,
            forecast=forecast,
            previous=previous,
            direction=DIRECTION_PENDING,
            polarity=polarity,
            tolerance=tolerance,
        )

    if forecast is None:
        # No consensus to compare against - the print is reported as a
        # neutral surprise instead of a (meaningless) beat or miss.
        advanced = _advanced_block(
            event_name=event_name,
            value=None,
            unit=unit,
            direction=DIRECTION_NEUTRAL,
            polarity=polarity,
            history=history,
        )
        return Surprise(
            actual=actual,
            forecast=forecast,
            previous=previous,
            direction=DIRECTION_NEUTRAL,
            polarity=polarity,
            tolerance=tolerance,
            **advanced,
        )

    value = actual - forecast
    pct = (value / abs(forecast) * 100.0) if abs(forecast) > 1e-12 else None

    if abs(value) <= tolerance:
        direction = DIRECTION_INLINE
    elif polarity == POLARITY_HIGHER_HAWKISH:
        direction = DIRECTION_BULLISH if value > 0 else DIRECTION_BEARISH
    elif polarity == POLARITY_HIGHER_DOVISH:
        direction = DIRECTION_BEARISH if value > 0 else DIRECTION_BULLISH
    else:
        direction = DIRECTION_NEUTRAL

    zscore, percentile, magnitude, confidence = _history_stats(value, history)
    advanced = _advanced_block(
        event_name=event_name,
        value=value,
        unit=unit,
        direction=direction,
        polarity=polarity,
        history=history,
        zscore=zscore,
        percentile=percentile,
        magnitude=magnitude,
        confidence=confidence,
    )

    return Surprise(
        actual=actual,
        forecast=forecast,
        previous=previous,
        value=value,
        pct=pct,
        direction=direction,
        polarity=polarity,
        tolerance=tolerance,
        **advanced,
    )


def _advanced_block(
    *,
    event_name: str,
    value: float | None,
    unit: str | None,
    direction: str,
    polarity: str,
    history: Sequence[float] | None,
    zscore: float | None = None,
    percentile: float | None = None,
    magnitude: str | None = None,
    confidence: float | None = None,
) -> dict[str, Any]:
    """The optional advanced fields - all ``None`` without a history.

    The advanced layer (z-score, percentile, magnitude, confidence and the
    reasoning sentence) is only engaged when the caller supplies a history of
    at least two usable values, so the pre-upgrade behaviour of
    :func:`compute_surprise` is preserved byte for byte for every existing
    caller.
    """
    if not history or len([v for v in history if v is not None]) < 2:
        return {
            "zscore": None,
            "percentile": None,
            "magnitude": None,
            "confidence": None,
            "reasoning": None,
        }
    return {
        "zscore": zscore,
        "percentile": percentile,
        "magnitude": magnitude,
        "confidence": confidence,
        "reasoning": _reasoning(
            event_name=event_name,
            value=value,
            unit=unit,
            direction=direction,
            polarity=polarity,
            zscore=zscore,
            percentile=percentile,
            magnitude=magnitude,
        ),
    }


def _history_stats(
    value: float, history: Sequence[float] | None
) -> tuple[float | None, float | None, str | None, float | None]:
    """Z-score, percentile, magnitude and confidence of a surprise.

    The z-score divides the raw surprise by the population standard
    deviation of the supplied history; the percentile is the share of the
    history at or below the current surprise (0-100).  All four values are
    ``None`` when no usable history was supplied.
    """
    if not history:
        return None, None, None, None
    sample = [float(v) for v in history if v is not None]
    if len(sample) < 2:
        return None, None, None, None

    stdev = _stdev(sample)
    zscore = (value / stdev) if stdev > 1e-12 else None
    percentile = 100.0 * len([v for v in sample if v <= value]) / len(sample)
    magnitude = magnitude_for(zscore)

    history_confidence = min(1.0, len(sample) / HISTORY_CONFIDENCE_TARGET)
    magnitude_confidence = min(1.0, abs(zscore) / 2.0) if zscore is not None else 0.0
    confidence = 0.6 * history_confidence + 0.4 * magnitude_confidence
    return zscore, percentile, magnitude, round(confidence, 3)


def _reasoning(
    *,
    event_name: str,
    value: float | None,
    unit: str | None,
    direction: str,
    polarity: str,
    zscore: float | None,
    percentile: float | None,
    magnitude: str | None,
) -> str:
    """One-sentence USD interpretation of a print."""
    label = canonical_event_name(event_name) or "the print"
    if value is None:
        return (
            f"{label} printed without a consensus forecast - reported as a neutral "
            "surprise because there is no forecast to beat or miss."
        )

    size = f"{abs(value):.2f}"
    if unit and unit.strip() == "%":
        size = f"{abs(value):.2f}pp"
    move = "beat" if value > 0 else "missed" if value < 0 else "matched"

    if direction == DIRECTION_INLINE:
        read = "too small to read directionally"
    elif direction == DIRECTION_BULLISH:
        read = "supports the USD"
    elif direction == DIRECTION_BEARISH:
        read = "weighs on the USD"
    else:
        read = "no directional USD read"

    parts = [f"{label} {move} the forecast by {size}"]
    if zscore is not None:
        parts.append(f"z {zscore:+.2f}")
    if percentile is not None:
        parts.append(f"{percentile:.0f}th percentile")
    if magnitude:
        parts.append(magnitude.lower())
    parts.append(read)
    return " - ".join(parts) + "."
