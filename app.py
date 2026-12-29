"""Economist Hub - institutional USD macroeconomic intelligence terminal.

Run with::

    streamlit run app.py

The terminal answers two questions from the same validated data:

1. **The economy** - what is the actual condition of the United States economy?
2. **The dollar** - how do those conditions influence the fundamental outlook for USD?

Everything on screen comes from stored observations.  Missing data is disclosed,
never invented.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import shutil
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import FRED_LABELS, get_settings  # noqa: E402
from db.database import Database  # noqa: E402
from ui.formatting import (  # noqa: E402
    badge,
    delta_html,
    fmt_age,
    fmt_date,
    fmt_datetime,
    fmt_index,
    fmt_number,
    fmt_pct,
    fmt_points,
    fmt_score,
    parse_sections,
    rich_text,
    rows_to_html,
    score_badge,
    tone_for_label,
)

SETTINGS = get_settings()

#: The application mark, used as the page icon and by the desktop shell.
ICON_PATH = ROOT / "static" / "icon.png"

st.set_page_config(
    page_title="Economist Hub | US Economic & USD Intelligence Terminal",
    page_icon=str(ICON_PATH) if ICON_PATH.exists() else "💵",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Optional analytics modules - the terminal degrades gracefully without them,
# but a missing module is *reported* rather than silently swallowed: a broken
# page that looks empty is far more confusing than one that says why.
# ---------------------------------------------------------------------------
IMPORT_ERRORS: dict[str, str] = {}


def _optional_import(name: str, module: str, attribute: str):
    """Import one optional symbol, recording why it is unavailable."""
    try:
        module_object = __import__(module, fromlist=[attribute])
        return getattr(module_object, attribute)
    except Exception as exc:  # noqa: BLE001 - the terminal must still start
        IMPORT_ERRORS[name] = f"{module}: {exc}"
        return None


analyze_economy = _optional_import("economic condition", "analytics.economic_condition", "analyze_economy")
compute_regime = _optional_import("USD regime", "analytics.usd_regime", "compute_regime")
analyze_cross_asset = _optional_import("cross-asset", "analytics.cross_asset", "analyze_cross_asset")
assess_data_quality = _optional_import("data quality", "analytics.data_quality", "assess_data_quality")
framework_library = _optional_import("reference frameworks", "analytics.frameworks", "get_library")
compute_scarcity = _optional_import("USD scarcity", "analytics.usd_scarcity", "compute_scarcity")
build_decision_terminal = _optional_import(
    "decision terminal", "analytics.decision_report", "build_decision_terminal"
)
render_decision_pdf = _optional_import(
    "decision terminal PDF", "analytics.decision_report", "render_decision_pdf"
)

try:
    from analytics import charts
except Exception as exc:  # noqa: BLE001 - defensive
    IMPORT_ERRORS["charts"] = f"analytics.charts: {exc}"
    charts = None  # type: ignore[assignment]

HAVE_ECONOMY = analyze_economy is not None
HAVE_REGIME = compute_regime is not None
HAVE_CROSS_ASSET = analyze_cross_asset is not None
HAVE_QUALITY = assess_data_quality is not None
HAVE_CHARTS = charts is not None
HAVE_FRAMEWORKS = framework_library is not None
HAVE_SCARCITY = compute_scarcity is not None
HAVE_DECISION_REPORT = build_decision_terminal is not None and render_decision_pdf is not None


# ---------------------------------------------------------------------------
# Institutional theme
# ---------------------------------------------------------------------------
THEME_CSS = """
<style>
  .stApp { background: radial-gradient(1200px 600px at 20% -10%, rgba(56,189,248,.06), transparent 60%); }
  .block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1600px; }

  .eh-hero {
    border:1px solid rgba(148,163,184,.22); border-radius:16px; padding:22px 26px;
    background:linear-gradient(135deg, rgba(15,23,42,.92), rgba(15,23,42,.72));
  }
  .eh-hero .eyebrow { font-size:.70rem; letter-spacing:.16em; text-transform:uppercase;
    color:#64748b; font-weight:600; }
  .eh-hero .headline { font-size:2.35rem; font-weight:800; letter-spacing:-.02em; line-height:1.1; margin:2px 0 4px; }
  .eh-hero .sub { color:#94a3b8; font-size:.92rem; }

  .eh-score { font-size:3.4rem; font-weight:800; line-height:1; letter-spacing:-.03em; }
  .eh-score-label { font-size:.72rem; letter-spacing:.12em; text-transform:uppercase; color:#64748b; font-weight:600; }

  .eh-badge { display:inline-block; padding:5px 13px; border-radius:999px; font-weight:700;
    font-size:.76rem; letter-spacing:.04em; }
  .eh-bull { background:rgba(34,197,94,.16); color:#4ade80; }
  .eh-bear { background:rgba(239,68,68,.16); color:#f87171; }
  .eh-neut { background:rgba(148,163,184,.16); color:#cbd5e1; }
  .eh-warn { background:rgba(245,158,11,.16); color:#fbbf24; }
  .eh-info { background:rgba(56,189,248,.16); color:#38bdf8; }
  /* The shared tone vocabulary (ui.formatting.TONES) used by every view. */
  .eh-good { background:rgba(34,197,94,.16); color:#4ade80; }
  .eh-flat { background:rgba(148,163,184,.16); color:#cbd5e1; }
  .eh-bad { background:rgba(239,68,68,.16); color:#f87171; }

  .eh-card { border:1px solid rgba(148,163,184,.18); border-radius:14px; padding:14px 16px;
    background:rgba(15,23,42,.55); height:100%%; }
  .eh-card .label { font-size:.68rem; letter-spacing:.1em; text-transform:uppercase; color:#64748b; font-weight:600; }
  .eh-card .value { font-size:1.75rem; font-weight:700; line-height:1.15; margin:4px 0 2px; }
  .eh-card .condition { font-size:.84rem; font-weight:600; }
  .eh-card .meta { font-size:.72rem; color:#64748b; margin-top:6px; }

  .eh-bar { height:6px; border-radius:6px; background:rgba(148,163,184,.18); overflow:hidden; margin-top:8px; }
  .eh-bar > div { height:6px; border-radius:6px; }

  .eh-grid { display:grid; grid-template-columns:repeat(4, 1fr); gap:12px; }
  /* The fact grid adapts to the width it is given and never spills out of
     its panel: the cells can shrink, the values wrap. */
  .eh-facts { display:grid; grid-template-columns:repeat(auto-fit, minmax(126px, 1fr));
    gap:12px 16px; margin-top:14px; }
  .eh-fact { min-width:0; }
  .eh-fact .k { font-size:.66rem; letter-spacing:.09em; text-transform:uppercase; color:#64748b; font-weight:600; }
  .eh-fact .v { font-size:1rem; font-weight:700; margin-top:2px; overflow-wrap:anywhere; }

  .eh-panel { border:1px solid rgba(148,163,184,.18); border-radius:14px; padding:14px 16px;
    background:rgba(15,23,42,.5); min-width:0; }
  .eh-panel h4 { margin:0 0 8px; font-size:.78rem; letter-spacing:.1em; text-transform:uppercase; color:#94a3b8; }
  .eh-list { list-style:none; padding:0; margin:0; }
  .eh-list li { padding:7px 0; border-bottom:1px solid rgba(148,163,184,.10); font-size:.87rem; }
  .eh-list li:last-child { border-bottom:none; }

  .eh-table { width:100%; border-collapse:collapse; font-size:.82rem; }
  .eh-table th { text-align:left; font-weight:600; color:#64748b; border-bottom:1px solid rgba(148,163,184,.22);
    padding:7px 7px; font-size:.66rem; text-transform:uppercase; letter-spacing:.07em; }
  .eh-table td { padding:7px 7px; border-bottom:1px solid rgba(148,163,184,.08); color:#cbd5e1;
    vertical-align:top; }
  .eh-table .num, .eh-table .eh-num { text-align:right; font-variant-numeric:tabular-nums; }
  .eh-table-wrap { max-height:460px; overflow-y:auto; overflow-x:auto; }
  .eh-empty { color:#64748b; font-size:.82rem; padding:10px 2px; }
  .eh-panel-light .eh-table td { color:#111827; }
  .eh-panel-light .eh-table th { color:#6b7280; border-bottom-color:#e5e7eb; }
  .eh-panel-light .eh-table td { border-bottom-color:#f1f5f9; }

  .eh-up { color:#4ade80; } .eh-down { color:#f87171; } .eh-flat { color:#94a3b8; }
  .eh-hi { color:#f87171; font-weight:700; } .eh-md { color:#fbbf24; font-weight:600; } .eh-lo { color:#64748b; }
  .eh-note { font-size:.78rem; color:#fbbf24; }
  .eh-muted { color:#64748b; font-size:.78rem; }
  .eh-summary { font-size:1.02rem; line-height:1.65; color:#cbd5e1; }
  .eh-summary h5 { color:#e2e8f0; font-size:.74rem; letter-spacing:.12em; text-transform:uppercase;
    margin:16px 0 4px; }

  /* The executive assessment: structured sections, never raw Markdown. */
  .eh-sections { display:grid; gap:15px; }
  .eh-section { border-left:2px solid rgba(56,189,248,.38); padding:1px 0 1px 14px; }
  .eh-section h5 { margin:0 0 5px; font-size:.70rem; letter-spacing:.13em; text-transform:uppercase;
    color:#e2e8f0; font-weight:700; }
  .eh-section p { margin:0; font-size:.93rem; line-height:1.7; color:#cbd5e1; }
  .eh-section ul { margin:5px 0 0; padding-left:18px; }
  .eh-section li { font-size:.87rem; line-height:1.62; color:#cbd5e1; margin-bottom:3px; }
  .eh-section strong { color:#f8fafc; font-weight:700; }

  /* The analyst dock: no frame, no border, the stage blends into the page. */
  .eh-dock-wrap { position:relative; border-radius:14px; overflow:hidden;
    background:radial-gradient(120% 90% at 50% 120%, rgba(56,189,248,.07), transparent 60%); }
  iframe { border:0 !important; border-radius:0 !important; background:transparent !important;
    display:block; width:100% !important; max-width:100%; }
  /* The dock column keeps a fixed width so the 3D stage never collapses to a
     sliver and the motion controls always fit.  The width shrinks with the
     window: on a narrow display a fixed 300px column would wrap under the
     condition panel and push the analyst below the fold. */
  [data-testid="stColumn"]:has([data-testid="stIFrame"]) {
    flex: 0 0 clamp(232px, 22vw, 300px) !important;
    width: clamp(232px, 22vw, 300px) !important;
    min-width: 232px !important;
  }
  /* The panel beside the dock fills whatever the row has left.  Streamlit
     gives it a flex-basis of about 61% of the row, which together with the
     64px gap and the dock is wider than the row on a narrow display - the
     dock then wraps underneath and the analyst drops below the fold. */
  [data-testid="stHorizontalBlock"]:has([data-testid="stIFrame"])
    > [data-testid="stColumn"]:first-child {
    flex: 1 1 0 !important;
    width: auto !important;
  }
  .eh-dock-cap { display:flex; align-items:center; justify-content:space-between; gap:10px;
    padding:8px 12px 2px; font-size:.64rem; letter-spacing:.12em; text-transform:uppercase;
    color:#64748b; font-weight:600; }
  .eh-dock-cap .k { color:#94a3b8; }
</style>
"""

SCORE_COLOURS = {
    "strong": ("#4ade80", "#22c55e"),
    "healthy": ("#4ade80", "#22c55e"),
    "stable": ("#38bdf8", "#0ea5e9"),
    "mixed": ("#fbbf24", "#f59e0b"),
    "weak": ("#fb923c", "#f97316"),
    "critical": ("#f87171", "#ef4444"),
}


def score_colour(score: float) -> tuple[str, str]:
    """Return (text colour, bar colour) for a 0-100 score."""
    if score >= 75:
        return SCORE_COLOURS["strong"]
    if score >= 60:
        return SCORE_COLOURS["healthy"]
    if score >= 45:
        return SCORE_COLOURS["stable"]
    if score >= 30:
        return SCORE_COLOURS["mixed"]
    if score >= 15:
        return SCORE_COLOURS["weak"]
    return SCORE_COLOURS["critical"]


def direction_badge(direction: str) -> str:
    """The badge class for an economic direction.

    The vocabulary lives in :mod:`ui.formatting` so that every view - the
    scorecards, the tables, the calendar and the health view - reads the
    same way.
    """
    return f"eh-{tone_for_label(direction)}"


def condition_badge(condition: str) -> str:
    """The badge class for an economic condition."""
    return f"eh-{tone_for_label(condition)}"


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------
@st.cache_data(ttl=30, show_spinner=False)
def load_all(db_path: str) -> dict[str, Any]:
    """One pass over the database for everything the terminal renders."""
    db = Database(db_path)
    try:
        db.init_schema()
        macro: dict[str, list[dict[str, Any]]] = {}
        for series_id in db.all_macro_series_ids():
            macro[series_id] = db.macro_history(series_id)
        data = {
            "macro": macro,
            "quotes": db.market_quotes(),
            "events": db.calendar_events(),
            "stats": db.stats(),
            "webhooks": db.recent_webhooks(12),
            "runs": db.recent_sync_runs(8),
            "series_meta": [
                dict(row)
                for row in db.conn.execute(
                    "SELECT series_id, title, units, frequency, seasonal_adjustment, "
                    "observation_end, last_updated FROM series_meta ORDER BY series_id"
                )
            ],
        }
    finally:
        db.close()
    return data


@st.cache_data(ttl=30, show_spinner=False)
def load_economy(db_path: str) -> dict[str, Any] | None:
    if not HAVE_ECONOMY:
        return None
    db = Database(db_path)
    try:
        db.init_schema()
        return analyze_economy(db, SETTINGS).to_dict()
    except Exception as exc:  # pragma: no cover - defensive
        st.warning(f"Economic condition engine unavailable: {exc}")
        return None
    finally:
        db.close()


@st.cache_data(ttl=30, show_spinner=False)
def load_usd_read(db_path: str) -> dict[str, Any]:
    """The USD regime and the scarcity read, computed together.

    The scarcity read is computed *with* the regime, so the regime carries the
    attribution - which leg is carrying the dollar - and the two can never be
    quoted apart.  They are computed once and shared, because the scarcity
    read needs the regime's pillars for its fundamentals leg.
    """
    result: dict[str, Any] = {"regime": None, "scarcity": None}
    db = Database(db_path)
    try:
        db.init_schema()
        regime = None
        if HAVE_REGIME:
            try:
                regime = compute_regime(db, SETTINGS)
            except Exception as exc:  # pragma: no cover - defensive
                st.warning(f"USD regime engine unavailable: {exc}")
        if HAVE_SCARCITY:
            try:
                result["scarcity"] = compute_scarcity(db, SETTINGS, regime=regime).to_dict()
            except Exception as exc:  # pragma: no cover - defensive
                st.warning(f"USD scarcity engine unavailable: {exc}")
        if regime is not None:
            result["regime"] = regime.to_dict()
    finally:
        db.close()
    return result


def load_regime(db_path: str) -> dict[str, Any] | None:
    """The USD regime scorecard, with the scarcity attribution attached."""
    return load_usd_read(db_path).get("regime")


def load_scarcity(db_path: str) -> dict[str, Any] | None:
    """The scarcity leg of the dollar, read from the stored series."""
    return load_usd_read(db_path).get("scarcity")


@st.cache_data(ttl=30, show_spinner=False)
def load_cross_asset(db_path: str) -> dict[str, Any] | None:
    if not HAVE_CROSS_ASSET:
        return None
    db = Database(db_path)
    try:
        db.init_schema()
        return analyze_cross_asset(db, SETTINGS).to_dict()
    except Exception as exc:  # pragma: no cover - defensive
        st.warning(f"Cross-asset engine unavailable: {exc}")
        return None
    finally:
        db.close()


@st.cache_data(ttl=30, show_spinner=False)
def load_quality(db_path: str) -> dict[str, Any] | None:
    if not HAVE_QUALITY:
        return None
    db = Database(db_path)
    try:
        db.init_schema()
        return assess_data_quality(db, SETTINGS).to_dict()
    except Exception as exc:  # pragma: no cover - defensive
        st.warning(f"Data quality engine unavailable: {exc}")
        return None
    finally:
        db.close()


# ---------------------------------------------------------------------------
# The analyst dock - the animated 3D character
# ---------------------------------------------------------------------------
#: Where the terminal publishes the assessment for the 3D dock to read.
CHARACTER_STATE_PATH = ROOT / "static" / "state.json"
STATIC_DIR = ROOT / "static"

#: The height of the 3D stage in pixels.  The stage is responsive inside the
#: page - the camera re-frames itself to whatever aspect ratio it is given -
#: and the dock can be collapsed to a compact strip from its own controls.
CHARACTER_DOCK_HEIGHT = 520

#: The width of the dock in pixels.  It is fixed so the stage never collapses
#: to a sliver on a narrow screen and the motion controls always fit.
CHARACTER_DOCK_WIDTH = 300


def publish_character_state(economy: dict[str, Any] | None) -> None:
    """Publish the current assessment for the 3D dock to react to.

    The dock polls this file, so a change in the economic condition is
    answered with a movement rather than with a page rerun.  A failure here
    must never take the terminal down, so every error is swallowed.
    """
    if not economy:
        return
    payload = {
        "condition": str(economy.get("condition", "STABLE")),
        "direction": str(economy.get("direction", "STABLE")),
        "score": float(economy.get("health_score", 50.0)),
        "cycle": str(economy.get("cycle", "")),
        "recession_risk": str(economy.get("recession_risk", "")),
        "usd_bias": str(economy.get("usd_bias", "NEUTRAL")),
        "updated_at": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
    }
    try:
        CHARACTER_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = CHARACTER_STATE_PATH.with_name("state.json.tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(CHARACTER_STATE_PATH)
    except OSError:
        pass


def character_asset_version() -> str:
    """A short build stamp for the analyst assets.

    The stamp changes whenever ``character.html``, ``character.css`` or
    ``character.js`` changes, and it is forwarded to the stylesheet and the
    module inside the page.  Without it the browser can serve a cached copy of
    an earlier build and the terminal would show an out-of-date character.
    """
    digest = hashlib.sha256()
    for name in ("character.html", "character.css", "character.js"):
        path = STATIC_DIR / name
        try:
            digest.update(path.read_bytes())
        except OSError:
            continue
    return digest.hexdigest()[:10]


def render_character_dock(economy: dict[str, Any] | None) -> None:
    """The animated analyst, docked beside the condition panel.

    The character is a real 3D scene served from ``static/`` and embedded in
    an iframe, so it survives reruns, keeps its own motion controls and never
    overlaps a chart or a table.
    """
    st.markdown(
        "<div class='eh-dock-cap'><span>Analyst dock</span></div>",
        unsafe_allow_html=True,
    )
    try:
        st.iframe(
            f"/app/static/character.html?v={character_asset_version()}",
            width=CHARACTER_DOCK_WIDTH,
            height=CHARACTER_DOCK_HEIGHT,
            tab_index=0,
            alt="Animated analyst reacting to the current economic assessment",
        )
    except Exception as exc:  # noqa: BLE001 - the dock must never break the page
        st.caption(f"The 3D analyst dock is unavailable: {exc}")
    st.caption(
        "Play/pause, motion intensity and the compact-dock toggle live inside "
        "the stage. The character answers the assessment above."
    )


# ---------------------------------------------------------------------------
# Render helpers
# ---------------------------------------------------------------------------
def render_header(snapshot: dict[str, Any]) -> None:
    stats = snapshot.get("stats", {})
    last_sync = stats.get("last_sync") or {}
    st.markdown(
        """
        <div class="eh-hero">
          <div class="eyebrow">United States · Macroeconomic Intelligence Terminal</div>
          <div class="headline">Economist Hub</div>
          <div class="sub">Official macro fundamentals, live release surprises and the fundamental outlook for the US dollar.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<div class='eh-muted' style='margin:8px 0 4px;'>"
        f"{stats.get('macro_observations', 0):,} stored observations · "
        f"{stats.get('calendar_events', 0):,} calendar events · "
        f"{stats.get('series', 0)} series · "
        f"last sync: <b>{last_sync.get('mode', 'n/a')}</b> @ {fmt_datetime(last_sync.get('finished_at'))}</div>",
        unsafe_allow_html=True,
    )


def render_condition_hero(economy: dict[str, Any], regime: dict[str, Any] | None) -> None:
    """The ten-second read of the US economy."""
    score = float(economy.get("health_score", 50.0))
    text_colour, bar_colour = score_colour(score)
    condition = economy.get("condition", "STABLE")
    direction = economy.get("direction", "STABLE")
    cycle = economy.get("cycle", "Mid-Cycle Expansion")
    recession = economy.get("recession_risk", "MODERATE")
    usd_bias = economy.get("usd_bias", "NEUTRAL")

    read_column, dock_column = st.columns([1.55, 1.0], gap="large")

    with read_column:
        st.markdown(
            f"""
            <div class="eh-card" style="padding:18px 20px;">
              <div class="eh-score-label">Economic health score</div>
              <div class="eh-score" style="color:{text_colour};">{fmt_score(score)}<span style="font-size:1.1rem;color:#64748b;">/100</span></div>
              <div class="eh-bar"><div style="width:{max(2.0, min(100.0, score)):.0f}%;background:{bar_colour};"></div></div>
              <div class="eh-muted" style="margin-top:8px;">{economy.get('health_band', '')} · confidence {float(economy.get('confidence', 0)) * 100:.0f}%</div>
              <div style="margin-top:12px;">
                {badge(condition, tone_for_label(condition))}
                {badge(direction, tone_for_label(direction))}
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if regime:
            regime_score = float(regime.get("regime_score", 0.0))
            st.markdown(
                f"""
                <div class="eh-card" style="margin-top:12px;padding:18px 20px;">
                  <div class="eh-score-label">USD regime score</div>
                  <div class="eh-score" style="color:{'#4ade80' if regime_score > 15 else '#f87171' if regime_score < -15 else '#38bdf8'};">
                    {regime_score:+.0f}<span style="font-size:1.1rem;color:#64748b;">/100</span></div>
                  <div class="eh-muted" style="margin-top:8px;">{regime.get('regime_label', '')}</div>
                  <div style="margin-top:10px;">{badge(usd_bias, tone_for_label(usd_bias))}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        facts = [
            ("Overall condition", condition),
            ("Economic direction", direction),
            ("Economic cycle", cycle),
            ("Inflation", _dimension_condition(economy, "inflation")),
            ("Labor market", _dimension_condition(economy, "labor")),
            ("Consumer conditions", _dimension_condition(economy, "consumer")),
            ("Business conditions", _dimension_condition(economy, "business")),
            ("Monetary policy", _dimension_condition(economy, "monetary")),
            ("Recession risk", recession),
            ("USD fundamental bias", usd_bias),
        ]
        cells = "".join(
            f"<div class='eh-fact'><div class='k'>{key}</div><div class='v'>{value}</div></div>"
            for key, value in facts
        )
        st.markdown(
            f"""
            <div class="eh-panel" style="padding:18px 20px;margin-top:12px;">
              <h4>United States economic condition</h4>
              <div class="eh-facts">{cells}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        notes = economy.get("data_notes") or []
        if notes:
            with st.expander(f"Data limitations ({len(notes)})", expanded=False):
                for note in notes:
                    st.markdown(f"<div class='eh-note'>• {note}</div>", unsafe_allow_html=True)

    with dock_column:
        render_character_dock(economy)


def _dimension_condition(economy: dict[str, Any], key: str) -> str:
    dimension = (economy.get("dimensions") or {}).get(key) or {}
    return str(dimension.get("condition") or "n/a")


def render_executive_summary(economy: dict[str, Any]) -> None:
    """The executive assessment, rendered as structured sections.

    The engine returns the assessment as a list of sections.  The interface
    renders those sections - never the engine's plain-text form - so a raw
    Markdown marker can never reach the screen.
    """
    st.markdown("### Executive economic assessment")
    sections = economy.get("executive_sections") or []
    if not sections:
        summary = economy.get("executive_summary") or ""
        if not summary:
            st.info("The executive assessment engine is not available.")
            return
        # Fallback for an engine that only produced the plain-text form: the
        # headings are parsed out and rendered as headings, never as literal
        # Markdown.
        sections = parse_sections(summary)

    blocks = []
    for section in sections:
        title = rich_text(str(section.get("title", "")))
        body = str(section.get("body", ""))
        if section.get("kind") == "bullets":
            items = []
            for line in body.splitlines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith("- "):
                    line = line[2:]
                items.append(f"<li>{rich_text(line)}</li>")
            rendered = f"<ul>{''.join(items)}</ul>" if items else ""
        else:
            rendered = f"<p>{rich_text(body)}</p>"
        blocks.append(f"<div class='eh-section'><h5>{title}</h5>{rendered}</div>")

    st.markdown(f"<div class='eh-sections'>{''.join(blocks)}</div>", unsafe_allow_html=True)


def render_dimension_cards(economy: dict[str, Any]) -> None:
    st.markdown("### Economic health scorecard")
    dimensions = economy.get("dimensions") or {}
    if not dimensions:
        st.info("No dimension scores available.")
        return

    keys = list(dimensions.keys())
    for start in range(0, len(keys), 4):
        chunk = keys[start : start + 4]
        columns = st.columns(4)
        for column, key in zip(columns, chunk):
            dimension = dimensions[key]
            score = float(dimension.get("score", 50.0))
            text_colour, bar_colour = score_colour(score)
            change_html = delta_html(dimension.get("change"))

            signals = dimension.get("signals") or []
            sources = ", ".join(
                sorted({str(s.get("source", "")) for s in signals if s.get("source")})[:3]
            )
            missing = dimension.get("missing") or []
            missing_html = (
                f"<div class='eh-note'>missing: {', '.join(missing[:4])}</div>" if missing else ""
            )
            framework = dimension.get("framework") or {}
            citations = framework.get("citations") or []
            framework_html = ""
            if framework.get("name"):
                framework_html = (
                    f"<div class='eh-note'>judged against: {html.escape(str(framework['name']))}</div>"
                )
                if citations:
                    framework_html += (
                        f"<div class='eh-note'>{html.escape(str(citations[0]))}</div>"
                    )
            with column:
                st.markdown(
                    f"""
                    <div class="eh-card">
                      <div class="label">{dimension.get('label', key)}</div>
                      <div class="value" style="color:{text_colour};">{fmt_score(score)}<span style="font-size:.9rem;color:#64748b;">/100</span></div>
                      <div class="eh-bar"><div style="width:{max(2.0, min(100.0, score)):.0f}%;background:{bar_colour};"></div></div>
                      <div class="condition" style="margin-top:8px;">
                        {badge(str(dimension.get('condition', '')), tone_for_label(str(dimension.get('condition', ''))))}
                        {badge(str(dimension.get('direction', '')), tone_for_label(str(dimension.get('direction', ''))))}
                      </div>
                      <div class="meta">{change_html}</div>
                      <div class="meta">confidence {float(dimension.get('confidence', 0)) * 100:.0f}% · {len(signals)} signal(s)</div>
                      <div class="meta">as of {fmt_date(dimension.get('updated'))}</div>
                      {missing_html}
                      {framework_html}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )


def render_moving_panels(economy: dict[str, Any]) -> None:
    left, right = st.columns(2, gap="large")
    improving = economy.get("improving") or []
    deteriorating = economy.get("deteriorating") or []

    def _items(items: list[dict[str, Any]], empty: str) -> str:
        if not items:
            return f"<li>{empty}</li>"
        rendered = []
        for item in items:
            title = rich_text(str(item.get("dimension", item.get("label", ""))))
            detail = rich_text(str(item.get("detail", "")))
            evidence = rich_text(str(item.get("evidence", "")))
            rendered.append(
                f"<li><b>{title}</b> — {detail}"
                f"<div class='eh-muted'>{evidence}</div></li>"
            )
        return "".join(rendered)

    with left:
        st.markdown(
            "<div class='eh-panel'>"
            "<h4>What is improving?</h4>"
            f"<ul class='eh-list'>{_items(improving, 'No dimension is currently improving.')}</ul>"
            "</div>",
            unsafe_allow_html=True,
        )
    with right:
        st.markdown(
            "<div class='eh-panel'>"
            "<h4>What is deteriorating?</h4>"
            f"<ul class='eh-list'>{_items(deteriorating, 'No dimension is currently deteriorating.')}</ul>"
            "</div>",
            unsafe_allow_html=True,
        )


def render_risks(economy: dict[str, Any]) -> None:
    risks = economy.get("risks") or []
    st.markdown("### Major economic risks")
    if not risks:
        st.caption("No risks flagged by the current assessment.")
        return
    columns = [
        {"label": "Rank", "numeric": True, "align": "right"},
        {"label": "Risk"},
        {"label": "Severity"},
        {"label": "Assessment"},
        {"label": "Evidence"},
    ]
    rows = []
    for risk in risks:
        severity = str(risk.get("severity", ""))
        rows.append(
            [
                fmt_number(risk.get("rank"), kind="count"),
                rich_text(str(risk.get("title", ""))),
                badge(severity or "—", tone_for_label(severity)),
                rich_text(str(risk.get("detail", ""))),
                ", ".join(risk.get("indicators", []) or []) or "—",
            ]
        )
    st.markdown(
        f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No risks flagged.')}</div>",
        unsafe_allow_html=True,
    )


def render_usd_implication(economy: dict[str, Any], regime: dict[str, Any] | None) -> None:
    st.markdown("### USD fundamental implication")
    contributions = economy.get("usd_contributions") or {}
    if contributions:
        items = "".join(
            f"<li><b>{key.replace('_', ' ').title()}</b> — {fmt_points(value, signed=True)}</li>"
            for key, value in contributions.items()
        )
    else:
        items = "<li>No dimension contributions available.</li>"
    confidence = economy.get("usd_confidence", economy.get("confidence", 0))
    regime_line = ""
    if regime:
        regime_line = (
            f"<div class='eh-muted' style='margin-top:8px;'>"
            f"Regime engine: {regime.get('regime_label', '')} "
            f"({float(regime.get('regime_score', 0)):+.0f}), confidence "
            f"{float(regime.get('confidence', 0)) * 100:.0f}%"
            f"{' — insufficient data coverage' if regime.get('insufficient_data') else ''}</div>"
        )
    st.markdown(
        f"""
        <div class="eh-panel">
          <h4>Fundamentals versus the dollar</h4>
          <div style="margin-bottom:8px;">
            {badge(str(economy.get('usd_bias', 'NEUTRAL')), tone_for_label(str(economy.get('usd_bias', 'NEUTRAL'))))}
            <span class="eh-muted" style="margin-left:8px;">confidence {float(confidence) * 100:.0f}%</span>
          </div>
          <ul class="eh-list">{items}</ul>
          {regime_line}
          <div class="eh-muted" style="margin-top:8px;">
            Economic fundamentals are a structural view; they are not a forecast of the next DXY tick.
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_scarcity_panel(scarcity: dict[str, Any] | None) -> None:
    """The scarcity leg of the dollar, against the fundamentals leg.

    A strong dollar is not, by itself, a vote on the US economy: it can also be
    a scarcity premium.  This panel says which of the two is carrying it, and
    shows the observations the answer rests on.
    """
    if not scarcity:
        return

    verdict = str(scarcity.get("verdict", ""))
    scarcity_index = float(scarcity.get("scarcity_index", 50.0))
    fundamentals_index = float(scarcity.get("fundamentals_index", 50.0))
    gap = float(scarcity.get("gap", 0.0))
    tone = {
        "Scarcity-led": "warn",
        "Fundamentals-led": "good",
    }.get(verdict, "info")

    st.markdown("### USD scarcity: what is carrying the dollar?")
    st.caption(
        "The dollar's price is set by two forces: what the United States economy is doing, "
        "and how much dollar liquidity the world has to work with. A strong dollar is not, "
        "by itself, a vote on the US economy - it can also be a scarcity premium, and that "
        "premium is a liquidity phenomenon that tends to reverse when conditions ease."
    )

    left, right = st.columns([1, 1.6])
    with left:
        st.markdown(
            f"""
            <div class="eh-card">
              <div class="label">Scarcity leg</div>
              <div class="value">{scarcity_index:.0f}<span style="font-size:.9rem;color:#64748b;">/100</span></div>
              <div class="eh-bar"><div style="width:{max(2.0, min(100.0, scarcity_index)):.0f}%;background:#f59e0b;"></div></div>
              <div class="meta">liquidity pressure on the dollar</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with right:
        framework = scarcity.get("framework") or {}
        citations = framework.get("citations") or []
        framework_html = ""
        if framework.get("name"):
            framework_html = (
                f"<div class='eh-note'>judged against: {html.escape(str(framework['name']))}</div>"
            )
            if citations:
                framework_html += f"<div class='eh-note'>{html.escape(str(citations[0]))}</div>"
        st.markdown(
            f"""
            <div class="eh-card">
              <div class="label">Fundamentals leg</div>
              <div class="value">{fundamentals_index:.0f}<span style="font-size:.9rem;color:#64748b;">/100</span></div>
              <div class="eh-bar"><div style="width:{max(2.0, min(100.0, fundamentals_index)):.0f}%;background:#22c55e;"></div></div>
              <div class="meta">growth, inflation and labour - the liquidity pillar is excluded</div>
              <div class="meta" style="margin-top:6px;">gap {gap:+.1f} &middot; {html.escape(verdict)}</div>
              {framework_html}
            </div>
            """,
            unsafe_allow_html=True,
        )

    implication = str(scarcity.get("implication", ""))
    if implication:
        st.markdown(f"<div class='eh-note'>{html.escape(implication)}</div>", unsafe_allow_html=True)

    components = scarcity.get("components") or []
    if components:
        columns = [
            {"label": "Driver"},
            {"label": "Series"},
            {"label": "Latest", "numeric": True, "align": "right"},
            {"label": "Pressure", "numeric": True, "align": "right"},
            {"label": "Reading"},
            {"label": "Why it matters"},
        ]
        rows = [
            [
                str(component.get("label", "")),
                str(component.get("series_id", "")),
                fmt_number(component.get("value"), decimals=2),
                fmt_number(component.get("pressure"), kind="count"),
                badge(
                    str(component.get("reading", "")),
                    tone_for_label(str(component.get("reading", ""))),
                ),
                str(component.get("note", "")),
            ]
            for component in components
        ]
        st.markdown(
            f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No scarcity drivers stored.')}</div>",
            unsafe_allow_html=True,
        )

    confirmation = scarcity.get("confirmation") or []
    if confirmation:
        st.markdown("**Confirmation: what the price did**")
        st.caption(
            " · ".join(str(item.get("text", "")) for item in confirmation)
        )


def render_decision_terminal(
    economy: dict[str, Any] | None,
    regime: dict[str, Any] | None,
    scarcity: dict[str, Any] | None,
) -> None:
    """The decision in one place - and the printable document that carries it.

    The terminal answers questions in a browser; a decision has to be able to
    leave the building.  This view is the whole output on one screen, and the
    button below builds the same content as a printable PDF.
    """
    st.markdown("## Decision terminal")
    if economy is None:
        st.error(
            "The economic condition engine is unavailable, so the decision cannot be "
            "assembled. Run `python -m pytest tests -q` and check the analytics modules."
        )
        return

    score = float(economy.get("health_score", 50.0))
    regime_score = float((regime or {}).get("regime_score", 0.0))
    regime_label = str((regime or {}).get("regime_label", ""))
    scarcity_verdict = str((scarcity or {}).get("verdict", ""))
    scarcity_index = float((scarcity or {}).get("scarcity_index", 50.0))
    fundamentals_index = float((scarcity or {}).get("fundamentals_index", 50.0))

    cells = [
        ("Economic health score", fmt_score(score), str(economy.get("health_band", ""))),
        ("Overall condition", str(economy.get("condition", "")), str(economy.get("health_band", ""))),
        ("Economic direction", str(economy.get("direction", "")), f"momentum {float(economy.get('momentum', 0.0)):+.1f}"),
        ("Economic cycle", str(economy.get("cycle", "")), "past, present and forward"),
        ("Recession risk", str(economy.get("recession_risk", "")), "multi-indicator model"),
        ("USD regime", f"{regime_score:+.0f}", regime_label),
        ("USD fundamental bias", str(economy.get("usd_bias", "")), "the dollar's fundamentals"),
        (
            "USD scarcity",
            scarcity_verdict or "not assessed",
            f"liquidity {scarcity_index:.0f} vs fundamentals {fundamentals_index:.0f}",
        ),
    ]

    # The analyst stands beside the decision, as it does beside the scorecard
    # on the economic condition view: the decision terminal is the first
    # screen, and the analyst is part of it.
    read_column, dock_column = st.columns([1.7, 1.0], gap="large")
    with read_column:
        st.markdown(
            f"""
            <div class="eh-panel" style="padding:18px 20px;">
              <h4>The decision</h4>
              <div class="eh-facts">{"".join(
                  f"<div class='eh-fact'><div class='k'>{html.escape(key)}</div>"
                  f"<div class='v'>{html.escape(value)}</div>"
                  f"<div class='eh-muted' style='font-size:.72rem;'>{html.escape(sub)}</div></div>"
                  for key, value, sub in cells
              )}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("### What is true now, and what it rests on")
        st.markdown(
            f"<div class='eh-note'>The economy is assessed as "
            f"<strong>{html.escape(str(economy.get('condition', '')))}</strong> at a health score of "
            f"<strong>{fmt_score(score)}/100</strong> "
            f"({html.escape(str(economy.get('health_band', '')))}), moving "
            f"<strong>{html.escape(str(economy.get('direction', '')))}</strong>, with the cycle read "
            f"as <strong>{html.escape(str(economy.get('cycle', '')))}</strong> and recession risk "
            f"<strong>{html.escape(str(economy.get('recession_risk', '')))}</strong>. Each reading is "
            "judged against a framework distilled from the reference textbooks and states the data "
            "it rests on before the judgement that follows from it.</div>",
            unsafe_allow_html=True,
        )

        if scarcity:
            st.markdown(
                f"<div class='eh-note'>On the dollar: the scarcity leg reads "
                f"<strong>{scarcity_index:.0f}/100</strong> against a fundamentals leg of "
                f"<strong>{fundamentals_index:.0f}/100</strong> - the read is "
                f"<strong>{html.escape(scarcity_verdict)}</strong>. "
                f"{html.escape(str(scarcity.get('implication', '')))}</div>",
                unsafe_allow_html=True,
            )

    with dock_column:
        render_character_dock(economy)

    risks = economy.get("risks") or []
    if risks:
        st.markdown("### Ranked risks")
        columns = [
            {"label": "#"},
            {"label": "Risk"},
            {"label": "Severity"},
            {"label": "Supporting indicators"},
        ]
        rows = [
            [
                f"#{risk.get('rank')}",
                rich_text(str(risk.get("title", ""))),
                badge(str(risk.get("severity", "")), tone_for_label(str(risk.get("severity", "")))),
                str(", ".join(risk.get("indicators") or [])),
            ]
            for risk in risks
        ]
        st.markdown(
            f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No risks recorded.')}</div>",
            unsafe_allow_html=True,
        )

    if HAVE_CHARTS:
        st.divider()
        st.markdown("### The economic trend")
        db = Database(SETTINGS.db_path)
        try:
            db.init_schema()
            columns = st.columns(2)
            with columns[0]:
                st.plotly_chart(
                    charts.health_score_history(db, horizon="3Y"),
                    width="stretch",
                    config={"displaylogo": False, "responsive": True},
                )
            with columns[1]:
                st.plotly_chart(
                    charts.dimension_trends(db, horizon="3Y"),
                    width="stretch",
                    config={"displaylogo": False, "responsive": True},
                )
        finally:
            db.close()

    st.divider()
    st.markdown("### The printable decision terminal")
    st.caption(
        "The same content as a printable A4 document: the verdict, the narrative, the eight "
        "dimensions with the evidence and the citations behind them, the charts, the USD regime "
        "and the scarcity read, the release calendar, the data health and the analytical basis."
    )
    _render_decision_download()


#: The GUID of the shell's *Downloads* known folder.  The folder can be
#: redirected, so it is read from the shell rather than assumed to be
#: ``%USERPROFILE%\\Downloads``.
_DOWNLOADS_FOLDER_ID = "{374DE290-123F-4565-9164-39C4925E467B}"


def _downloads_folder() -> Path:
    """The user's real Downloads folder."""
    if os.name == "nt":
        try:
            import winreg

            key_path = (
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
            )
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                value, _ = winreg.QueryValueEx(key, _DOWNLOADS_FOLDER_ID)
            if value:
                return Path(os.path.expandvars(str(value)))
        except OSError:
            pass
    return Path.home() / "Downloads"


def _save_decision_pdf(source: Path) -> tuple[bool, str]:
    """Put the built document in the user's Downloads folder and open it.

    The desktop shell is a WebView2 surface, and a browser download can be
    awkward there, so this is the path that always works: the document is
    already on disk, it is copied where a download would have put it, and it
    is opened in the default PDF viewer so that it can be printed.

    Returns ``(ok, message)``; the message says exactly what happened and
    where the file is.
    """
    if not source.exists():
        return False, "The document was not written to disk."
    try:
        folder = _downloads_folder()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "decision_terminal.pdf"
        shutil.copyfile(source, target)
    except OSError as exc:
        target = source
        message = f"The document could not be copied to Downloads ({exc})."
    else:
        message = f"Saved to {target}."
    try:
        if os.name == "nt":
            os.startfile(str(target))  # noqa: S606 - the OS default PDF viewer
        else:
            webbrowser.open(target.as_uri())
    except Exception as exc:  # noqa: BLE001 - the file is saved either way
        return True, f"{message} It could not be opened automatically ({exc})."
    return True, f"{message} It is open in your PDF viewer."


def _render_decision_download() -> None:
    """Build the printable document on demand and put it in the user's hands.

    There are two ways out, because the desktop window and a browser behave
    differently.  The **Save to Downloads** button is the one that always
    works: it copies the document to the Downloads folder and opens it in the
    default PDF viewer.  The browser download button is kept for the case
    where the terminal is running in a browser.
    """
    if not HAVE_DECISION_REPORT:
        st.warning(
            "The decision terminal could not be loaded, so the printable document is "
            "unavailable: " + (IMPORT_ERRORS.get("decision terminal") or "unknown error")
        )
        return

    prepared = st.session_state.get("decision_pdf")
    if st.button(
        "Build the printable decision terminal",
        type="primary",
        help="Assemble the document and render it to PDF; this takes a few seconds.",
    ):
        with st.spinner("Building the decision terminal..."):
            try:
                payload = build_decision_terminal(str(SETTINGS.db_path), SETTINGS)
                pdf = render_decision_pdf(payload)
            except Exception as exc:  # noqa: BLE001 - a failure must be visible
                st.error(f"The document could not be built: {exc}")
                pdf = None
            else:
                target = ROOT / "data" / "decision_terminal.pdf"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(pdf)
                st.session_state["decision_pdf"] = pdf
                st.session_state["decision_pdf_stamp"] = payload.get("generated_at")
                prepared = pdf

    if prepared:
        stamp = st.session_state.get("decision_pdf_stamp", "")
        written = ROOT / "data" / "decision_terminal.pdf"
        save_column, download_column = st.columns([1, 1])
        with save_column:
            if st.button(
                "Save to Downloads and open (PDF)",
                type="primary",
                help=(
                    "Copy the document to your Downloads folder and open it in your "
                    "PDF viewer, ready to read or print."
                ),
            ):
                ok, message = _save_decision_pdf(written)
                if ok:
                    st.success(message)
                else:
                    st.error(message)
        with download_column:
            st.download_button(
                "Download in this browser (PDF)",
                data=prepared,
                file_name="decision_terminal.pdf",
                mime="application/pdf",
                help=(
                    "Downloads the file through the browser.  In the desktop window "
                    "use the save button instead."
                ),
            )
        st.caption(
            f"Built {stamp}. The document is also at `{written}`."
        )


def render_regime_section(regime: dict[str, Any] | None, cross: dict[str, Any] | None) -> None:
    st.markdown("## USD regime engine")
    if not regime:
        st.info("The regime engine is not available.")
        return

    pillars = regime.get("pillars") or {}
    columns = st.columns(len(pillars) or 4)
    for column, (key, pillar) in zip(columns, pillars.items()):
        score = float(pillar.get("score", 50.0))
        regime_score = float(pillar.get("regime_score", 0.0))
        text_colour, bar_colour = score_colour(score)
        framework = pillar.get("framework") or {}
        citations = framework.get("citations") or []
        framework_html = ""
        if framework.get("name"):
            framework_html = (
                f"<div class='eh-note'>judged against: {html.escape(str(framework['name']))}</div>"
            )
            if citations:
                framework_html += f"<div class='eh-note'>{html.escape(str(citations[0]))}</div>"
        with column:
            st.markdown(
                f"""
                <div class="eh-card">
                  <div class="label">{pillar.get('label', key)}</div>
                  <div class="value" style="color:{text_colour};">{fmt_score(score)}<span style="font-size:.9rem;color:#64748b;">/100</span></div>
                  <div class="eh-bar"><div style="width:{max(2.0, min(100.0, score)):.0f}%;background:{bar_colour};"></div></div>
                  <div class="meta">regime contribution {regime_score:+.0f}</div>
                  <div class="meta">coverage {float(pillar.get('coverage', 0)) * 100:.0f}%</div>
                  {framework_html}
                </div>
                """,
                unsafe_allow_html=True,
            )

    # The regime carries the attribution: which leg is carrying the dollar.
    attribution = regime.get("scarcity") or {}
    if attribution.get("verdict"):
        st.markdown(
            f"<div class='eh-note'><strong>What is carrying the dollar: "
            f"{html.escape(str(attribution.get('verdict')))}.</strong> "
            f"{html.escape(str(attribution.get('observed', '')))} "
            f"Liquidity pressure {float(attribution.get('scarcity_index', 50.0)):.0f}/100 "
            f"against a fundamentals leg of "
            f"{float(attribution.get('fundamentals_index', 50.0)):.0f}/100, "
            f"a gap of {float(attribution.get('gap', 0.0)):+.1f}.</div>",
            unsafe_allow_html=True,
        )

    notes = regime.get("notes") or []
    if notes:
        for note in notes[:6]:
            st.markdown(f"<div class='eh-note'>• {note}</div>", unsafe_allow_html=True)

    drivers = regime.get("drivers") or []
    if drivers:
        st.markdown("**Top regime drivers**")
        columns = [
            {"label": "Driver"},
            {"label": "Pillar"},
            {"label": "Direction"},
            {"label": "Normalised", "numeric": True, "align": "right"},
            {"label": "Evidence"},
        ]
        rows = [
            [
                rich_text(str(driver.get("label", ""))),
                str(driver.get("pillar", "")),
                badge(str(driver.get("direction", "")), tone_for_label(str(driver.get("direction", "")))),
                fmt_number(driver.get("normalised"), decimals=2),
                rich_text(str(driver.get("detail", ""))),
            ]
            for driver in drivers
        ]
        st.markdown(
            f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No drivers recorded.')}</div>",
            unsafe_allow_html=True,
        )

    if cross:
        st.markdown("## Cross-asset intelligence")
        signals = cross.get("signals") or []
        if signals:
            columns = [
                {"label": "Relationship"},
                {"label": "Status"},
                {"label": "Reading"},
                {"label": "Strength", "numeric": True, "align": "right"},
            ]
            rows = [
                [
                    rich_text(str(signal.get("label", ""))),
                    badge(str(signal.get("status", "")), tone_for_label(str(signal.get("status", "")))),
                    rich_text(str(signal.get("detail", ""))),
                    fmt_number(signal.get("strength"), decimals=2),
                ]
                for signal in signals
            ]
            st.markdown(
                f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No relationships evaluated.')}</div>",
                unsafe_allow_html=True,
            )

        divergences = cross.get("divergences") or []
        if divergences:
            st.markdown("### Fundamental versus market divergences")
            for divergence in divergences:
                st.markdown(
                    f"""
                    <div class="eh-panel" style="margin-bottom:8px;">
                      <h4>{rich_text(str(divergence.get('title', '')))}</h4>
                      <div style="font-size:.87rem;">{rich_text(str(divergence.get('detail', '')))}</div>
                      <div class="eh-muted" style="margin-top:6px;">
                        fundamentals: {rich_text(str(divergence.get('fundamentals', '')))} · market: {rich_text(str(divergence.get('market', '')))}
                      </div>
                      <div class="eh-muted">{rich_text(str(divergence.get('interpretation', '')))}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        missing = cross.get("missing_feeds") or []
        if missing:
            st.markdown("**Unavailable or stale market feeds**")
            columns = [
                {"label": "Feed"},
                {"label": "Reason"},
                {"label": "Last observation", "nowrap": True},
            ]
            rows = [
                [
                    str(item.get("proxy_for") or "—"),
                    rich_text(str(item.get("reason", ""))),
                    fmt_datetime(item.get("last_observation")),
                ]
                for item in missing
            ]
            st.markdown(
                f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No missing feeds reported.')}</div>",
                unsafe_allow_html=True,
            )


def _event_rows(events: Sequence[dict[str, Any]], limit: int = 40) -> str:
    """The release table: one row per event, one formatting vocabulary."""
    impact_tones = {"high": "bad", "medium": "warn", "low": "flat"}
    bias_labels = {
        "bullish_usd": "BEAT ▲",
        "bearish_usd": "MISS ▼",
        "inline": "INLINE ●",
    }
    columns = [
        {"label": "Release (UTC)", "nowrap": True},
        {"label": "Impact"},
        {"label": "Event"},
        {"label": "Actual", "numeric": True, "align": "right"},
        {"label": "Forecast", "numeric": True, "align": "right"},
        {"label": "Previous", "numeric": True, "align": "right"},
        {"label": "Surprise", "numeric": True, "align": "right"},
        {"label": "Surprise %", "numeric": True, "align": "right"},
        {"label": "USD bias"},
        {"label": "Source"},
    ]

    rows = []
    for event in events[:limit]:
        impact = str(event.get("impact") or "").lower()
        bias = str(event.get("polarity_signal") or "")
        stamp = fmt_datetime(event.get("release_time_utc"))
        surprise_pct = event.get("surprise_pct")
        rows.append(
            [
                stamp,
                badge(
                    (impact or "unknown").upper(),
                    impact_tones.get(impact, "flat"),
                ),
                rich_text(str(event.get("event_name") or "")),
                fmt_number(event.get("actual"), kind="amount"),
                fmt_number(event.get("forecast"), kind="amount"),
                fmt_number(event.get("previous"), kind="amount"),
                fmt_number(event.get("surprise"), kind="amount", signed=True),
                fmt_pct(surprise_pct, signed=True) if surprise_pct is not None else "—",
                badge(
                    bias_labels.get(bias, "PENDING –"),
                    {
                        "bullish_usd": "good",
                        "bearish_usd": "bad",
                        "inline": "flat",
                    }.get(bias, "flat"),
                ),
                rich_text(str(event.get("source") or "")),
            ]
        )
    return rows_to_html(columns, rows, empty="No events match the filter.")


def render_calendar(snapshot: dict[str, Any]) -> None:
    st.markdown("## Release calendar terminal")
    events = snapshot.get("events", [])
    controls = st.columns(4)
    currency = controls[0].selectbox("Currency", ["USD", "ALL"], index=0)
    impact = controls[1].selectbox("Impact", ["All", "High", "Medium", "Low"], index=0)
    status = controls[2].selectbox("Status", ["All", "released", "upcoming"], index=0)
    bias = controls[3].selectbox("USD bias", ["All", "bullish_usd", "bearish_usd", "inline"], index=0)

    filtered = events
    if currency != "ALL":
        filtered = [e for e in filtered if (e.get("currency") or "").upper() == currency]
    if impact != "All":
        filtered = [e for e in filtered if (e.get("impact") or "").lower() == impact]
    if status != "All":
        filtered = [e for e in filtered if e.get("status") == status]
    if bias != "All":
        filtered = [e for e in filtered if e.get("polarity_signal") == bias]

    released = sorted(
        [e for e in filtered if e.get("status") == "released"],
        key=lambda e: e.get("release_time_utc") or "",
        reverse=True,
    )
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    upcoming = sorted(
        [e for e in filtered if e.get("status") == "upcoming" and (e.get("release_time_utc") or "") >= now],
        key=lambda e: e.get("release_time_utc") or "",
    )

    summary_columns = st.columns(4)
    summary_columns[0].markdown(
        f"<div class='eh-card'><div class='label'>Matching events</div>"
        f"<div class='value'>{fmt_number(len(filtered), kind='count')}</div>"
        f"<div class='meta'>{fmt_number(len(released), kind='count')} released · "
        f"{fmt_number(len(upcoming), kind='count')} upcoming</div></div>",
        unsafe_allow_html=True,
    )
    summary_columns[1].markdown(
        "<div class='eh-card'><div class='label'>Filters</div>"
        f"<div class='value' style='font-size:1.05rem;'>{currency} · {impact} · {status} · {bias}</div>"
        "<div class='meta'>applied to the stored event history</div></div>",
        unsafe_allow_html=True,
    )
    summary_columns[2].markdown(
        "<div class='eh-card'><div class='label'>Next release</div>"
        f"<div class='value' style='font-size:1.05rem;'>"
        f"{fmt_datetime(upcoming[0].get('release_time_utc')) if upcoming else '—'}</div>"
        f"<div class='meta'>{rich_text(str(upcoming[0].get('event_name', ''))) if upcoming else 'no upcoming event in range'}</div></div>",
        unsafe_allow_html=True,
    )
    last_sync = (snapshot.get("stats") or {}).get("last_sync") or {}
    summary_columns[3].markdown(
        "<div class='eh-card'><div class='label'>Last sync</div>"
        f"<div class='value' style='font-size:1.05rem;'>{fmt_datetime(last_sync.get('finished_at'))}</div>"
        f"<div class='meta'>{str(last_sync.get('mode') or 'n/a')} · {fmt_age(last_sync.get('finished_at'))}</div></div>",
        unsafe_allow_html=True,
    )
    st.divider()

    tab_released, tab_upcoming = st.tabs([f"Just released ({len(released)})", f"Upcoming ({len(upcoming)})"])
    with tab_released:
        if released:
            st.markdown(
                "<div class='eh-panel eh-panel-light' style='background:#fff;border-color:#e3e6ea;'>"
                + _event_rows(released)
                + "</div>",
                unsafe_allow_html=True,
            )
        else:
            st.caption("No released events match the filter.")
    with tab_upcoming:
        if upcoming:
            st.markdown(
                "<div class='eh-panel eh-panel-light' style='background:#fff;border-color:#e3e6ea;'>"
                + _event_rows(upcoming)
                + "</div>",
                unsafe_allow_html=True,
            )
        else:
            st.caption("No upcoming events match the filter.")


def render_research(snapshot: dict[str, Any]) -> None:
    st.markdown("## Historical research")
    if not HAVE_CHARTS:
        st.info(
            "The chart engine is not available"
            + (f" - {IMPORT_ERRORS.get('charts')}" if IMPORT_ERRORS.get("charts") else "")
        )
        return

    selector = st.columns([2, 1, 1])
    choice = selector[0].selectbox(
        "Chart",
        [
            "Headline CPI vs Core PCE",
            "Real GDP vs real consumption",
            "M2 money supply vs DXY",
            "Fed funds rate vs DXY",
            "US Treasury curve (2Y / 10Y / spread)",
            "Recession risk indicators",
            "Economic surprise history",
            "USD regime timeline",
            "Economic health score history",
            "Eight dimension trends",
            "Event study: surprises vs the dollar",
            "Custom macro series",
        ],
    )
    horizon = selector[1].selectbox("Horizon", ["3M", "6M", "1Y", "3Y", "5Y", "MAX"], index=2)
    export = selector[2].checkbox("Prepare CSV export", value=False)

    db = Database(SETTINGS.db_path)
    try:
        db.init_schema()
        selected_series: list[str] = []
        rebase = False
        if choice == "Custom macro series":
            available = [sid for sid in db.all_macro_series_ids() if sid]
            labels = {
                sid: f"{FRED_LABELS.get(sid, sid)}  ·  {sid}" for sid in available
            }
            picked = st.multiselect(
                "Series",
                options=available,
                default=[sid for sid in ("CPIAUCSL", "PCEPILFE", "UNRATE", "FEDFUNDS") if sid in available][:4],
                format_func=lambda sid: labels.get(sid, sid),
                help="Only the selected series are plotted; the axes, the legend and the tooltips follow.",
            )
            selected_series = list(picked)
            rebase = st.checkbox(
                "Rebase to 100 at the first observation",
                value=False,
                help="Makes series with different units comparable on one axis.",
            )
            if not selected_series:
                st.info("Pick at least one series to plot.")
                return

        if choice == "Headline CPI vs Core PCE":
            figure = charts.cpi_vs_core_pce(db, horizon=horizon)
        elif choice == "Real GDP vs real consumption":
            figure = charts.gdp_vs_consumption(db, horizon=horizon)
        elif choice == "M2 money supply vs DXY":
            figure = charts.m2_vs_dxy(db, horizon=horizon)
        elif choice == "Fed funds rate vs DXY":
            figure = charts.fedfunds_vs_dxy(db, horizon=horizon)
        elif choice == "US Treasury curve (2Y / 10Y / spread)":
            figure = charts.curve_figure(db, horizon=horizon)
        elif choice == "Recession risk indicators":
            figure = charts.recession_indicator_history(db, horizon=horizon)
        elif choice == "Economic surprise history":
            figure = charts.surprise_history(db, horizon=horizon)
        elif choice == "USD regime timeline":
            figure = charts.regime_timeline(db, horizon=horizon)
        elif choice == "Economic health score history":
            figure = charts.health_score_history(db, horizon=horizon)
        elif choice == "Eight dimension trends":
            figure = charts.dimension_trends(db, horizon=horizon)
        elif choice == "Custom macro series":
            figure = charts.series_figure(
                db,
                selected_series,
                title="Selected macro series",
                y_title="Index (first = 100)" if rebase else "Stored observation",
                subtitle=f"Window: {horizon} · {len(selected_series)} series",
                horizon=horizon,
                rebase=rebase,
            )
        else:
            figure = charts.event_study_figure(db, horizon=horizon)

        figure.update_layout(xaxis_rangeslider_visible=False)
        st.plotly_chart(
            figure,
            width="stretch",
            config={"displaylogo": False, "responsive": True},
        )
        st.caption(
            f"Window: {horizon} · every plotted point is a stored observation inside that "
            "window; the axes, the legend and the tooltips are rebuilt for it."
        )

        if export:
            rows = charts.figure_to_csv_rows(figure)
            if rows:
                st.download_button(
                    "Download chart data (CSV)",
                    data=pd.DataFrame(rows).to_csv(index=False).encode("utf-8"),
                    file_name=f"{choice.lower().replace(' ', '_')}_{horizon.lower()}.csv",
                    mime="text/csv",
                )
    finally:
        db.close()

    st.markdown("### Historical assessments")
    db = Database(SETTINGS.db_path)
    try:
        db.init_schema()
        history = (
            db.economic_assessment_history(limit=30)
            if hasattr(db, "economic_assessment_history")
            else []
        )
        if history:
            columns = [
                {"label": "Generated", "nowrap": True},
                {"label": "Health score", "numeric": True, "align": "right"},
                {"label": "Band"},
                {"label": "Condition"},
                {"label": "Direction"},
                {"label": "Cycle"},
                {"label": "Recession risk"},
                {"label": "USD bias"},
            ]
            rows = [
                [
                    fmt_datetime(row.get("generated_at")),
                    fmt_score(row.get("health_score")),
                    str(row.get("health_band") or "—"),
                    badge(str(row.get("condition") or "—"), tone_for_label(str(row.get("condition") or ""))),
                    badge(str(row.get("direction") or "—"), tone_for_label(str(row.get("direction") or ""))),
                    str(row.get("cycle") or "—"),
                    str(row.get("recession_risk") or "—"),
                    str(row.get("usd_bias") or "—"),
                ]
                for row in history
            ]
            st.markdown(
                f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No stored assessments.')}</div>",
                unsafe_allow_html=True,
            )
        else:
            st.caption("No stored assessments yet - they are written on every assessment run.")
    finally:
        db.close()


def render_health(snapshot: dict[str, Any], quality: dict[str, Any] | None) -> None:
    st.markdown("## Data health & system observability")
    if quality:
        status = str(quality.get("system_status", "UNKNOWN"))
        st.markdown(
            f"<div class='eh-panel'><h4>System status</h4>"
            f"{badge(status, tone_for_label(status))}"
            f"<div class='eh-muted' style='margin-top:8px;'>"
            f"{len(quality.get('stale_series', []))} stale series · "
            f"{len(quality.get('missing_series', []))} missing series · "
            f"{len(quality.get('revised_series', []))} revised series · "
            f"{quality.get('calendar_duplicates', 0)} duplicate calendar events</div></div>",
            unsafe_allow_html=True,
        )

        series = quality.get("series") or []
        if series:
            columns = [
                {"label": "Series"},
                {"label": "Title"},
                {"label": "Tier"},
                {"label": "Latest", "numeric": True, "align": "right"},
                {"label": "Obs date", "nowrap": True},
                {"label": "Change", "numeric": True, "align": "right"},
                {"label": "% change", "numeric": True, "align": "right"},
                {"label": "Staleness (d)", "numeric": True, "align": "right"},
                {"label": "Status"},
                {"label": "Revisions", "numeric": True, "align": "right"},
            ]
            rows = [
                [
                    str(row.get("series_id") or "—"),
                    rich_text(str(row.get("title") or "—")),
                    str(row.get("tier") or "—"),
                    fmt_number(row.get("latest_value"), kind="amount"),
                    fmt_date(row.get("latest_obs_date")),
                    fmt_number(row.get("absolute_change"), kind="amount", signed=True),
                    fmt_pct(row.get("percent_change"), signed=True),
                    fmt_number(row.get("staleness_days"), kind="count"),
                    badge(
                        str(row.get("status") or "UNKNOWN"),
                        tone_for_label(str(row.get("status") or "")),
                    ),
                    fmt_number(row.get("revision_count"), kind="count"),
                ]
                for row in series
            ]
            st.markdown(
                f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No series metadata.')}</div>",
                unsafe_allow_html=True,
            )
        for note in quality.get("notes") or []:
            st.markdown(f"<div class='eh-note'>• {note}</div>", unsafe_allow_html=True)

    render_framework_coverage(quality)

    st.markdown("### Recent sync runs")
    runs = snapshot.get("runs") or []
    if runs:
        columns = [
            {"label": "Mode"},
            {"label": "Started", "nowrap": True},
            {"label": "Finished", "nowrap": True},
            {"label": "Status"},
            {"label": "New obs", "numeric": True, "align": "right"},
            {"label": "Revisions", "numeric": True, "align": "right"},
            {"label": "Events", "numeric": True, "align": "right"},
            {"label": "Released", "numeric": True, "align": "right"},
            {"label": "Alerts", "numeric": True, "align": "right"},
        ]
        rows = [
            [
                str(run.get("mode") or "—"),
                fmt_datetime(run.get("started_at")),
                fmt_datetime(run.get("finished_at")),
                badge(str(run.get("status") or "—"), tone_for_label(str(run.get("status") or ""))),
                fmt_number(run.get("new_observations"), kind="count"),
                fmt_number(run.get("revised_observations"), kind="count"),
                fmt_number(run.get("inserted_events"), kind="count"),
                fmt_number(run.get("newly_released"), kind="count"),
                fmt_number(run.get("alerts_sent"), kind="count"),
            ]
            for run in runs
        ]
        st.markdown(
            f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No sync runs recorded.')}</div>",
            unsafe_allow_html=True,
        )

    webhooks = snapshot.get("webhooks") or []
    if webhooks:
        st.markdown("### Webhook deliveries")
        columns = [
            {"label": "Created", "nowrap": True},
            {"label": "Event"},
            {"label": "Channel"},
            {"label": "Status"},
            {"label": "HTTP", "numeric": True, "align": "right"},
            {"label": "Error"},
        ]
        rows = [
            [
                fmt_datetime(row.get("created_at")),
                rich_text(str(row.get("event_name") or "—")),
                str(row.get("channel") or "—"),
                badge(str(row.get("status") or "—"), tone_for_label(str(row.get("status") or ""))),
                fmt_number(row.get("http_code"), kind="count"),
                rich_text(str(row.get("error") or "")) or "—",
            ]
            for row in webhooks
        ]
        st.markdown(
            f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No webhook deliveries.')}</div>",
            unsafe_allow_html=True,
        )


def render_framework_coverage(quality: dict[str, Any] | None) -> None:
    """Show which framework readings the stored data can actually support.

    Every framework names the series it needs.  This table compares those
    requirements with the series the terminal holds, so a data gap is stated
    as the reading it prevents rather than as a bare missing-series count.
    """
    if not HAVE_FRAMEWORKS:
        return
    from analytics.frameworks import indicator_coverage

    library = framework_library()
    available = [
        str(row.get("series_id") or "")
        for row in (quality or {}).get("series") or []
        if row.get("series_id")
    ]
    coverage = indicator_coverage(available, library=library)
    if not coverage:
        return

    held = len({series_id for series_id in available if series_id})
    complete = sum(1 for entry in coverage if entry["status"] == "complete")
    partial = sum(1 for entry in coverage if entry["status"] == "partial")
    uncovered = sum(1 for entry in coverage if entry["status"] == "uncovered")

    st.markdown("### Framework coverage")
    st.caption(
        "The reference frameworks each name the series they need. A framework can only "
        "judge a dimension from the evidence held, so a framework marked *partial* or "
        "*uncovered* cannot support the reading it governs until the missing series are "
        f"stored. {complete} of {len(coverage)} frameworks are fully covered by the "
        f"{held} series held locally."
    )
    columns = [
        {"label": "Framework"},
        {"label": "Dimension"},
        {"label": "Required", "numeric": True, "align": "right"},
        {"label": "Held", "numeric": True, "align": "right"},
        {"label": "Missing series"},
        {"label": "Status"},
    ]
    rows = []
    for entry in coverage:
        missing = ", ".join(entry["missing"]) or "—"
        status = entry["status"]
        tone = {"complete": "good", "partial": "warn", "uncovered": "bad"}.get(status, "flat")
        rows.append(
            [
                rich_text(str(entry["name"])),
                str(entry["dimension"] or "cross-cutting"),
                str(len(entry["required"])),
                str(len(entry["present"])),
                rich_text(missing),
                badge(status.upper(), tone),
            ]
        )
    st.markdown(
        f"<div class='eh-table-wrap'>{rows_to_html(columns, rows, empty='No frameworks loaded.')}</div>",
        unsafe_allow_html=True,
    )
    if partial or uncovered:
        st.markdown(
            f"<div class='eh-note'>• {partial} framework(s) are only partly covered and "
            f"{uncovered} have none of their indicators stored; the assessments they "
            "govern say so rather than reporting a neutral reading.</div>",
            unsafe_allow_html=True,
        )


def render_framework_note(scopes: Sequence[str], heading: str) -> None:
    """Show the frameworks that govern the readings on this page.

    Every page of the terminal reads the stored data through a framework, so
    the framework is stated on the page itself rather than only in the
    assessment.
    """
    if not HAVE_FRAMEWORKS:
        return
    library = framework_library()
    frameworks: list[Any] = []
    seen: set[str] = set()
    for scope in scopes:
        for framework in library.for_scope(scope):
            if framework.id in seen:
                continue
            seen.add(framework.id)
            frameworks.append(framework)
    if not frameworks:
        return
    with st.expander(f"{heading} ({len(frameworks)})", expanded=False):
        for framework in frameworks:
            st.markdown(f"**{framework.name}**")
            st.caption(framework.question)
            citations = library.resolved_citations(framework)
            if citations:
                st.markdown(
                    "Source: " + " · ".join(citation.render() for citation in citations[:3])
                )


def render_reference_library() -> None:
    """The evaluation tool set: the textbooks and the frameworks drawn from them.

    This is the machinery the terminal judges with, shown so that a reader can
    see which framework governs which reading and open the page it came from.
    """
    st.markdown("## Reference library & analytical basis")
    if not HAVE_FRAMEWORKS:
        st.warning(
            "The reference framework catalogue could not be loaded, so the assessments "
            "above carry no theoretical basis: "
            + (IMPORT_ERRORS.get("reference frameworks") or "unknown error")
        )
        return

    library = framework_library()
    discipline = library.catalogue.get("discipline", {}) or {}

    st.markdown(f"### {discipline.get('name', 'Analytical discipline')}")
    st.caption(discipline.get("purpose", ""))
    for step in discipline.get("steps", []) or []:
        st.markdown(
            f"**{step.get('id', '').capitalize()}** — {step.get('statement', '')}"
        )

    st.divider()
    st.markdown("### Textbooks")
    for book_id, book in (library.books or {}).items():
        st.markdown(f"**{book.get('title', book_id)}**")
        authors = ", ".join(book.get("authors") or [])
        st.caption(
            f"{authors} · {book.get('edition', '')} · {book.get('publisher', '')} "
            f"({book.get('year', '')}) · ISBN {book.get('isbn', '')} · "
            f"{book.get('page_count', 0)} pages · `{book.get('file', '')}`"
        )

    st.divider()
    st.markdown("### Frameworks")
    st.caption(
        "Each framework states the question it asks of a block of data, the mechanism "
        "behind it, the rules that turn observations into a judgement, and the pages it "
        "comes from."
    )
    from analytics.frameworks import DIMENSIONS

    grouped: dict[str, list[Any]] = {}
    for dimension in DIMENSIONS:
        frameworks = library.for_dimension(dimension)
        if frameworks:
            grouped[dimension] = frameworks
    # The frameworks that carry no dimension cut across all of them: the cycle
    # classification, the surprise engine, the dollar's fundamentals and the
    # mechanics of long-run growth.
    cross = [framework for framework in library.frameworks.values() if not framework.dimension]
    if cross:
        grouped["Cross-cutting"] = cross

    for label, frameworks in grouped.items():
        with st.expander(f"{label} — {len(frameworks)} framework(s)", expanded=False):
            for framework in frameworks:
                st.markdown(f"**{framework.name}**")
                st.caption(framework.question)
                st.markdown(f"*{framework.mechanism}*")
                for rule in framework.rules:
                    st.markdown(f"- {rule.statement}")
                citations = library.resolved_citations(framework)
                if citations:
                    st.markdown("**Source**")
                    for citation in citations:
                        st.markdown(f"- {citation.render()}")
                horizons = framework.horizons or {}
                if horizons:
                    st.markdown("**Horizons**")
                    for horizon in ("past", "present", "future"):
                        if horizons.get(horizon):
                            st.markdown(f"- *{horizon.capitalize()}* — {horizons[horizon]}")


def run_sync(mode: str) -> None:
    from pipelines.sync_hub import sync_calendar, sync_macro, sync_market

    db = Database(SETTINGS.db_path)
    try:
        db.init_schema()
        if mode == "macro":
            sync_macro(db, SETTINGS, export=SETTINGS.export_parquet)
        elif mode == "market":
            sync_market(db, SETTINGS)
        else:
            sync_calendar(db, SETTINGS)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    st.markdown(THEME_CSS, unsafe_allow_html=True)

    with st.sidebar:
        st.markdown("### Terminal")
        view = st.radio(
            "View",
            [
                "Decision Terminal",
                "Economic Condition",
                "USD Regime & Cross-Asset",
                "Release Calendar",
                "Historical Research",
                "Data Health",
                "Reference Library",
            ],
            index=0,
        )
        st.divider()
        st.markdown("### Sync")
        col_a, col_b = st.columns(2)
        with col_a:
            if st.button("Calendar", width="stretch", help="Poll the live release calendar"):
                with st.spinner("Polling the release calendar..."):
                    run_sync("calendar")
                for fn in (load_all, load_economy, load_regime, load_cross_asset, load_quality):
                    fn.clear()
                st.rerun()
        with col_b:
            if st.button("Macro", width="stretch", help="Refresh the FRED macro layer"):
                with st.spinner("Pulling FRED series..."):
                    run_sync("macro")
                for fn in (load_all, load_economy, load_regime, load_cross_asset, load_quality):
                    fn.clear()
                st.rerun()
        st.divider()
        st.caption(f"Database: `{SETTINGS.db_path}`")
        st.caption(
            "Alerts: "
            + (f"`{SETTINGS.webhook_url}`" if SETTINGS.webhook_url else "disabled (no WEBHOOK_URL)")
        )

    snapshot = load_all(str(SETTINGS.db_path))
    render_header(snapshot)

    # The 3D analyst dock reacts to the assessment, so publish it on every
    # pass - not only on the page that shows the character.
    publish_character_state(load_economy(str(SETTINGS.db_path)))

    if IMPORT_ERRORS:
        # A missing analytics module must be visible: an empty page that looks
        # like "no data" is worse than one that says what failed to load.
        st.warning(
            "Some analytical modules could not be loaded, so those sections are "
            "incomplete: "
            + " · ".join(f"**{name}** ({reason})" for name, reason in IMPORT_ERRORS.items())
        )

    if view == "Decision Terminal":
        render_decision_terminal(
            load_economy(str(SETTINGS.db_path)),
            load_regime(str(SETTINGS.db_path)),
            load_scarcity(str(SETTINGS.db_path)),
        )
    elif view == "Economic Condition":
        economy = load_economy(str(SETTINGS.db_path))
        regime = load_regime(str(SETTINGS.db_path))
        if economy is None:
            st.error(
                "The economic condition engine is unavailable - run "
                "`python -m pytest tests -q` and check the analytics modules."
            )
        else:
            render_condition_hero(economy, regime)
            st.divider()
            render_executive_summary(economy)
            st.divider()
            render_dimension_cards(economy)
            st.divider()
            render_moving_panels(economy)
            st.divider()
            render_risks(economy)
            st.divider()
            render_usd_implication(economy, regime)
            render_framework_note(
                ["composite", "cycle"], "Framework for the economic condition readings"
            )
            if HAVE_CHARTS:
                st.divider()
                st.markdown("### Economic trend")
                horizon = st.selectbox(
                    "Trend horizon",
                    ["3M", "6M", "1Y", "3Y", "5Y", "MAX"],
                    index=2,
                    key="trend_horizon",
                    help="The window is applied to the stored assessments themselves, so both "
                    "charts rescale to exactly what is on screen.",
                )
                db = Database(SETTINGS.db_path)
                try:
                    db.init_schema()
                    columns = st.columns(2)
                    with columns[0]:
                        st.plotly_chart(
                            charts.health_score_history(db, horizon=horizon),
                            width="stretch",
                            config={"displaylogo": False, "responsive": True},
                        )
                    with columns[1]:
                        st.plotly_chart(
                            charts.dimension_trends(db, horizon=horizon),
                            width="stretch",
                            config={"displaylogo": False, "responsive": True},
                        )
                finally:
                    db.close()
    elif view == "USD Regime & Cross-Asset":
        render_regime_section(load_regime(str(SETTINGS.db_path)), load_cross_asset(str(SETTINGS.db_path)))
        render_scarcity_panel(load_scarcity(str(SETTINGS.db_path)))
        render_framework_note(
            ["usd"], "Framework for the USD regime: the dollar's fundamentals"
        )
        if HAVE_CHARTS:
            st.divider()
            horizon = st.selectbox(
                "Chart horizon",
                ["3M", "6M", "1Y", "3Y", "5Y", "MAX"],
                index=2,
                key="regime_horizon",
            )
            db = Database(SETTINGS.db_path)
            try:
                db.init_schema()
                columns = st.columns(2)
                with columns[0]:
                    st.plotly_chart(
                        charts.fedfunds_vs_dxy(db, horizon=horizon),
                        width="stretch",
                        config={"displaylogo": False, "responsive": True},
                    )
                with columns[1]:
                    st.plotly_chart(
                        charts.curve_figure(db, horizon=horizon),
                        width="stretch",
                        config={"displaylogo": False, "responsive": True},
                    )
            finally:
                db.close()
    elif view == "Release Calendar":
        render_calendar(snapshot)
        render_framework_note(
            ["surprise"], "Framework for the release calendar: surprises and expectations"
        )
    elif view == "Historical Research":
        render_research(snapshot)
        render_framework_note(
            ["composite", "cycle"], "Framework for the historical research charts"
        )
    elif view == "Reference Library":
        render_reference_library()
    else:
        render_health(snapshot, load_quality(str(SETTINGS.db_path)))


if __name__ == "__main__":
    main()
