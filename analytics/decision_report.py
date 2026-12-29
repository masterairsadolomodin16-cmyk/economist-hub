"""The Decision Terminal: the whole output of the terminal as one document.

The terminal answers questions in a browser.  A decision, though, has to be
able to leave the building: it has to be printable, it has to carry its charts,
and it has to carry the evidence and the sources that justify every number in
it.  This module builds that document.

It does three things:

1. **Assemble.**  :func:`build_decision_terminal` reads the stored database and
   collects the economic assessment, the USD regime, the scarcity read, the
   release calendar, the data health, the framework catalogue and the charts
   into one payload.  Nothing is computed twice and nothing is invented: every
   figure in the payload is one the engine already produced.

2. **Lay out.**  :func:`render_decision_html` turns the payload into a single,
   self-contained HTML page - print stylesheet, running header and footer,
   table of contents with working internal links, the charts as embedded
   images.

3. **Print.**  :func:`render_decision_pdf` runs the local browser in headless
   mode over that page and returns the PDF bytes.  The browser is the same
   engine the terminal runs in, so the document and the screen agree.

The charts are the terminal's own Plotly figures, re-coloured for paper
(light background, dark ink) and exported as images, so the printed document
carries exactly the series that are on the screen - never a redrawn version of
them.
"""

from __future__ import annotations

import base64
import html
import json
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from config import Settings, get_settings
from db.database import Database

from analytics import charts
from analytics.data_quality import assess_data_quality
from analytics.economic_condition import analyze_economy, report_score
from analytics.frameworks import get_library, indicator_coverage
from analytics.usd_regime import compute_regime
from analytics.usd_scarcity import compute_scarcity

ROOT = Path(__file__).resolve().parent.parent

#: Where the browsers that can print a page to PDF are usually installed.
BROWSER_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

#: The print palette.  The terminal is dark; paper is not, so the same figures
#: are re-inked before they are printed.
PRINT_INK = {
    "text": "#0f172a",
    "muted": "#475569",
    "grid": "rgba(148,163,184,0.22)",
    "axis": "#94a3b8",
}

#: The charts the document carries, in the order they appear.
REPORT_CHARTS: tuple[tuple[str, str, str], ...] = (
    ("health_score_history", "Economic health score", "The headline score, against its own history."),
    ("dimension_trends", "The eight dimensions", "Each dimension's score over the same window."),
    ("fedfunds_vs_dxy", "Policy rate and the dollar", "The funds rate against the dollar index."),
    ("m2_vs_dxy", "Dollar liquidity and the dollar", "The growth of dollar money against the dollar index."),
    ("curve_figure", "The yield curve", "The curve that carries the carry-trade and the stress signal."),
    ("cpi_vs_core_pce", "Headline and core inflation", "The two inflation measures, against each other."),
    ("gdp_vs_consumption", "Output and consumption", "Real GDP against real consumer spending."),
    ("surprise_history", "Release surprises", "What the releases have done against expectations."),
)


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
def _print_figure(figure: Any) -> Any:
    """Re-ink a terminal figure for paper.

    The terminal's figures are dark; paper is not.  The same figure is
    re-inked rather than redrawn, so the printed document carries exactly the
    series that are on the screen.
    """
    figure.update_layout(
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font={
            "family": "Segoe UI, system-ui, sans-serif",
            "color": PRINT_INK["text"],
            "size": 12,
        },
        title={
            "font": {
                "size": 15,
                "color": PRINT_INK["text"],
                "family": "Segoe UI, system-ui, sans-serif",
            }
        },
        legend={"font": {"size": 11, "color": PRINT_INK["muted"]}},
        xaxis={
            "gridcolor": PRINT_INK["grid"],
            "zerolinecolor": PRINT_INK["grid"],
            "linecolor": PRINT_INK["grid"],
            "tickfont": {"color": PRINT_INK["muted"]},
        },
        yaxis={
            "gridcolor": PRINT_INK["grid"],
            "zerolinecolor": PRINT_INK["grid"],
            "linecolor": PRINT_INK["grid"],
            "tickfont": {"color": PRINT_INK["muted"]},
        },
    )
    return figure


def _figure_image(figure: Any, *, width: int = 1180, height: int = 520) -> tuple[str, str]:
    """One chart as a base64 PNG, with the reason if it could not be rendered."""
    try:
        buffer = _print_figure(figure).to_image(
            format="png", width=width, height=height, scale=2
        )
    except Exception as exc:  # noqa: BLE001 - a missing image must not kill the report
        return "", f"{type(exc).__name__}: {exc}"
    return base64.b64encode(buffer).decode("ascii"), ""


