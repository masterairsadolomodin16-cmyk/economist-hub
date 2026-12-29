"""Shared presentation helpers for the terminal.

One place decides how a number, a date or a status is written, so the KPI
cards, the release calendar, the data-health view and the research tables all
speak the same visual language.  Nothing here changes a value: every helper
formats what it is given and nothing else.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

#: Decimals used per unit family.  Keeping them here is what makes the
#: numbers comparable across the interface.
PRECISION: dict[str, int] = {
    "score": 0,
    "points": 1,
    "percent": 2,
    "amount": 2,
    "index": 2,
    "count": 0,
    "rate": 2,
    "text": 0,
}

#: Badge tones used everywhere.
TONES = ("good", "info", "flat", "warn", "bad")

#: Tone per health-score band / direction / condition keyword.
#: Badge tone per health-score band.  The bands are the same ones the
#: terminal's health-score documentation uses, so a score, a bar and a badge
#: always tell the same story.
_SCORE_TONES = (
    (75, "good"),
    (60, "good"),
    (45, "info"),
    (30, "warn"),
    (15, "bad"),
    (0, "bad"),
)

_CONDITION_TONES = {
    "VERY STRONG": "good",
    "STRONG": "good",
    "STABLE": "info",
    "MODERATELY WEAK": "warn",
    "WEAKENING": "warn",
    "SEVERE WEAKNESS": "bad",
    "RECESSIONARY CONDITIONS": "bad",
    "RECOVERY": "good",
    "IMPROVING": "good",
    "DETERIORATING": "bad",
    "MIXED": "warn",
    "SUPPORTIVE": "good",
    "UNFAVOURABLE": "bad",
    "NEUTRAL": "info",
    "HEALTHY": "good",
    "DELAYED": "warn",
    "DEGRADED": "warn",
    "DISCONNECTED": "bad",
    "FAILED": "bad",
    "DATA LIMITED": "warn",
    "LOW": "good",
    "MODERATE": "warn",
    "ELEVATED": "warn",
    "HIGH": "bad",
}

#: Keyword fallback for labels that are not an exact match.  The order
#: matters: the first keyword found wins, so the strong readings are tested
#: before the cautionary ones and the cautionary ones before the neutral
#: ones.
_CONDITION_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("VERY STRONG", "good"),
    ("STRONG", "good"),
    ("HEALTHY", "good"),
    ("EXPANSION", "good"),
    ("STABILIZ", "good"),
    ("SUPPORTIVE", "good"),
    ("RECOVERY", "good"),
    ("IMPROV", "good"),
    ("LOW RISK", "good"),
    ("SEVERE", "bad"),
    ("WEAK", "bad"),
    ("CONTRACT", "bad"),
    ("STRESS", "bad"),
    ("CRITICAL", "bad"),
    ("DETERIORAT", "bad"),
    ("UNFAVOURABLE", "bad"),
    ("UNFAVORABLE", "bad"),
    ("DISCONNECT", "bad"),
    ("FAIL", "bad"),
    ("HIGH RISK", "bad"),
    ("MIXED", "warn"),
    ("COOL", "warn"),
    ("MODERATE", "warn"),
    ("SLOW", "warn"),
    ("ELEVATED", "warn"),
    ("CAUTION", "warn"),
    ("DELAYED", "warn"),
    ("DEGRADED", "warn"),
    ("DATA LIMITED", "warn"),
    ("PARTIAL", "warn"),
    ("STABLE", "info"),
    ("NEUTRAL", "info"),
    ("ACCOMMODATIVE", "info"),
    ("RESTRICTIVE", "info"),
)


def tone_for_score(score: float) -> str:
    """The badge tone for a 0-100 score."""
    for threshold, tone in _SCORE_TONES:
        if score >= threshold:
            return tone
    return "flat"


def tone_for_label(label: str) -> str:
    """The badge tone for a named status.

    An exact match wins; otherwise the keyword rules are scanned.  A label
    that carries both a positive and a cautionary word - "Healthy but
    cooling" - is reported as mixed rather than as either extreme.
    """
    text = str(label).strip().upper()
    if not text:
        return "flat"
    exact = _CONDITION_TONES.get(text)
    if exact:
        return exact

    found: set[str] = set()
    for keyword, tone in _CONDITION_KEYWORDS:
        if keyword in text:
            found.add(tone)
    if "bad" in found:
        return "bad"
    if "good" in found and ("warn" in found or "info" in found):
        return "warn"
    if found:
        # Keep the most cautious reading when several apply.
        for tone in ("warn", "info", "good"):
            if tone in found:
                return tone
    return "flat"


def fmt_number(
    value: Any,
    *,
    decimals: int | None = None,
    unit: str = "",
    kind: str = "amount",
    signed: bool = False,
) -> str:
    """Format one number with the house precision.

    ``None`` and unparseable values render as an em dash rather than as a
    zero, so a missing observation never looks like a real one.
    """
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number != number:  # NaN
        return "—"
    places = PRECISION.get(kind, 2) if decimals is None else decimals
    text = f"{number:,.{places}f}"
    if signed and number > 0:
        text = f"+{text}"
    if unit:
        # A percent sign binds to the number; every other unit is spaced.
        text = f"{text}{unit}" if unit == "%" else f"{text} {unit}"
    return text


def fmt_score(value: Any) -> str:
    """A 0-100 score, always with no decimals."""
    return fmt_number(value, kind="score")


def fmt_points(value: Any, *, signed: bool = False) -> str:
    """A score difference in points."""
    return fmt_number(value, kind="points", signed=signed)


def fmt_pct(value: Any, *, decimals: int = 2, signed: bool = False) -> str:
    """A rate or a change expressed in percent."""
    return fmt_number(value, decimals=decimals, unit="%", kind="percent", signed=signed)


def fmt_index(value: Any) -> str:
    """An index level (DXY and friends)."""
    return fmt_number(value, kind="index")


def fmt_date(value: Any) -> str:
    """An ISO date, or an em dash when there is none."""
    if not value:
        return "—"
    text = str(value)[:10]
    return text if len(text) == 10 else "—"


def fmt_datetime(value: Any) -> str:
    """A UTC timestamp, trimmed to the minute."""
    if not value:
        return "—"
    raw = str(value).replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return fmt_date(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def fmt_age(value: Any, *, now: datetime | None = None) -> str:
    """How long ago a timestamp was, in plain words."""
    if not value:
        return "—"
    raw = str(value).replace("Z", "+00:00")
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return "—"
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    reference = now or datetime.now(timezone.utc)
    seconds = (reference - stamp).total_seconds()
    if seconds < 0:
        return "in the future"
    if seconds < 90:
        return "just now"
    minutes = seconds / 60
    if minutes < 60:
        return f"{int(minutes)} min ago"
    hours = minutes / 60
    if hours < 36:
        return f"{int(hours)} h ago"
    days = hours / 24
    if days < 45:
        return f"{int(days)} d ago"
    return f"{int(days / 30)} mo ago"


def badge(text: str, tone: str = "flat", *, title: str = "") -> str:
    """One badge, one vocabulary, used by every view."""
    safe_tone = tone if tone in TONES else "flat"
    title_attr = f' title="{title}"' if title else ""
    return f'<span class="eh-badge eh-{safe_tone}"{title_attr}>{text}</span>'


def score_badge(score: Any, label: str = "") -> str:
    """A score badge whose tone follows the score."""
    try:
        value = float(score)
    except (TypeError, ValueError):
        value = 50.0
    text = f"{value:.0f}" if not label else f"{value:.0f} · {label}"
    return badge(text, tone_for_score(value))


def delta_html(value: Any, *, suffix: str = "pts", decimals: int = 1) -> str:
    """A signed change with an arrow and a tone."""
    if value is None:
        return '<span class="eh-flat">no prior assessment</span>'
    try:
        number = float(value)
    except (TypeError, ValueError):
        return '<span class="eh-flat">no prior assessment</span>'
    if abs(number) < 10 ** -decimals / 2:
        return '<span class="eh-flat">► unchanged</span>'
    arrow = "▲" if number > 0 else "▼"
    tone = "eh-up" if number > 0 else "eh-down"
    return f'<span class="{tone}">{arrow} {number:+.{decimals}f} {suffix}</span>'


def rows_to_html(
    columns: Sequence[dict[str, Any]],
    rows: Iterable[Sequence[Any]],
    *,
    numeric_from: int = 1,
    empty: str = "No rows.",
) -> str:
    """A table with a consistent rhythm and right-aligned numbers.

    ``columns`` items accept ``label``, ``align`` (``left``/``right``),
    ``numeric`` (right-aligned with tabular figures) and ``nowrap`` (the cell
    keeps its value on one line).
    """
    body_rows = list(rows)
    if not body_rows:
        return f'<div class="eh-empty">{empty}</div>'

    def _style(column: dict[str, Any]) -> str:
        align = column.get("align", "right" if column.get("numeric") else "left")
        parts = [f"text-align:{align}"]
        # A number or a timestamp never wraps: it would break the column's
        # rhythm and make two rows hard to compare.
        if column.get("nowrap") or column.get("numeric"):
            parts.append("white-space:nowrap")
        return ";".join(parts)

    head = "".join(
        f'<th class="{"eh-num" if column.get("numeric") else ""}" '
        f'style="{_style(column)}">{column["label"]}</th>'
        for column in columns
    )
    body = []
    for row in body_rows:
        cells = []
        for index, cell in enumerate(row):
            column = columns[index] if index < len(columns) else {}
            align = column.get("align", "right" if column.get("numeric") else "left")
            css = "eh-num" if column.get("numeric") else ""
            cells.append(f'<td class="{css}" style="{_style(column)}">{cell}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        '<table class="eh-table">'
        f"<thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body)}</tbody>"
        "</table>"
    )


def rich_text(text: str) -> str:
    """Turn the engine's ``**emphasis**`` markers into real typography.

    The interface never shows a raw Markdown marker: emphasis becomes a
    ``<strong>`` element and the rest of the text is escaped.
    """
    import html as _html

    escaped = _html.escape(str(text))
    out: list[str] = []
    open_emphasis = False
    for chunk in escaped.split("**"):
        if open_emphasis:
            out.append(f"<strong>{chunk}</strong>")
        else:
            out.append(chunk)
        open_emphasis = not open_emphasis
    return "".join(out)


def parse_sections(text: str) -> list[dict[str, str]]:
    """Split the engine's plain-text assessment into structured sections.

    The engine writes its narrative as ``#### TITLE`` followed by the body.
    The marker is removed here so the interface can render a real heading
    instead of a literal Markdown fragment.
    """
    sections: list[dict[str, str]] = []
    for block in str(text).split("#### "):
        block = block.strip()
        if not block:
            continue
        heading, _, body = block.partition("\n")
        sections.append({"title": heading.strip(), "body": body.strip()})
    return sections
