"""The terminal's JSON API.

Every payload is assembled by the same analytics modules that build the
printed decision terminal, so the live application and the printable document
can never tell different stories.  This module only *shapes* what the engine
already produced - it computes no reading of its own.

The shapes are deliberately small and flat:

* ``/api/summary`` - the decision strip: the health reading, the USD regime,
  the scarcity verdict, the narrative and the ranked risks.
* ``/api/dimensions`` - the eight dimensions with their evidence, their
  citations and the framework each was judged against.
* ``/api/history`` - the recomputed history: the health score and the eight
  dimension scores over the selected window.
* ``/api/charts/<key>`` - one chart as a Plotly figure, rendered in the
  browser by the same engine that prints it.
* ``/api/calendar`` - the release calendar.
* ``/api/data-health`` - the state of the stored evidence.
* ``/api/continuity`` - the continuity record: what the hub delivered, what
  it missed, and where the refreshes stopped.
* ``/api/annual-regime`` - the 2018-2026 annual panel: the growth
  decomposition, the regime of each year and the fitted transmission to the
  dollar and to gold.
* ``/api/reference`` - the reference library: the textbooks, the frameworks
  and the discipline the readings are judged by.
* ``/api/decision/pdf`` - the printable decision terminal itself.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from analytics import charts
from analytics.continuity import continuity as continuity_record
from analytics.data_quality import assess_data_quality
from analytics.decision_report import build_decision_terminal, render_decision_pdf
from analytics.economic_condition import analyze_economy, report_score
from analytics.frameworks import get_library, indicator_coverage
from analytics.history import describe, health_score_series
from analytics.usd_regime import compute_regime
from analytics.usd_scarcity import compute_scarcity
from config import FRED_LABELS, FRED_UNITS, Settings, get_settings
from db.database import Database

LOGGER = logging.getLogger(__name__)

#: The horizons the terminal offers, as the charts offer them.
HORIZONS = ("3M", "6M", "1Y", "3Y", "5Y", "MAX")


#: The source labels that mean "this number is simulated, not observed".
#:
#: A fallback row carries the name of the bundle it came from, so the reader
#: can tell an observed value from a stored example of one.
FALLBACK_MARKERS = ("fixture", "offline", "simulat", "sample", "demo")


def _is_fallback(label: str) -> bool:
    """Whether a source label marks simulated rather than observed data."""
    text = str(label or "").lower()
    return any(marker in text for marker in FALLBACK_MARKERS)


def _provenance(provenance: dict[str, Any], key: str) -> dict[str, Any]:
    """How many rows of one source are observed and how many are fallback."""
    counts = provenance.get(key) or {}
    observed = 0
    fallback = 0
    for label, number in counts.items():
        if _is_fallback(label):
            fallback += int(number)
        else:
            observed += int(number)
    return {
        "observed": observed,
        "fallback": fallback,
        "labels": {str(label): int(number) for label, number in counts.items()},
    }


def _market_detail(market: dict[str, Any]) -> str:
    """What the market line says about the market.

    The data the readings use is as of the latest daily close.  The quotes
    carry their own trade stamps, and one of them can be older than the close
    - Yahoo reports the last *trade* of a futures contract, which is not
    always the last bar it draws.  That is stated rather than hidden.
    """
    quotes = market.get("quotes") or []
    detail = (
        f"latest close {market.get('newest_close') or '—'}; {len(quotes)} quotes"
    )
    oldest = market.get("oldest_quote_as_of") or ""
    if oldest and oldest[:10] < str(market.get("newest_close") or "")[:10]:
        detail += f"; oldest quote stamp {oldest}"
    return detail


# ---------------------------------------------------------------------------
# The freshness evidence
# ---------------------------------------------------------------------------
def freshness(db: Database, settings: Settings) -> dict[str, Any]:
    """How current the evidence is - the answer to "is this still true?".

    The terminal has to let the reader check the data rather than trust the
    screen, so every reading carries the stamp of the source it came from:
    when the macro series were last pulled, when the market was last quoted,
    when the calendar was last polled, and how old the newest observation in
    each of them is.

    The fingerprint is the change signal: it moves when the *stored evidence*
    changes - a new print, a revision, a new close, a new calendar event -
    and not when a sync merely re-reads what was already there.
    """
    data = db.freshness()
    macro = data.get("macro") or {}
    market = data.get("market") or {}
    calendar = data.get("calendar") or {}
    provenance = data.get("provenance") or {}
    macro_provenance = _provenance(provenance, "macro")
    market_provenance = _provenance(provenance, "market")
    calendar_provenance = _provenance(provenance, "calendar")
    return {
        "checked_at": data.get("checked_at") or "",
        "fingerprint": data.get("fingerprint") or "",
        "unfinished_runs": int(data.get("unfinished_runs") or 0),
        "sources": [
            {
                "key": "macro",
                "label": "FRED macro series",
                "short": "FRED",
                "refreshed_at": macro.get("last_run") or "",
                "status": macro.get("last_run_status") or "",
                "as_of": macro.get("newest_observation") or "",
                "detail": (
                    f"{macro.get('observations') or 0} observations "
                    f"across {macro.get('series') or 0} series"
                ),
                "provenance": macro_provenance,
            },
            {
                "key": "market",
                "label": "Market proxies (DXY, gold)",
                "short": "Market",
                "refreshed_at": market.get("last_run") or "",
                "status": market.get("last_run_status") or "",
                "as_of": market.get("newest_close") or "",
                "detail": _market_detail(market),
                "provenance": market_provenance,
            },
            {
                "key": "calendar",
                "label": "Release calendar",
                "short": "Calendar",
                "refreshed_at": calendar.get("last_run") or "",
                "status": calendar.get("last_run_status") or "",
                "as_of": calendar.get("last_run") or "",
                "detail": (
                    f"{calendar.get('upcoming') or 0} of "
                    f"{calendar.get('events') or 0} events still to come"
                ),
                "provenance": calendar_provenance,
            },
        ],
        "macro": macro,
        "market": market,
        "calendar": calendar,
    }


# ---------------------------------------------------------------------------
# The continuity record
# ---------------------------------------------------------------------------
def continuity(db: Database, settings: Settings) -> dict[str, Any]:
    """What the hub delivered, what it missed, and where the refreshes stopped.

    The record is read from the delivery log and the refresh record - the
    same evidence the rest of the terminal is built on.  It never estimates:
    a slot counts as delivered when the log holds it, and as missed when the
    log does not and the window has closed.
    """
    return continuity_record(db, settings)


# ---------------------------------------------------------------------------
# The decision strip
# ---------------------------------------------------------------------------
def summary(db: Database, settings: Settings) -> dict[str, Any]:
    """The first screen: what is true now, and what is carrying the dollar."""
    assessment = analyze_economy(db, settings)
    regime = compute_regime(db, settings)
    scarcity = compute_scarcity(db, settings, regime=regime)
    stats = db.stats()
    last_sync = stats.get("last_sync") or {}

    return {
        "generated_at": assessment.generated_at,
        "verdict": {
            "health_score": report_score(assessment.health_score),
            "health_band": assessment.health_band,
            "condition": assessment.condition,
            "direction": assessment.direction,
            "momentum": round(float(assessment.momentum), 1),
            "cycle": assessment.cycle,
            "recession_risk": assessment.recession_risk,
            "confidence": round(float(assessment.confidence), 3),
            "usd_bias": assessment.usd_bias,
            "usd_contributions": dict(assessment.usd_contributions or {}),
        },
        "regime": {
            "score": round(float(regime.regime_score), 1),
            "label": regime.regime_label,
            "composite": round(float(regime.composite), 1),
            "bias": regime.bias,
            "strength": regime.strength,
            "confidence": round(float(regime.confidence), 3),
            "coverage": round(float(regime.coverage), 3),
            "drivers": list(regime.drivers or []),
            "notes": list(regime.notes or []),
            "pillars": {
                key: {
                    "score": round(float(pillar.score), 1),
                    "regime_score": round(float(pillar.regime_score), 1),
                    "label": pillar.label,
                    "coverage": round(float(pillar.coverage), 3),
                    "framework": (pillar.framework or {}).get("name", ""),
                    "signals": [
                        {
                            "label": signal.to_dict().get("label"),
                            "detail": signal.to_dict().get("detail"),
                            "value": signal.to_dict().get("value"),
                            "weight": signal.to_dict().get("weight"),
                            "available": signal.to_dict().get("available"),
                        }
                        for signal in (pillar.signals or [])
                    ],
                }
                for key, pillar in (regime.pillars or {}).items()
            },
        },
        "scarcity": scarcity.to_dict(),
        "narrative": [
            {"title": section.get("title"), "body": section.get("body")}
            for section in (assessment.executive_sections or [])
        ],
        "risks": list(assessment.risks or []),
        "improving": list(assessment.improving or []),
        "deteriorating": list(assessment.deteriorating or []),
        "data_notes": list(assessment.data_notes or []),
        "data": {
            "series": stats.get("series"),
            "observations": stats.get("macro_observations"),
            "events": stats.get("calendar_events"),
            "last_sync": last_sync.get("finished_at") or "",
            "last_sync_mode": last_sync.get("mode") or "",
            "last_sync_status": last_sync.get("status") or "",
        },
        "freshness": freshness(db, settings),
        "alerts": {
            "enabled": bool(settings.webhook_url),
            "target": _alert_target(settings.webhook_url),
        },
    }


def _alert_target(url: str | None) -> str:
    """Which service the alerts go to, without the secret."""
    if not url:
        return "disabled"
    lowered = url.lower()
    if "discord" in lowered:
        return "discord"
    if "telegram" in lowered:
        return "telegram"
    if "pushover" in lowered:
        return "pushover"
    return "webhook"


# ---------------------------------------------------------------------------
# The eight dimensions
# ---------------------------------------------------------------------------
def dimensions(db: Database, settings: Settings) -> dict[str, Any]:
    """The eight dimensions, with their evidence and their citations."""
    assessment = analyze_economy(db, settings)
    return {
        "dimensions": [
            {
                "key": key,
                "label": dimension.label,
                "score": report_score(dimension.score),
                "condition": dimension.condition,
                "direction": dimension.direction,
                "change": dimension.change,
                "confidence": round(float(dimension.confidence), 3),
                "detail": dimension.detail,
                "framework": (dimension.framework or {}).get("name", ""),
                "question": (dimension.framework or {}).get("question", ""),
                "citations": list((dimension.framework or {}).get("citations") or []),
                "observed": (dimension.evidence or {}).get("observed_text", ""),
                "missing": list((dimension.evidence or {}).get("missing") or []),
                "signals": [
                    {
                        "label": signal.get("label"),
                        "detail": signal.get("detail"),
                        "value": signal.get("value"),
                        "unit": signal.get("unit"),
                        "obs_date": signal.get("obs_date"),
                        "source": signal.get("source"),
                    }
                    for signal in (dimension.signals or [])
                ],
            }
            for key, dimension in (assessment.dimensions or {}).items()
        ]
    }


# ---------------------------------------------------------------------------
# The recomputed history
# ---------------------------------------------------------------------------
def history(db: Database, settings: Settings, horizon: str = "3Y") -> dict[str, Any]:
    """The health score and the eight dimensions over the window.

    The series is recomputed over the stored observations - the same engine,
    applied to the data as it stood on each date - so the chart carries a real
    line instead of the single stored assessment.
    """
    days = charts.HORIZONS.get(horizon)
    end = date.today()
    start = charts.HISTORY_FLOOR if days is None else end - timedelta(days=int(days))
    months = 3 if days is None else 1
    points = health_score_series(
        db, settings, start=start, end=end, months=months
    )
    return {
        "horizon": horizon,
        "points": points,
        "meta": describe(points),
        "method": "recomputed",
        "method_note": (
            "Recomputed over the stored observations: the hub's own framework "
            "applied to the data as it stood on each date. A model estimate, "
            "not an official history."
        ),
    }


# ---------------------------------------------------------------------------
# The charts
# ---------------------------------------------------------------------------
def chart(db: Database, settings: Settings, key: str, horizon: str = "3Y") -> dict[str, Any]:
    """One chart as a Plotly figure, ready for the browser.

    The figure is the terminal's own - the same one the printed document
    carries - so the screen and the paper show the same series.
    """
    builder = getattr(charts, key, None)
    if builder is None:
        raise KeyError(key)
    figure = builder(db, horizon=horizon)
    payload = figure.to_plotly_json()
    return {
        "key": key,
        "title": _chart_title(key),
        "horizon": horizon,
        "figure": payload,
    }


def _chart_title(key: str) -> str:
    titles = {
        "health_score_history": "Economic health score",
        "dimension_trends": "The eight dimensions",
        "cpi_vs_core_pce": "Headline and core inflation",
        "gdp_vs_consumption": "Output and consumption",
        "m2_vs_dxy": "Dollar liquidity and the dollar",
        "fedfunds_vs_dxy": "Policy rate and the dollar",
        "curve_figure": "The yield curve",
        "recession_indicator_history": "Recession risk indicators",
        "surprise_history": "Release surprises",
        "regime_timeline": "USD regime timeline",
        "event_study": "Event study: surprises vs the dollar",
        "macro_comparison": "Custom macro series",
    }
    return titles.get(key, key.replace("_", " ").title())


def chart_catalogue() -> list[dict[str, str]]:
    """The charts the research view offers."""
    return [
        {"key": key, "title": title}
        for key, title in (
            ("health_score_history", "Economic health score history"),
            ("dimension_trends", "Eight dimension trends"),
            ("cpi_vs_core_pce", "Headline CPI vs Core PCE"),
            ("gdp_vs_consumption", "Real GDP vs real consumption"),
            ("m2_vs_dxy", "M2 money supply vs DXY"),
            ("fedfunds_vs_dxy", "Fed funds rate vs DXY"),
            ("curve_figure", "US Treasury curve (2Y / 10Y / spread)"),
            ("recession_indicator_history", "Recession risk indicators"),
            ("surprise_history", "Economic surprise history"),
            ("regime_timeline", "USD regime timeline"),
        )
    ]


# ---------------------------------------------------------------------------
# The calendar, the health, the library
# ---------------------------------------------------------------------------
def calendar(db: Database) -> dict[str, Any]:
    """The release calendar: what has landed and what is due."""
    released = db.released_events(limit=24)
    upcoming = db.upcoming_events(limit=12)
    return {
        "released": [_event_row(row) for row in released],
        "upcoming": [_event_row(row) for row in upcoming],
    }


def _event_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": row.get("event_id"),
        "name": row.get("event_name"),
        "time": row.get("release_time_utc"),
        "currency": row.get("currency"),
        "impact": row.get("impact"),
        "actual": row.get("actual"),
        "forecast": row.get("forecast"),
        "previous": row.get("previous"),
        "surprise": row.get("surprise"),
        "surprise_pct": row.get("surprise_pct"),
        "unit": row.get("unit"),
        "polarity": row.get("polarity_signal"),
        "status": row.get("status"),
        "source": row.get("source"),
    }


def data_health(db: Database, settings: Settings) -> dict[str, Any]:
    """The state of the stored evidence."""
    quality = assess_data_quality(db, settings).to_dict()
    return {
        "system_status": quality.get("system_status"),
        "stale_series": len(quality.get("stale_series") or []),
        "missing_series": len(quality.get("missing_series") or []),
        "revised_series": len(quality.get("revised_series") or []),
        "notes": list(quality.get("notes") or []),
        "freshness": freshness(db, settings),
        "continuity": continuity_record(db, settings),
        "series": [
            {
                "series_id": row.get("series_id"),
                "title": row.get("title") or FRED_LABELS.get(row.get("series_id"), row.get("series_id")),
                "tier": row.get("tier"),
                "latest": row.get("latest_value"),
                "unit": FRED_UNITS.get(row.get("series_id"), ""),
                "obs_date": row.get("latest_obs_date"),
                "staleness": row.get("staleness_days"),
                "status": row.get("status"),
            }
            for row in (quality.get("series") or [])
        ],
    }


# ---------------------------------------------------------------------------
# The annual regime panel
# ---------------------------------------------------------------------------
#: The metric keys the annual panel carries, in the order the screen reads them.
PANEL_METRICS = (
    "gdp_growth",
    "reference_growth",
    "output_gap",
    "capital_growth",
    "labour_growth",
    "tfp_growth",
    "unemployment",
    "cpi_inflation",
    "core_inflation",
    "policy_rate",
    "real_10y",
    "policy_gap",
    "deficit_pct_gdp",
    "debt_pct_gdp",
    "trade_balance",
    "nfci",
    "dxy_mean",
    "dxy_change",
    "gold_mean",
    "gold_change",
)


def _fit(fit: dict[str, Any]) -> dict[str, Any]:
    """One fitted model, shaped for the screen."""
    terms = list(fit.get("terms") or [])
    coefficients = list(fit.get("coefficients") or [])
    std_errors = list(fit.get("std_errors") or [])
    t_stats = list(fit.get("t_stats") or [])
    rows = []
    for index, term in enumerate(terms):
        rows.append(
            {
                "term": term,
                "coefficient": coefficients[index] if index < len(coefficients) else None,
                "std_error": std_errors[index] if index < len(std_errors) else None,
                "t_stat": t_stats[index] if index < len(t_stats) else None,
            }
        )
    return {
        "n": fit.get("n"),
        "r2": fit.get("r2"),
        "insufficient": bool(fit.get("insufficient")),
        "rows": rows,
    }


def annual_regime(db: Database, settings: Settings) -> dict[str, Any]:
    """The 2018-2026 annual panel and the fitted transmission to the dollar and gold.

    The payload is the one ``analytics/annual_regime.py`` already builds for the
    document and the bot, so the screen cannot disagree with either: the same
    growth decomposition, the same decision matrix, the same models.
    """
    from analytics.annual_regime import (
        annual_panel,
        capital_validation,
        transmission_model,
    )

    model = transmission_model(db)
    panel = annual_panel(db, settings, model=model)

    years = []
    for entry in panel:
        metrics = entry.get("metrics") or {}
        years.append(
            {
                "year": entry.get("year"),
                "partial": bool(metrics.get("partial")),
                "regime": entry.get("regime"),
                "label": entry.get("label"),
                "driver": entry.get("driver"),
                "policy_state": entry.get("policy_state") or {},
                "reasons": list(entry.get("reasons") or []),
                "caveats": list(entry.get("caveats") or []),
                "usd": entry.get("usd") or {},
                "gold": entry.get("gold") or {},
                "metrics": {key: metrics.get(key) for key in PANEL_METRICS},
                "predicted": entry.get("predicted") or {},
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "years": years,
        "models": {
            "frequency": model.get("frequency"),
            "since": model.get("since"),
            "observations": model.get("observations"),
            "dollar": _fit(model.get("dollar") or {}),
            "gold": _fit(model.get("gold") or {}),
            "sub_periods": [
                {
                    "label": sub.get("label"),
                    "observations": sub.get("observations"),
                    "dollar": _fit(sub.get("dollar") or {}),
                    "gold": _fit(sub.get("gold") or {}),
                }
                for sub in (model.get("sub_periods") or [])
            ],
        },
        "capital_validation": capital_validation(db),
        "notes": [
            "The reference rate of expansion is a 20-year log-linear trend of "
            "real GDP, not an average of annual growth rates.",
            "The capital stock is the published Penn World Table series to 2023 "
            "and the perpetual-inventory method (delta = 0.05) thereafter.",
            "The transmission models are fitted on the weekly sample: the "
            "financial conditions index is published weekly, so a daily "
            "regression would mix a weekly change with daily ones.",
            "The intercept carries the sample's average drift, so the panel "
            "reports the macro-driven part separately from the full prediction.",
            "A reading is a model estimate over official observations, never a "
            "forecast of price.",
        ],
    }


def reference(db: Database) -> dict[str, Any]:
    """The reference library: the textbooks, the frameworks and the discipline."""
    library = get_library()
    held = {row.get("series_id") for row in db.indicator_meta()}
    coverage = indicator_coverage(held, library=library)
    return {
        "books": [
            {
                "title": book.get("title"),
                "authors": book.get("authors"),
                "edition": book.get("edition"),
                "publisher": book.get("publisher"),
                "year": book.get("year"),
                "isbn": book.get("isbn"),
                "file": book.get("file"),
            }
            for book in (library.books or {}).values()
        ],
        "discipline": library.catalogue.get("discipline", {}),
        "frameworks": [
            {
                "id": framework.id,
                "name": framework.name,
                "dimension": framework.dimension,
                "question": framework.question,
                "citations": [citation.render() for citation in library.resolved_citations(framework)],
            }
            for framework in library.frameworks.values()
        ],
        "coverage": coverage,
    }


# ---------------------------------------------------------------------------
# The printable terminal
# ---------------------------------------------------------------------------
def decision_pdf(db_path: str, settings: Settings) -> bytes:
    """The printable decision terminal, as PDF bytes."""
    payload = build_decision_terminal(db_path, settings, with_charts=True)
    return render_decision_pdf(payload)


def decision_payload(db_path: str, settings: Settings) -> dict[str, Any]:
    """The whole terminal output, without the chart images."""
    return build_decision_terminal(db_path, settings, with_charts=False)