# ---------------------------------------------------------------------------
# The payload
# ---------------------------------------------------------------------------
def _chart_payload(db: Database) -> list[dict[str, Any]]:
    """The document's charts, rendered from the terminal's own figures."""
    payload: list[dict[str, Any]] = []
    for key, title, caption in REPORT_CHARTS:
        builder = getattr(charts, key, None)
        if builder is None:
            continue
        try:
            figure = builder(db, horizon="5Y")
        except Exception as exc:  # noqa: BLE001 - one chart must not kill the report
            payload.append(
                {"key": key, "title": title, "caption": caption, "image": "", "error": str(exc)}
            )
            continue
        points = sum(len(trace.x or []) for trace in figure.data)
        note = ""
        if points < 5:
            # The series is real but short - the assessments only start being
            # stored now.  Say so, rather than let an empty chart look like a
            # flat reading.
            note = (
                f" Only {points} stored observation(s) back this series, so the "
                "history starts here."
            )
        image, error = _figure_image(figure)
        payload.append(
            {
                "key": key,
                "title": title,
                "caption": caption + note,
                "image": image,
                "error": error,
            }
        )
    return payload


def _calendar_payload(db: Database, *, limit: int = 12) -> dict[str, Any]:
    """The releases that carry the surprise read."""
    released = db.released_events(limit=limit)
    upcoming = db.upcoming_events(limit=6)
    return {
        "released": [
            {
                "name": row.get("event_name"),
                "time": row.get("release_time_utc"),
                "impact": row.get("impact"),
                "actual": row.get("actual"),
                "forecast": row.get("forecast"),
                "previous": row.get("previous"),
                "surprise": row.get("surprise"),
                "surprise_pct": row.get("surprise_pct"),
                "polarity": row.get("polarity_signal"),
                "unit": row.get("unit"),
                "source": row.get("source"),
            }
            for row in released
        ],
        "upcoming": [
            {
                "name": row.get("event_name"),
                "time": row.get("release_time_utc"),
                "impact": row.get("impact"),
                "forecast": row.get("forecast"),
                "previous": row.get("previous"),
                "unit": row.get("unit"),
                "source": row.get("source"),
            }
            for row in upcoming
        ],
    }


def _dimensions_payload(assessment: Any) -> list[dict[str, Any]]:
    """The eight dimensions with their evidence and their frameworks."""
    rows: list[dict[str, Any]] = []
    for key, dimension in (assessment.dimensions or {}).items():
        framework = dimension.framework or {}
        evidence = dimension.evidence or {}
        rows.append(
            {
                "key": key,
                "label": dimension.label,
                "score": report_score(dimension.score),
                "condition": dimension.condition,
                "direction": dimension.direction,
                "change": dimension.change,
                "confidence": round(float(dimension.confidence), 3),
                "detail": dimension.detail,
                "framework": framework.get("name", ""),
                "question": framework.get("question", ""),
                "citations": list(framework.get("citations") or []),
                "observed": evidence.get("observed_text", ""),
                "missing": list(evidence.get("missing") or []),
                "assessable": evidence.get("assessable", False),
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
        )
    return rows


def build_decision_terminal(
    db_path: str | Path,
    settings: Settings | None = None,
    *,
    with_charts: bool = True,
) -> dict[str, Any]:
    """Collect the terminal's whole output into one payload.

    ``with_charts`` renders the figures; turning it off is useful for a quick
    machine check of the numbers without the cost of the images.
    """
    settings = settings or get_settings()
    db = Database(db_path)
    try:
        db.init_schema()
        assessment = analyze_economy(db, settings)
        regime = compute_regime(db, settings)
        scarcity = compute_scarcity(db, settings, regime=regime)
        library = get_library()
        quality = assess_data_quality(db, settings).to_dict()
        series = db.indicator_meta()
        held = {row.get("series_id") for row in series if row.get("series_id")}
        coverage = indicator_coverage(held, library=library)
        payload: dict[str, Any] = {
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "database": str(db_path),
            "series_count": len(held),
            "observations": db.stats().get("macro_observations"),
            "verdict": {
                "health_score": report_score(assessment.health_score),
                "health_band": assessment.health_band,
                "condition": assessment.condition,
                "direction": assessment.direction,
                "momentum": round(float(assessment.momentum), 1),
                "cycle": assessment.cycle,
                "recession_risk": assessment.recession_risk,
                "usd_bias": assessment.usd_bias,
                "confidence": round(float(assessment.confidence), 3),
                "usd_contributions": dict(assessment.usd_contributions or {}),
            },
            "narrative": [
                {"title": section.get("title"), "body": section.get("body")}
                for section in (assessment.executive_sections or [])
            ],
            "dimensions": _dimensions_payload(assessment),
            "risks": list(assessment.risks or []),
            "improving": list(assessment.improving or []),
            "deteriorating": list(assessment.deteriorating or []),
            "data_notes": list(assessment.data_notes or []),
            "regime": regime.to_dict(),
            "scarcity": scarcity.to_dict(),
            "calendar": _calendar_payload(db),
            "coverage": coverage,
            "reference": {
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
                        "citations": [
                            citation.render()
                            for citation in library.resolved_citations(framework)
                        ],
                    }
                    for framework in library.frameworks.values()
                ],
            },
            "health": {
                "series": [
                    {
                        "series_id": row.get("series_id"),
                        "title": row.get("title"),
                        "tier": row.get("tier"),
                        "latest": row.get("latest_value"),
                        "obs_date": row.get("latest_obs_date"),
                        "staleness": row.get("staleness_days"),
                        "status": row.get("status"),
                    }
                    for row in (quality.get("series") or [])
                ],
                "system_status": quality.get("system_status"),
                "stale_series": len(quality.get("stale_series") or []),
                "missing_series": len(quality.get("missing_series") or []),
                "revised_series": len(quality.get("revised_series") or []),
                "notes": list(quality.get("notes") or []),
            },
            "charts": _chart_payload(db) if with_charts else [],
        }
        return payload
    finally:
        db.close()


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------
def _escape(text: Any) -> str:
    return html.escape(str(text if text is not None else ""))


