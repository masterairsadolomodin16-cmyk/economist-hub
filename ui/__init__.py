"""Presentation layer for the Economist Hub terminal.

The helpers here decide how numbers, dates, badges and tables are written.
They format; they never change a value.
"""

from .formatting import (
    PRECISION,
    TONES,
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
    tone_for_score,
)

__all__ = [
    "PRECISION",
    "TONES",
    "badge",
    "delta_html",
    "fmt_age",
    "fmt_date",
    "fmt_datetime",
    "fmt_index",
    "fmt_number",
    "fmt_pct",
    "fmt_points",
    "fmt_score",
    "parse_sections",
    "rich_text",
    "rows_to_html",
    "score_badge",
    "tone_for_label",
    "tone_for_score",
]
