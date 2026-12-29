"""Cross-asset intelligence.

Reads the hub's market-proxy layer and the macro layer side by side and
reports *relationships* between them:

* USD vs Treasury yields
* DXY vs the interest-rate differential
* gold vs the real interest rate
* USD vs inflation expectations (``T10YIE``)
* USD vs monetary-policy expectations (``DFF`` / ``FEDFUNDS`` vs ``DFII10``)
* the yield-curve regime (``T10Y2Y``)
* cross-asset coherence between the USD proxies themselves
* macro fundamentals vs the market price (the USD regime score vs the DXY)

Rules that the module never breaks
-----------------------------------
1. **Every statement cites its observation.**  Each signal carries an
   ``evidence`` mapping with the ``proxy_for`` / ``series_id``, the ``value``,
   the ``as_of`` / ``obs_date`` and the ``source`` the number came from.
2. **Stale data is never presented as real time.**  ``age_days`` is computed
   from ``as_of``; a feed older than :data:`STALE_AFTER_DAYS` (3) days is
   flagged in ``missing_feeds`` and in ``notes`` with its last observation.
3. **Missing inputs are reported, never ignored.**  A relationship whose
   inputs are absent is still emitted, with ``status = "NEUTRAL"`` and a
   detail that names the gap.
4. **A divergence is an observation, not a causal claim.**  The wording of
   every divergence says so explicitly.

The fundamentals side is produced by :func:`analytics.usd_regime.compute_regime`
- this module never recomputes the regime score itself.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from analytics.usd_regime import compute_regime
from config import Settings, get_settings
from db.database import Database

LOGGER = logging.getLogger(__name__)

#: A market feed older than this many days is flagged as stale.
STALE_AFTER_DAYS = 3

#: Absolute daily move (in %) below which a price counts as flat.
FLAT_CHANGE_PCT = 0.05

#: Absolute curve slope (in bp) below which the curve counts as flat.
CURVE_FLAT_BP = 25.0

#: Market proxies the module always expects to find.
REQUIRED_PROXIES: tuple[str, ...] = ("DXY", "UUP", "EURUSD", "UST2Y", "UST10Y")

#: Proxies used by a single relationship - reported as missing when absent.
OPTIONAL_PROXIES: tuple[str, ...] = ("XAUUSD",)

STATUS_CONFIRMING = "CONFIRMING"
STATUS_DIVERGENT = "DIVERGENT"
STATUS_NEUTRAL = "NEUTRAL"

#: Wording used for every divergence entry.
DIVERGENCE_CAVEAT = (
    "Divergence observed between the stored readings. This is an observation of "
    "the data, not a causal claim about why the price moved."
)


@dataclass
class CrossAssetSignal:
    """One relationship between two (or more) stored observations."""

    key: str
    label: str
    relationship: str
    status: str
    detail: str
    evidence: dict
    strength: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "relationship": self.relationship,
            "status": self.status,
            "detail": self.detail,
            "evidence": self.evidence,
            "strength": round(self.strength, 3),
        }


@dataclass
class CrossAssetReport:
    """The full cross-asset assessment."""

    generated_at: str
    market_snapshot: list[dict] = field(default_factory=list)
    signals: list[CrossAssetSignal] = field(default_factory=list)
    divergences: list[dict] = field(default_factory=list)
    missing_feeds: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "market_snapshot": self.market_snapshot,
            "signals": [s.to_dict() for s in self.signals],
            "divergences": self.divergences,
            "missing_feeds": self.missing_feeds,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _direction(change: float | None, flat: float = FLAT_CHANGE_PCT) -> int:
    """+1 (up), -1 (down) or 0 (flat / unknown)."""
    if change is None:
        return 0
    value = float(change)
    if value > flat:
        return 1
    if value < -flat:
        return -1
    return 0


def _fmt_pct(change: float | None) -> str:
    """Format a percentage change - a missing value is reported as ``n/a``."""
    if change is None:
        return "n/a"
    return f"{float(change):+.2f}%"


def _strength_from_pct(*moves: float | None) -> float:
    """0-1 strength from a set of percentage moves (1 % move = full strength)."""
    values = [abs(float(m)) for m in moves if m is not None]
    if not values:
        return 0.0
    return max(0.0, min(1.0, max(values) / 1.0))


def _strength_from_bp(*moves: float | None) -> float:
    """0-1 strength from a set of basis-point moves (50 bp = full strength)."""
    values = [abs(float(m)) for m in moves if m is not None]
    if not values:
        return 0.0
    return max(0.0, min(1.0, max(values) / 50.0))


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
class CrossAssetAnalyzer:
    """Builds the cross-asset report from the hub database."""

    def __init__(self, db: Database, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.notes: list[str] = []
        self.missing_feeds: list[dict] = []
        self._flagged_series: set[str] = set()
        self.quotes: dict[str, dict[str, Any]] = {}
        self.now = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    def build_report(self) -> CrossAssetReport:
        self.notes = []
        self.missing_feeds = []
        snapshot = self._market_snapshot()
        self.quotes = {row["proxy_for"]: row for row in snapshot}

        signals: list[CrossAssetSignal] = []
        fundamentals = self._fundamentals()
        signals.append(self._usd_vs_treasury_yields())
        signals.append(self._dxy_vs_rate_differential())
        signals.append(self._gold_vs_real_rates())
        signals.append(self._usd_vs_inflation_expectations())
        signals.append(self._usd_vs_policy_expectations())
        signals.append(self._yield_curve_regime())
        signals.append(self._usd_proxy_coherence())
        signals.append(self._fundamentals_vs_price(fundamentals))

        divergences = [
            self._divergence(signal, fundamentals)
            for signal in signals
            if signal.status == STATUS_DIVERGENT
        ]

        report = CrossAssetReport(
            generated_at=(
                self.now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            ),
            market_snapshot=snapshot,
            signals=signals,
            divergences=divergences,
            missing_feeds=self.missing_feeds,
            notes=self.notes,
        )
        return report

    # ------------------------------------------------------------------
    # Data access
    # ------------------------------------------------------------------
    def _market_snapshot(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for quote in self.db.market_quotes():
            proxy_for = quote.get("proxy_for") or quote.get("symbol")
            as_of = quote.get("as_of")
            stamp = _parse_iso(as_of)
            age_days = None
            if stamp is not None:
                age_days = max(0.0, (self.now - stamp).total_seconds() / 86400.0)
            rows.append(
                {
                    "proxy_for": proxy_for,
                    "symbol": quote.get("symbol"),
                    "value": quote.get("value"),
                    "prev_close": quote.get("prev_close"),
                    "change": quote.get("change"),
                    "change_pct": quote.get("change_pct"),
                    "as_of": as_of,
                    "source": quote.get("source"),
                    "age_days": round(age_days, 2) if age_days is not None else None,
                }
            )
        rows.sort(key=lambda row: str(row.get("proxy_for") or ""))
        self._audit_feeds(rows)
        return rows

    def _audit_feeds(self, snapshot: Sequence[dict[str, Any]]) -> None:
        """Flag absent and stale feeds - nothing is silently ignored."""
        present = {row["proxy_for"]: row for row in snapshot}
        expected = list(REQUIRED_PROXIES) + list(OPTIONAL_PROXIES)

        for proxy_for in expected:
            row = present.get(proxy_for)
            if row is None:
                reason = "no quote stored in market_quotes"
                if proxy_for in OPTIONAL_PROXIES:
                    reason += " (used by a cross-asset relationship)"
                self.missing_feeds.append(
                    {
                        "proxy_for": proxy_for,
                        "reason": reason,
                        "last_observation": None,
                    }
                )
                self.notes.append(f"{proxy_for}: {reason} - the relationship using it is not evaluated.")
                continue

            age_days = row.get("age_days")
            if age_days is not None and age_days > STALE_AFTER_DAYS:
                reason = (
                    f"stale - last observation {row.get('as_of')} "
                    f"({age_days:.1f} days old, limit {STALE_AFTER_DAYS} days)"
                )
                self.missing_feeds.append(
                    {
                        "proxy_for": proxy_for,
                        "reason": reason,
                        "last_observation": row.get("as_of"),
                    }
                )
                self.notes.append(
                    f"{proxy_for}: stale feed - last observation {row.get('as_of')} "
                    f"({age_days:.1f} days old), source {row.get('source')}. "
                    "It is not treated as a real-time price."
                )

    def _quote(self, proxy_for: str) -> dict[str, Any] | None:
        return self.quotes.get(proxy_for)

    def _quote_evidence(self, proxy_for: str) -> dict[str, Any] | None:
        row = self._quote(proxy_for)
        if row is None or row.get("value") is None:
            return None
        return {
            "proxy_for": row.get("proxy_for"),
            "symbol": row.get("symbol"),
            "value": row.get("value"),
            "change_pct": row.get("change_pct"),
            "as_of": row.get("as_of"),
            "source": row.get("source"),
            "age_days": row.get("age_days"),
        }

    def _series(self, series_id: str, periods: int = 21) -> dict[str, Any] | None:
        """Latest observation of a FRED series plus its change over ``periods``.

        Returns ``None`` when the series is not in the database at all.
        """
        try:
            history = self.db.macro_history(series_id)
        except Exception:  # pragma: no cover - defensive only
            return None
        history = [row for row in history if row.get("value") is not None]
        if not history:
            if series_id not in self._flagged_series:
                self._flagged_series.add(series_id)
                self.missing_feeds.append(
                    {
                        "proxy_for": series_id,
                        "reason": f"no observations for the FRED series {series_id}",
                        "last_observation": None,
                    }
                )
            return None
        latest = history[-1]
        index = max(0, len(history) - 1 - periods)
        base = history[index]
        try:
            change = float(latest["value"]) - float(base["value"])
        except (TypeError, ValueError):
            change = None
        return {
            "series_id": series_id,
            "value": float(latest["value"]),
            "change": change,
            "obs_date": latest.get("obs_date"),
            "base_obs_date": base.get("obs_date"),
            "source": latest.get("source") or "fred",
        }

    # ------------------------------------------------------------------
    # Relationships
    # ------------------------------------------------------------------
    def _usd_vs_treasury_yields(self) -> CrossAssetSignal:
        key = "usd_vs_treasury_yields"
        label = "USD vs Treasury yields"
        relationship = (
            "A stronger USD has historically accompanied higher US Treasury yields; "
            "the two move in opposite directions when they diverge."
        )
        dxy = self._quote_evidence("DXY")
        two = self._quote_evidence("UST2Y")
        ten = self._quote_evidence("UST10Y")

        evidence = {"DXY": dxy, "UST2Y": two, "UST10Y": ten}
        if dxy is None or (two is None and ten is None):
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=(
                    "Not evaluated - no DXY quote"
                    f"{' and no Treasury yield quote' if two is None and ten is None else ''} "
                    "is stored."
                ),
                evidence=evidence,
                strength=0.0,
            )

        dxy_dir = _direction(dxy.get("change_pct"))
        yield_moves = [
            row.get("change_pct")
            for row in (two, ten)
            if row is not None and row.get("change_pct") is not None
        ]
        # Net move across the curve - the two legs can offset each other.
        net_yield_move = sum(yield_moves) if yield_moves else None
        yield_dir = _direction(net_yield_move)
        strength = _strength_from_pct(dxy.get("change_pct"), *yield_moves)

        if dxy_dir == 0 or yield_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"DXY {_fmt_pct(dxy.get('change_pct'))} (as of {dxy.get('as_of')}) and "
                "the Treasury quotes are flat or unavailable - no directional read."
            )
        elif dxy_dir == yield_dir:
            status = STATUS_CONFIRMING
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (value {dxy.get('value')}, as of "
                f"{dxy.get('as_of')}, source {dxy.get('source')}) moves with the "
                "Treasury quotes - the relationship is confirmed by the stored prices."
            )
        else:
            status = STATUS_DIVERGENT
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (value {dxy.get('value')}, as of "
                f"{dxy.get('as_of')}, source {dxy.get('source')}) moves against the "
                "Treasury quotes - the stored readings diverge."
            )
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    def _dxy_vs_rate_differential(self) -> CrossAssetSignal:
        key = "dxy_vs_rate_differential"
        label = "DXY vs interest-rate differential"
        relationship = (
            "A widening 10Y-2Y differential (more term premium in US rates) has "
            "historically coincided with a firmer dollar."
        )
        dxy = self._quote_evidence("DXY")
        two = self._quote("UST2Y")
        ten = self._quote("UST10Y")
        evidence = {"DXY": dxy, "UST2Y": two, "UST10Y": ten}

        if dxy is None or two is None or ten is None:
            missing = []
            if dxy is None:
                missing.append("DXY")
            if two is None:
                missing.append("UST2Y")
            if ten is None:
                missing.append("UST10Y")
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=(
                    "Not evaluated - missing market proxy/proxies: "
                    f"{', '.join(missing)}."
                ),
                evidence=evidence,
                strength=0.0,
            )

        try:
            now_spread = float(ten["value"]) - float(two["value"])
            prev_spread = (
                float(ten["prev_close"]) - float(two["prev_close"])
                if ten.get("prev_close") is not None and two.get("prev_close") is not None
                else now_spread
            )
        except (TypeError, ValueError):
            now_spread = prev_spread = 0.0
        delta_bp = (now_spread - prev_spread) * 100.0

        dxy_dir = _direction(dxy.get("change_pct"))
        curve_dir = _direction(delta_bp, flat=CURVE_FLAT_BP)
        strength = _strength_from_pct(dxy.get("change_pct")) * 0.5 + _strength_from_bp(delta_bp) * 0.5

        if dxy_dir == 0 or curve_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"DXY {_fmt_pct(dxy.get('change_pct'))} and the 10Y-2Y differential "
                f"moved {delta_bp:+.0f}bp - no directional read from the stored quotes."
            )
        elif dxy_dir == curve_dir:
            status = STATUS_CONFIRMING
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')}) and the "
                f"10Y-2Y differential ({now_spread * 100:+.0f}bp, {delta_bp:+.0f}bp on the "
                "day) move in the same direction."
            )
        else:
            status = STATUS_DIVERGENT
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')}) and the "
                f"10Y-2Y differential ({now_spread * 100:+.0f}bp, {delta_bp:+.0f}bp on the "
                "day) move in opposite directions."
            )
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    def _gold_vs_real_rates(self) -> CrossAssetSignal:
        key = "gold_vs_real_rates"
        label = "Gold vs real interest rate"
        relationship = (
            "Gold carries no coupon, so a higher real interest rate has historically "
            "weighed on it; gold rising while real rates rise is a divergence."
        )
        gold = self._quote_evidence("XAUUSD")
        real = self._series("DFII10", periods=21)
        evidence = {"XAUUSD": gold, "DFII10": real}

        if gold is None or real is None:
            missing = []
            if gold is None:
                missing.append("XAUUSD")
            if real is None:
                missing.append("DFII10")
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=f"Not evaluated - missing input(s): {', '.join(missing)}.",
                evidence=evidence,
                strength=0.0,
            )

        gold_dir = _direction(gold.get("change_pct"))
        real_bp = (real.get("change") or 0.0) * 100.0
        real_dir = _direction(real_bp, flat=CURVE_FLAT_BP)
        strength = _strength_from_pct(gold.get("change_pct")) * 0.5 + _strength_from_bp(real_bp) * 0.5

        if gold_dir == 0 or real_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"Gold {_fmt_pct(gold.get('change_pct'))} and the 10Y real yield "
                f"{real_bp:+.0f}bp since {real.get('base_obs_date')} - no directional read."
            )
        elif gold_dir == -real_dir:
            status = STATUS_CONFIRMING
            detail = (
                f"Gold {gold.get('change_pct'):+.2f}% (value {gold.get('value')}, as of "
                f"{gold.get('as_of')}, source {gold.get('source')}) moved against the 10Y "
                f"real yield ({real.get('value'):.2f}%, {real_bp:+.0f}bp since "
                f"{real.get('base_obs_date')}) - the stored readings are consistent."
            )
        else:
            status = STATUS_DIVERGENT
            detail = (
                f"Gold {gold.get('change_pct'):+.2f}% (value {gold.get('value')}, as of "
                f"{gold.get('as_of')}, source {gold.get('source')}) moved with the 10Y "
                f"real yield ({real.get('value'):.2f}%, {real_bp:+.0f}bp since "
                f"{real.get('base_obs_date')}) - the stored readings diverge."
            )
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    def _usd_vs_inflation_expectations(self) -> CrossAssetSignal:
        key = "usd_vs_inflation_expectations"
        label = "USD vs inflation expectations"
        relationship = (
            "USD strength has historically coincided with lower inflation "
            "expectations (T10YIE) because a firmer dollar tightens the policy stance."
        )
        dxy = self._quote_evidence("DXY")
        breakeven = self._series("T10YIE", periods=21)
        evidence = {"DXY": dxy, "T10YIE": breakeven}

        if dxy is None or breakeven is None:
            missing = []
            if dxy is None:
                missing.append("DXY")
            if breakeven is None:
                missing.append("T10YIE")
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=f"Not evaluated - missing input(s): {', '.join(missing)}.",
                evidence=evidence,
                strength=0.0,
            )

        dxy_dir = _direction(dxy.get("change_pct"))
        be_bp = (breakeven.get("change") or 0.0) * 100.0
        be_dir = _direction(be_bp, flat=CURVE_FLAT_BP)
        strength = _strength_from_pct(dxy.get("change_pct")) * 0.5 + _strength_from_bp(be_bp) * 0.5

        if dxy_dir == 0 or be_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"DXY {_fmt_pct(dxy.get('change_pct'))} and 10Y breakevens "
                f"{be_bp:+.0f}bp since {breakeven.get('base_obs_date')} - no directional read."
            )
        elif dxy_dir == -be_dir:
            status = STATUS_CONFIRMING
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')}) moved "
                f"against 10Y breakevens ({breakeven.get('value'):.2f}%, {be_bp:+.0f}bp "
                f"since {breakeven.get('base_obs_date')}) - the stored readings are consistent."
            )
        else:
            status = STATUS_DIVERGENT
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')}) moved with "
                f"10Y breakevens ({breakeven.get('value'):.2f}%, {be_bp:+.0f}bp since "
                f"{breakeven.get('base_obs_date')}) - the stored readings diverge."
            )
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    def _usd_vs_policy_expectations(self) -> CrossAssetSignal:
        key = "usd_vs_policy_expectations"
        label = "USD vs monetary-policy expectations"
        relationship = (
            "A higher policy rate (DFF / FEDFUNDS) and a higher real rate (DFII10) "
            "have historically supported the dollar."
        )
        dxy = self._quote_evidence("DXY")
        policy = self._series("DFF", periods=21) or self._series("FEDFUNDS", periods=1)
        real = self._series("DFII10", periods=21)
        evidence = {"DXY": dxy, "policy_rate": policy, "DFII10": real}

        if dxy is None or policy is None:
            missing = []
            if dxy is None:
                missing.append("DXY")
            if policy is None:
                missing.append("DFF/FEDFUNDS")
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=f"Not evaluated - missing input(s): {', '.join(missing)}.",
                evidence=evidence,
                strength=0.0,
            )

        dxy_dir = _direction(dxy.get("change_pct"))
        policy_bp = (policy.get("change") or 0.0) * 100.0
        policy_dir = _direction(policy_bp, flat=CURVE_FLAT_BP)
        real_bp = (real.get("change") or 0.0) * 100.0 if real else None
        strength = _strength_from_pct(dxy.get("change_pct")) * 0.5 + _strength_from_bp(policy_bp) * 0.5

        real_text = (
            f", 10Y real yield {real.get('value'):.2f}% ({real_bp:+.0f}bp)"
            if real
            else ""
        )
        if dxy_dir == 0 or policy_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"DXY {_fmt_pct(dxy.get('change_pct'))} and the policy rate "
                f"({policy.get('value'):.2f}%, {policy_bp:+.0f}bp since "
                f"{policy.get('base_obs_date')}) are flat or unavailable - no directional read."
            )
        elif dxy_dir == policy_dir:
            status = STATUS_CONFIRMING
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')}) moved with "
                f"the policy rate ({policy.get('value'):.2f}%, {policy_bp:+.0f}bp since "
                f"{policy.get('base_obs_date')}){real_text} - the stored readings are consistent."
            )
        else:
            status = STATUS_DIVERGENT
            detail = (
                f"DXY {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')}) moved against "
                f"the policy rate ({policy.get('value'):.2f}%, {policy_bp:+.0f}bp since "
                f"{policy.get('base_obs_date')}){real_text} - the stored readings diverge."
            )
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    def _yield_curve_regime(self) -> CrossAssetSignal:
        key = "yield_curve_regime"
        label = "Yield-curve regime"
        relationship = (
            "An inverted 10Y-2Y curve (T10Y2Y) has historically marked a "
            "tightening / growth-scare regime; a positive slope has marked a "
            "growth-supportive regime."
        )
        spread = self._series("T10Y2Y", periods=21)
        evidence = {"T10Y2Y": spread}
        if spread is None:
            two = self._series("DGS2", periods=21)
            ten = self._series("DGS10", periods=21)
            evidence = {"T10Y2Y": None, "DGS2": two, "DGS10": ten}
            if two is None or ten is None:
                return CrossAssetSignal(
                    key=key,
                    label=label,
                    relationship=relationship,
                    status=STATUS_NEUTRAL,
                    detail="Not evaluated - no T10Y2Y, DGS2 or DGS10 observations are stored.",
                    evidence=evidence,
                    strength=0.0,
                )
            try:
                value = float(ten["value"]) - float(two["value"])
            except (TypeError, ValueError):
                value = 0.0
            source = "DGS10 - DGS2"
        else:
            value = float(spread["value"])
            source = "T10Y2Y"

        spread_bp = value * 100.0
        dxy = self._quote_evidence("DXY")
        dxy_dir = _direction(dxy.get("change_pct")) if dxy else 0

        if spread_bp < 0:
            regime = "INVERTED"
        elif abs(spread_bp) <= CURVE_FLAT_BP:
            regime = "FLAT"
        else:
            regime = "POSITIVE"

        if regime == "FLAT" or dxy_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"The curve is {regime.lower()} ({spread_bp:+.0f}bp, source {source}) - "
                "no directional read against the dollar."
            )
        else:
            expected = -1 if regime == "INVERTED" else 1
            if dxy_dir == expected:
                status = STATUS_CONFIRMING
            else:
                status = STATUS_DIVERGENT
            detail = (
                f"The curve is {regime.lower()} ({spread_bp:+.0f}bp, source {source}) while "
                f"DXY is {dxy.get('change_pct'):+.2f}% (as of {dxy.get('as_of')})."
            )
        evidence["spread_bp"] = round(spread_bp, 1)
        evidence["regime"] = regime
        evidence["source_series"] = source
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=_strength_from_bp(spread_bp),
        )

    def _usd_proxy_coherence(self) -> CrossAssetSignal:
        key = "usd_proxy_coherence"
        label = "USD proxy coherence"
        relationship = (
            "DXY and UUP are both USD-positive while EURUSD is USD-negative; the "
            "proxies should not contradict each other."
        )
        dxy = self._quote_evidence("DXY")
        uup = self._quote_evidence("UUP")
        eurusd = self._quote_evidence("EURUSD")
        evidence = {"DXY": dxy, "UUP": uup, "EURUSD": eurusd}

        available = [row for row in (dxy, uup, eurusd) if row is not None]
        if len(available) < 2:
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=(
                    "Not evaluated - fewer than two USD proxies are stored ("
                    f"available: {', '.join(str(row['proxy_for']) for row in available) or 'none'})."
                ),
                evidence=evidence,
                strength=0.0,
            )

        dxy_dir = _direction(dxy.get("change_pct")) if dxy else 0
        uup_dir = _direction(uup.get("change_pct")) if uup else 0
        eur_dir = _direction(eurusd.get("change_pct")) if eurusd else 0

        conflicts: list[str] = []
        if dxy_dir and uup_dir and dxy_dir != uup_dir:
            conflicts.append("DXY and UUP move in opposite directions")
        if dxy_dir and eur_dir and dxy_dir == eur_dir:
            conflicts.append("DXY and EURUSD move in the same direction")
        if uup_dir and eur_dir and uup_dir == eur_dir:
            conflicts.append("UUP and EURUSD move in the same direction")

        moves = [
            row.get("change_pct")
            for row in available
            if row.get("change_pct") is not None
        ]
        strength = _strength_from_pct(*moves)

        cited = ", ".join(
            f"{row['proxy_for']} {_fmt_pct(row.get('change_pct'))} (value {row.get('value')}, "
            f"as of {row.get('as_of')}, source {row.get('source')})"
            for row in available
        )
        if conflicts:
            status = STATUS_DIVERGENT
            detail = f"The USD proxies contradict each other: {'; '.join(conflicts)}. {cited}."
        elif any((dxy_dir, uup_dir, eur_dir)):
            status = STATUS_CONFIRMING
            detail = f"The USD proxies are coherent. {cited}."
        else:
            status = STATUS_NEUTRAL
            detail = f"The USD proxies are flat - no directional read. {cited}."
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    def _fundamentals(self) -> dict[str, Any] | None:
        """The macro side of the comparison - the USD regime score."""
        try:
            report = compute_regime(self.db, self.settings)
        except Exception as exc:  # pragma: no cover - defensive only
            LOGGER.debug("regime computation failed: %s", exc)
            return None
        return {
            "regime_score": round(float(report.regime_score), 1),
            "regime_label": report.regime_label,
            "composite": round(float(report.composite), 1),
            "confidence": round(float(report.confidence), 3),
            "coverage": round(float(report.coverage), 2),
            "insufficient_data": bool(report.insufficient_data),
            "generated_at": report.generated_at,
            "source": "analytics.usd_regime.compute_regime",
        }

    def _fundamentals_vs_price(self, fundamentals: dict[str, Any] | None) -> CrossAssetSignal:
        key = "fundamentals_vs_price"
        label = "Macro fundamentals vs USD price"
        relationship = (
            "The macro regime score (fundamentals) and the DXY move (price) are two "
            "independent readings of the dollar; when they point in opposite "
            "directions the market and the fundamentals diverge."
        )
        dxy = self._quote_evidence("DXY")
        evidence = {"DXY": dxy, "fundamentals": fundamentals}

        if dxy is None or fundamentals is None:
            missing = []
            if dxy is None:
                missing.append("DXY")
            if fundamentals is None:
                missing.append("the USD regime score")
            return CrossAssetSignal(
                key=key,
                label=label,
                relationship=relationship,
                status=STATUS_NEUTRAL,
                detail=f"Not evaluated - missing input(s): {', '.join(missing)}.",
                evidence=evidence,
                strength=0.0,
            )

        if fundamentals["insufficient_data"]:
            self.notes.append(
                "The fundamentals side of the USD vs price comparison rests on thin "
                f"coverage ({fundamentals['coverage']:.0%}) - the comparison is provisional."
            )

        regime_score = float(fundamentals["regime_score"])
        dxy_dir = _direction(dxy.get("change_pct"))
        regime_dir = _direction(regime_score, flat=10.0)

        strength = _strength_from_pct(dxy.get("change_pct")) * 0.5 + min(
            1.0, abs(regime_score) / 100.0
        ) * 0.5

        if regime_dir == 0 or dxy_dir == 0:
            status = STATUS_NEUTRAL
            detail = (
                f"Regime {fundamentals['regime_label']} (score {regime_score:+.1f}, "
                f"confidence {fundamentals['confidence']:.2f}) and DXY "
                f"{_fmt_pct(dxy.get('change_pct'))} - no directional read."
            )
        elif regime_dir == dxy_dir:
            status = STATUS_CONFIRMING
            detail = (
                f"Regime {fundamentals['regime_label']} (score {regime_score:+.1f}, "
                f"confidence {fundamentals['confidence']:.2f}) and DXY "
                f"{dxy.get('change_pct'):+.2f}% (value {dxy.get('value')}, as of "
                f"{dxy.get('as_of')}, source {dxy.get('source')}) point the same way."
            )
        else:
            status = STATUS_DIVERGENT
            detail = (
                f"Regime {fundamentals['regime_label']} (score {regime_score:+.1f}, "
                f"confidence {fundamentals['confidence']:.2f}) and DXY "
                f"{dxy.get('change_pct'):+.2f}% (value {dxy.get('value')}, as of "
                f"{dxy.get('as_of')}, source {dxy.get('source')}) point in opposite "
                "directions."
            )
        return CrossAssetSignal(
            key=key,
            label=label,
            relationship=relationship,
            status=status,
            detail=detail,
            evidence=evidence,
            strength=strength,
        )

    # ------------------------------------------------------------------
    def _divergence(
        self, signal: CrossAssetSignal, fundamentals: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Turn a divergent signal into a divergence entry."""
        market_parts: list[str] = []
        for key, row in signal.evidence.items():
            if not isinstance(row, dict):
                continue
            if "proxy_for" in row:
                market_parts.append(
                    f"{row.get('proxy_for')} {_fmt_pct(row.get('change_pct'))} "
                    f"(value {row.get('value')}, as of {row.get('as_of')}, "
                    f"source {row.get('source')})"
                )
            elif "series_id" in row:
                market_parts.append(
                    f"{row.get('series_id')} {row.get('value')} "
                    f"(obs {row.get('obs_date')}, source {row.get('source')})"
                )
        fundamentals_text = (
            f"USD regime {fundamentals.get('regime_label')} "
            f"(score {fundamentals.get('regime_score')}, confidence "
            f"{fundamentals.get('confidence')})"
            if fundamentals
            else "no macro fundamentals available"
        )
        return {
            "title": signal.label,
            "detail": signal.detail,
            "fundamentals": fundamentals_text,
            "market": "; ".join(market_parts) or "no market observation",
            "interpretation": DIVERGENCE_CAVEAT,
        }


def analyze_cross_asset(db: Database, settings: Settings | None = None) -> CrossAssetReport:
    """Build the cross-asset report from the hub database."""
    return CrossAssetAnalyzer(db, settings).build_report()