def _emphasis(text: Any) -> str:
    """The engine's emphasis markers become real typography.

    ``**strong**`` and ``*italic*`` both appear in the narrative; both are
    converted, and an unbalanced marker is left as it is rather than eating the
    rest of the paragraph.
    """
    escaped = _escape(text)

    bold_parts = escaped.split("**")
    bold: list[str] = []
    open_bold = False
    for chunk in bold_parts:
        bold.append(f"<strong>{chunk}</strong>" if open_bold else chunk)
        open_bold = not open_bold
    joined = "".join(bold)

    if joined.count("*") % 2:
        # An unbalanced marker: leave the text alone rather than swallow it.
        return joined
    italic_parts = joined.split("*")
    italic: list[str] = []
    open_italic = False
    for chunk in italic_parts:
        italic.append(f"<em>{chunk}</em>" if open_italic else chunk)
        open_italic = not open_italic
    return "".join(italic)


def _number(value: Any, decimals: int = 1, suffix: str = "") -> str:
    if value is None:
        return "&mdash;"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return _escape(value)
    return f"{number:,.{decimals}f}{suffix}"


def _table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    cls: str = "",
    widths: Sequence[str] = (),
) -> str:
    head_cells = []
    for index, header in enumerate(headers):
        style = f' style="width:{widths[index]}"' if index < len(widths) else ""
        head_cells.append(f'<th{style}>{_escape(header)}</th>')
    head = "".join(head_cells)
    body = []
    for row in rows:
        cells = "".join(f"<td>{cell}</td>" for cell in row)
        body.append(f"<tr>{cells}</tr>")
    if not body:
        return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody></tbody></table>'
    return (
        f'<table class="{cls}"><thead><tr>{head}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table>'
    )


def _citation_cell(citations: Sequence[str], limit: int = 1) -> str:
    """The citation, with the rest counted rather than spelled out."""
    if not citations:
        return '<span class="muted">&mdash;</span>'
    shown = " · ".join(citations[:limit])
    extra = len(citations) - limit
    if extra > 0:
        shown += f" (+{extra} more)"
    return f'<span class="muted">{_escape(shown)}</span>'


def _chart_block(chart: dict[str, Any]) -> str:
    image = chart.get("image")
    if not image:
        return (
            f'<figure class="chart"><figcaption><strong>{_escape(chart.get("title"))}</strong>'
            f'<span class="muted"> &mdash; {_escape(chart.get("caption"))}</span></figcaption>'
            '<p class="muted">The chart could not be rendered from the stored data.</p></figure>'
        )
    return (
        f'<figure class="chart"><figcaption><strong>{_escape(chart.get("title"))}</strong>'
        f'<span class="muted"> &mdash; {_escape(chart.get("caption"))}</span></figcaption>'
        f'<img src="data:image/png;base64,{image}" alt="{_escape(chart.get("title"))}"></figure>'
    )


CSS = """
@page { size: A4; margin: 16mm 14mm 14mm 14mm; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  color: #0f172a; margin: 0; font-size: 9.6pt; line-height: 1.5;
}
h1, h2, h3 { color: #0f172a; page-break-after: avoid; margin: 0 0 6px 0; }
h2 { font-size: 15pt; border-bottom: 1.5px solid #0ea5e9; padding-bottom: 4px; margin-top: 18px; }
h3 { font-size: 11.5pt; margin-top: 14px; color: #0f4c81; }
p { margin: 0 0 7px 0; }
ul { margin: 0 0 8px 0; padding-left: 16px; }
li { margin-bottom: 3px; }
.muted { color: #64748b; }
.strong { font-weight: 600; }
section { page-break-inside: auto; }
.avoid { page-break-inside: avoid; }
.cover { page-break-after: always; padding-top: 28mm; }
.cover h1 { font-size: 27pt; letter-spacing: -0.5px; color: #0369a1; margin-bottom: 2px; }
.cover .kicker { font-size: 9pt; letter-spacing: 2.4px; text-transform: uppercase; color: #64748b; }
.cover .lede { font-size: 11pt; color: #334155; margin-top: 10px; max-width: 150mm; }
.cover .meta { margin-top: 22px; font-size: 8.6pt; color: #64748b; border-top: 1px solid #cbd5e1; padding-top: 8px; }
.verdict { display: flex; flex-wrap: wrap; gap: 8px; margin: 16px 0 0 0; }
.verdict .cell { border: 1px solid #cbd5e1; border-radius: 4px; padding: 7px 11px; min-width: 104px; background: #f8fafc; }
.verdict .cell .k { font-size: 7.4pt; letter-spacing: 1.1px; text-transform: uppercase; color: #64748b; }
.verdict .cell .v { font-size: 15pt; font-weight: 700; color: #0f172a; }
.verdict .cell .s { font-size: 7.6pt; color: #64748b; }
.grid2 { display: flex; gap: 14px; }
.grid2 > * { flex: 1 1 0; }
table { width: 100%; border-collapse: collapse; margin: 6px 0 10px 0; font-size: 8.4pt; }
th { text-align: left; background: #f1f5f9; color: #334155; font-weight: 600; border-bottom: 1px solid #cbd5e1; padding: 4px 6px; }
td { border-bottom: 1px solid #e2e8f0; padding: 4px 6px; vertical-align: top; }
thead { display: table-header-group; }
tr { page-break-inside: avoid; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.w-framework { width: 26%; }
.w-dimension { width: 12%; }
.w-question { width: 30%; }
.w-citation { width: 32%; }
.w-label { width: 18%; }
.w-value { width: 10%; }
.w-narrow { width: 9%; }
.card { border: 1px solid #cbd5e1; border-left: 3px solid #0ea5e9; border-radius: 3px; padding: 8px 11px; margin-bottom: 9px; page-break-inside: avoid; }
.card .head { display: flex; justify-content: space-between; align-items: baseline; }
.card .head .name { font-weight: 700; font-size: 10.6pt; }
.card .head .score { font-weight: 700; font-size: 10.6pt; color: #0369a1; }
.card .cite { font-size: 7.8pt; color: #64748b; margin-top: 5px; }
.card .observed { font-size: 8.2pt; margin-top: 5px; color: #334155; }
figure.chart { margin: 8px 0 14px 0; page-break-inside: avoid; }
figure.chart img { width: 100%; border: 1px solid #e2e8f0; border-radius: 3px; }
figcaption { font-size: 8.4pt; margin-bottom: 4px; }
.toc { margin-top: 6px; }
.toc table { font-size: 9.4pt; }
.toc a { color: #0369a1; text-decoration: none; }
.toc .n { width: 26px; color: #94a3b8; }
.notes { border: 1px solid #cbd5e1; border-radius: 3px; padding: 8px 11px; background: #f8fafc; font-size: 8.6pt; }
.badge { display: inline-block; border: 1px solid #cbd5e1; border-radius: 9px; padding: 0 6px; font-size: 7.4pt; color: #334155; background: #f8fafc; }
.tag-up { color: #15803d; border-color: #86efac; background: #f0fdf4; }
.tag-down { color: #b91c1c; border-color: #fecaca; background: #fef2f2; }
.toc-page { text-align: right; color: #94a3b8; }
"""


def _toc(entries: Sequence[tuple[str, str, str]]) -> str:
    rows = []
    for number, anchor, title in entries:
        rows.append(
            f'<tr><td class="n">{_escape(number)}</td>'
            f'<td><a href="#{anchor}">{_escape(title)}</a></td>'
            f'<td class="toc-page"></td></tr>'
        )
    return (
        '<div class="toc"><table><thead><tr><th class="n">#</th><th>Section</th>'
        f'<th class="toc-page">Page</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def render_decision_html(payload: dict[str, Any]) -> str:
    """The payload as one self-contained printable page."""
    verdict = payload.get("verdict", {})
    regime = payload.get("regime", {})
    scarcity = payload.get("scarcity", {})
    #: The attribution the regime carries - which leg is carrying the dollar.
    #: It falls back to the scarcity payload for a payload built elsewhere.
    attribution = regime.get("scarcity") or scarcity or {}

    cells = [
        ("Economic health score", _number(verdict.get("health_score"), 0), verdict.get("health_band", "")),
        ("Condition", _escape(verdict.get("condition", "")), verdict.get("direction", "")),
        ("Cycle", _escape(verdict.get("cycle", "")), f"momentum {verdict.get('momentum', 0):+.1f}"),
        ("Recession risk", _escape(verdict.get("recession_risk", "")), "multi-indicator model"),
        (
            "USD regime",
            _number(regime.get("regime_score"), 0),
            f"{regime.get('regime_label', '')} · bias {verdict.get('usd_bias', '')}",
        ),
        (
            "USD scarcity",
            _escape(scarcity.get("verdict", "")),
            f"liquidity {scarcity.get('scarcity_index', 0):.0f} vs fundamentals "
            f"{scarcity.get('fundamentals_index', 0):.0f}",
        ),
    ]
    verdict_html = "".join(
        f'<div class="cell"><div class="k">{_escape(key)}</div>'
        f'<div class="v">{value}</div><div class="s">{_escape(sub)}</div></div>'
        for key, value, sub in cells
    )

    sections = [
        ("decision", "1", "The decision"),
        ("performance", "2", "Economic performance: past and present"),
        ("usd", "3", "The USD economy and the scarcity effect"),
        ("releases", "4", "Prices, surprises and the release calendar"),
        ("health", "5", "Data health and what cannot be assessed"),
        ("basis", "6", "The analytical basis"),
        ("method", "7", "Method, sources and how to reproduce this document"),
    ]
    toc_entries = [(number, anchor, title) for anchor, number, title in sections]

    # -- 1. the decision ------------------------------------------------
    risk_rows = [
        [
            f"#{risk.get('rank')}",
            _escape(risk.get("title", "")),
            _escape(risk.get("severity", "")),
            _escape(", ".join(risk.get("indicators") or [])),
        ]
        for risk in (payload.get("risks") or [])
    ]
    narrative_html = "".join(
        f"<h3>{_escape(section.get('title'))}</h3><p>{_emphasis(section.get('body'))}</p>"
        for section in payload.get("narrative", [])
    )

    # -- 2. the dimensions ----------------------------------------------
    dimension_cards = []
    for dimension in payload.get("dimensions", []):
        citations = " · ".join(dimension.get("citations") or []) or "no citation"
        missing = ""
        if dimension.get("missing"):
            missing = (
                "<div class=\"cite\">Series this framework asks for that this reading does "
                f"not observe: {_escape(', '.join(dimension['missing']))}.</div>"
            )
        dimension_cards.append(
            '<div class="card">'
            f'<div class="head"><span class="name">{_escape(dimension.get("label"))}</span>'
            f'<span class="score">{_number(dimension.get("score"), 0)}/100</span></div>'
            f'<div>{_escape(dimension.get("condition"))} · {_escape(dimension.get("direction"))}'
            f' · confidence {_number((dimension.get("confidence") or 0) * 100, 0)}%</div>'
            f'<div class="observed"><strong>Observed:</strong> {_escape(dimension.get("observed"))}</div>'
            f'<div class="cite"><strong>Judged against</strong> {_escape(dimension.get("framework"))}'
            f' &mdash; {_escape(dimension.get("question"))}<br/>{_escape(citations)}</div>'
            f"{missing}</div>"
        )

    # -- 3. the USD economy ----------------------------------------------
    pillar_rows = []
    for key, pillar in (regime.get("pillars") or {}).items():
        citations = pillar.get("framework", {}).get("citations") or []
        pillar_rows.append(
            [
                _escape(pillar.get("label", key)),
                _number(pillar.get("score"), 0),
                _number(pillar.get("regime_score"), 0),
                _number((pillar.get("coverage") or 0) * 100, 0) + "%",
                _escape(pillar.get("framework", {}).get("name", "")),
                _citation_cell(citations, 1),
            ]
        )

    scarcity_rows = []
    for component in scarcity.get("components", []):
        scarcity_rows.append(
            [
                _escape(component.get("label")),
                _escape(component.get("series_id")),
                _number(component.get("value"), 2),
                _number(component.get("pressure"), 0),
                _escape(component.get("reading")),
                f'<span class="muted">{_escape(component.get("note"))}</span>',
            ]
        )
    confirmation_rows = [
        [_escape(item.get("label")), _escape(item.get("text"))]
        for item in scarcity.get("confirmation", [])
    ]

    # -- 4. the calendar -------------------------------------------------
    released_rows = []
    for event in (payload.get("calendar", {}).get("released") or []):
        polarity = str(event.get("polarity") or "")
        tone = "tag-up" if "bullish" in polarity else ("tag-down" if "bearish" in polarity else "")
        released_rows.append(
            [
                _escape(event.get("name")),
                _escape((event.get("time") or "")[:16]),
                _escape(event.get("impact")),
                _number(event.get("actual"), 2),
                _number(event.get("forecast"), 2),
                _number(event.get("previous"), 2),
                _number(event.get("surprise"), 2),
                f'<span class="badge {tone}">{_escape(polarity or "neutral")}</span>',
            ]
        )
    upcoming_rows = [
        [
            _escape(event.get("name")),
            _escape((event.get("time") or "")[:16]),
            _escape(event.get("impact")),
            _number(event.get("forecast"), 2),
            _number(event.get("previous"), 2),
        ]
        for event in (payload.get("calendar", {}).get("upcoming") or [])
    ]

    # -- 5. health ---------------------------------------------------------
    coverage_rows = []
    for entry in payload.get("coverage", []):
        tone = {
            "complete": "tag-up",
            "partial": "badge",
            "uncovered": "tag-down",
        }.get(entry.get("status"), "badge")
        coverage_rows.append(
            [
                _escape(entry.get("name")),
                _escape(entry.get("dimension") or "cross-cutting"),
                str(len(entry.get("required") or [])),
                str(len(entry.get("present") or [])),
                f'<span class="muted">{_escape(", ".join(entry.get("missing") or [])) or "&mdash;"}</span>',
                f'<span class="badge {tone}">{_escape(str(entry.get("status")).upper())}</span>',
            ]
        )

    # -- 6. the basis ------------------------------------------------------
    book_rows = [
        [
            _escape(book.get("title")),
            _escape(", ".join(book.get("authors") or [])),
            _escape(f"{book.get('edition', '')} · {book.get('publisher', '')} {book.get('year', '')}"),
            _escape(str(book.get("isbn", ""))),
        ]
        for book in payload.get("reference", {}).get("books", [])
    ]
    framework_rows = [
        [
            _escape(entry.get("dimension") or "cross-cutting"),
            _escape(entry.get("name")),
            _escape(entry.get("question")),
            _citation_cell(entry.get("citations") or [], 2),
        ]
        for entry in payload.get("reference", {}).get("frameworks", [])
    ]

    discipline = payload.get("reference", {}).get("discipline", {})
    discipline_html = "".join(
        f"<p><strong>{_escape(step.get('id', '').capitalize())}</strong> &mdash; "
        f"{_escape(step.get('statement'))}</p>"
        for step in discipline.get("steps", [])
    )

    chart_html = {chart["key"]: _chart_block(chart) for chart in payload.get("charts", [])}
    notes_html = "".join(
        f"<li>{_escape(note)}</li>" for note in payload.get("data_notes", [])
    )

    html_doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Economist Hub - Decision Terminal</title>
<style>{CSS}</style></head>
<body>

<div class="cover">
  <div class="kicker">United States &middot; Macroeconomic Intelligence Terminal</div>
  <h1>Decision Terminal</h1>
  <p class="lede">The complete output of the Economist Hub for the United States economy:
  the assessment, the evidence it rests on, the charts, the USD regime and the
  scarcity effect in the dollar, the release calendar, and the analytical basis
  the readings are judged against.</p>
  <div class="verdict">{verdict_html}</div>
  <div class="meta">
    Generated {_escape(payload.get("generated_at"))} &middot;
    {_escape(payload.get("series_count"))} series &middot;
    {_escape(payload.get("observations"))} stored observations &middot;
    database <code>{_escape(payload.get("database"))}</code><br/>
    Every reading in this document is an analytical construct of this platform, not an
    official statistical determination, and every number is reproducible by running the
    engine against the same database.
  </div>
</div>

<h2 id="contents">Contents</h2>
{_toc(toc_entries)}

<section id="decision">
<h2>1. The decision</h2>
<div class="notes">
  <p><strong>What is true now.</strong> The economy is assessed as
  <strong>{_escape(verdict.get("condition"))}</strong> at a health score of
  <strong>{_number(verdict.get("health_score"), 0)}/100</strong>
  ({_escape(verdict.get("health_band"))}), moving <strong>{_escape(verdict.get("direction"))}</strong>,
  with the cycle read as <strong>{_escape(verdict.get("cycle"))}</strong> and recession risk
  <strong>{_escape(verdict.get("recession_risk"))}</strong>.</p>
  <p><strong>What it rests on.</strong> Each dimension is judged against a framework
  distilled from the reference textbooks held in the repository, and every reading states
  the data it rests on before the judgement that follows from it. The full narrative
  follows in section 2; the frameworks and their pages are listed in section 6.</p>
  <p><strong>What to watch.</strong> {len(payload.get("risks") or [])} risk(s) are ranked and
  traceable to the indicators behind them, and the USD is read in section 3 against both the
  US fundamentals and the scarcity of dollar liquidity.</p>
</div>

<h3>Ranked risks</h3>
{_table(["#", "Risk", "Severity", "Supporting indicators"], risk_rows)}

<h3>The executive assessment</h3>
{narrative_html}
</section>

<section id="performance">
<h2>2. Economic performance: past and present</h2>
{chart_html.get("health_score_history", "")}
{chart_html.get("dimension_trends", "")}
<h3>The eight dimensions</h3>
{"".join(dimension_cards)}
</section>

<section id="usd">
<h2>3. The USD economy and the scarcity effect</h2>
<p><strong>What is carrying the dollar.</strong> The regime engine reads the dollar at
<strong>{_number(regime.get("regime_score"), 0)}</strong> on the &minus;100..+100 scale
(<strong>{_escape(regime.get("regime_label"))}</strong>), with a bias of
<strong>{_escape(verdict.get("usd_bias"))}</strong>. The attribution travels with the call:
the dollar is <strong>{_escape(attribution.get("verdict"))}</strong>, with liquidity pressure
reading <strong>{_number(attribution.get("scarcity_index"), 0)}/100</strong> against a
fundamentals leg of <strong>{_number(attribution.get("fundamentals_index"), 0)}/100</strong>
(a gap of <strong>{_number(attribution.get("gap"), 1)}</strong>).</p>
<p>The dollar's price is set by two forces: what the United States economy is doing, and how
much dollar liquidity the world has to work with. A strong dollar is therefore not, by
itself, a vote on the US economy. The scarcity leg reads
<strong>{_number(scarcity.get("scarcity_index"), 0)}/100</strong> against a fundamentals leg of
<strong>{_number(scarcity.get("fundamentals_index"), 0)}/100</strong>, a gap of
<strong>{_number(scarcity.get("gap"), 1)}</strong>: the read is
<strong>{_escape(scarcity.get("verdict"))}</strong>.</p>
<div class="notes"><p>{_escape(scarcity.get("implication"))}</p></div>

<h3>The scarcity drivers, as observed</h3>
{_table(["Driver", "Series", "Latest", "Pressure", "Reading", "Why it matters"], scarcity_rows, widths=("18%", "10%", "10%", "10%", "12%", "40%"))}

<h3>Confirmation: what the price did</h3>
{_table(["Evidence", "Observation"], confirmation_rows)}

<h3>The four pillars of the regime</h3>
{_table(["Pillar", "Score", "Contribution", "Coverage", "Judged against", "Citation"], pillar_rows, widths=("16%", "8%", "12%", "10%", "26%", "28%"))}

{chart_html.get("fedfunds_vs_dxy", "")}
{chart_html.get("m2_vs_dxy", "")}
{chart_html.get("curve_figure", "")}
{chart_html.get("cpi_vs_core_pce", "")}
</section>

<section id="releases">
<h2>4. Prices, surprises and the release calendar</h2>
{chart_html.get("surprise_history", "")}
{chart_html.get("gdp_vs_consumption", "")}
<h3>The releases that have landed</h3>
{_table(["Release", "Released (UTC)", "Impact", "Actual", "Forecast", "Previous", "Surprise", "Read"], released_rows)}
<h3>What is scheduled</h3>
{_table(["Release", "Scheduled (UTC)", "Impact", "Forecast", "Previous"], upcoming_rows)}
</section>

<section id="health">
<h2>5. Data health and what cannot be assessed</h2>
<p>Each framework names the series it needs. A framework can only judge a dimension from the
evidence held, so a framework marked <em>partial</em> or <em>uncovered</em> names the readings
it cannot support &mdash; and the assessments themselves say so rather than reporting a
neutral reading.</p>
<p class="muted">System status <strong>{_escape(payload.get("health", {}).get("system_status", "unknown"))}</strong> &middot;
{_escape(payload.get("health", {}).get("stale_series"))} stale series &middot;
{_escape(payload.get("health", {}).get("missing_series"))} missing series &middot;
{_escape(payload.get("health", {}).get("revised_series"))} revised series</p>
{_table(["Framework", "Dimension", "Required", "Held", "Missing series", "Status"], coverage_rows, widths=("30%", "13%", "10%", "8%", "27%", "12%"))}
<div class="notes"><p><strong>Data notes carried by the engine</strong></p>
<ul>{notes_html or "<li>none</li>"}</ul></div>
</section>

<section id="basis">
<h2>6. The analytical basis</h2>
<p>Every reading in this document is judged against a framework distilled from the reference
textbooks below, with the pages it comes from.</p>
{_table(["Textbook", "Authors", "Edition", "ISBN"], book_rows)}
<h3>The discipline</h3>
<div class="notes">{discipline_html}</div>
<h3>Every framework, with its pages</h3>
{_table(["Dimension", "Framework", "Question", "Citation"], framework_rows, widths=("12%", "24%", "32%", "32%"))}
</section>

<section id="method">
<h2>7. Method, sources and how to reproduce this document</h2>
<div class="notes">
  <p><strong>Sources.</strong> Official macro series from FRED (with vintages), the release
  calendar from the configured providers, market proxies from the configured market feed, and
  two reference textbooks held in the repository.</p>
  <p><strong>Reproduce the numbers.</strong> The assessment is produced by
  <code>analytics/economic_condition.py</code>, the USD regime by
  <code>analytics/usd_regime.py</code>, the scarcity read by
  <code>analytics/usd_scarcity.py</code>, and the framework catalogue is
  <code>reference/frameworks/frameworks.json</code>.</p>
  <p><strong>Reproduce this document.</strong></p>
  <p><code>&amp; .venv\\Scripts\\python.exe scripts\\build_decision_report.py</code></p>
  <p><strong>Not an official determination.</strong> The health score, the condition labels,
  the cycle position, the recession risk, the USD regime score and the scarcity read are this
  platform's own analytical framework. They are not government determinations, not NBER
  recession dating, and must not be quoted as such.</p>
</div>
</section>

</body></html>
"""
    return html_doc


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------
def find_browser() -> str | None:
    """A browser that can print a page to PDF."""
    for candidate in BROWSER_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def render_decision_pdf(payload: dict[str, Any]) -> bytes:
    """The payload as PDF bytes."""
    browser = find_browser()
    if not browser:
        raise RuntimeError(
            "No browser was found that can print to PDF (Chrome or Edge is required)."
        )
    document = render_decision_html(payload)
    with tempfile.TemporaryDirectory() as work:
        work_dir = Path(work)
        source = work_dir / "decision_terminal.html"
        source.write_text(document, encoding="utf-8")
        target = work_dir / "decision_terminal.pdf"
        command = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--user-data-dir={work_dir / 'profile'}",
            f"--print-to-pdf={target}",
            "--virtual-time-budget=20000",
            source.as_uri(),
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=300)
        if result.returncode != 0 or not target.exists():
            raise RuntimeError(
                "The browser could not print the document: "
                + (result.stderr or "no output")[-600:]
            )
        return target.read_bytes()


def write_decision_pdf(
    db_path: str | Path,
    out_path: str | Path,
    settings: Settings | None = None,
) -> Path:
    """Build the document and write it to disk."""
    payload = build_decision_terminal(db_path, settings)
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(render_decision_pdf(payload))
    return target
