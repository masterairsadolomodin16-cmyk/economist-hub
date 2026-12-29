"""The presentation layer: one vocabulary for numbers, dates and badges.

These tests pin the behaviour the interface depends on - a missing value
never looks like a zero, a number never changes value on its way to the
screen, and the interface never shows a raw Markdown marker.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ui.formatting import (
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


# ---------------------------------------------------------------------------
# numbers
# ---------------------------------------------------------------------------
def test_missing_values_render_as_an_em_dash_not_a_zero():
    assert fmt_number(None) == "—"
    assert fmt_number("") == "—"
    assert fmt_number(float("nan")) == "—"
    assert fmt_score(None) == "—"


def test_numbers_keep_their_value_and_their_precision():
    assert fmt_number(1234.5678, decimals=2) == "1,234.57"
    assert fmt_number(1234.5678, decimals=0) == "1,235"
    assert fmt_score(66.6) == "67"
    assert fmt_points(-3.25, signed=True) == "-3.2"
    assert fmt_pct(1.5, signed=True) == "+1.50%"
    assert fmt_index(104.1234) == "104.12"


def test_precision_table_is_shared_by_every_family():
    assert PRECISION["score"] == 0
    assert PRECISION["percent"] == 2
    assert fmt_number(5, kind="score") == "5"
    assert fmt_number(5.6789, kind="percent") == "5.68"


def test_signed_numbers_only_prefix_a_positive_value():
    assert fmt_number(2.5, signed=True).startswith("+")
    assert not fmt_number(-2.5, signed=True).startswith("+-")
    assert not fmt_number(0.0, signed=True).startswith("+")


def test_unparseable_values_are_passed_through_untouched():
    assert fmt_number("not a number") == "not a number"


# ---------------------------------------------------------------------------
# dates
# ---------------------------------------------------------------------------
def test_dates_and_timestamps_have_one_format():
    assert fmt_date("2026-12-28") == "2026-12-28"
    assert fmt_date("2026-12-28T13:30:00Z") == "2026-12-28"
    assert fmt_date(None) == "—"
    assert fmt_datetime("2026-12-28T13:30:00Z") == "2026-12-28 13:30 UTC"
    assert fmt_datetime(None) == "—"


def test_age_is_reported_in_plain_words():
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    assert fmt_age("2026-12-28T11:59:40Z", now=now) == "just now"
    assert fmt_age("2026-12-28T11:30:00Z", now=now) == "30 min ago"
    assert fmt_age("2026-12-28T06:00:00Z", now=now) == "6 h ago"
    assert fmt_age("2026-12-26T12:00:00Z", now=now) == "2 d ago"
    assert fmt_age(None, now=now) == "—"


# ---------------------------------------------------------------------------
# badges and tones
# ---------------------------------------------------------------------------
def test_every_badge_tone_is_part_of_the_shared_vocabulary():
    assert set(TONES) == {"good", "info", "flat", "warn", "bad"}


def test_badge_rejects_an_unknown_tone():
    assert "eh-flat" in badge("x", "not-a-tone")
    assert "eh-good" in badge("x", "good")


def test_score_tones_follow_the_score():
    assert tone_for_score(92) == "good"
    assert tone_for_score(70) == "good"
    assert tone_for_score(58) == "info"
    assert tone_for_score(40) == "warn"
    assert tone_for_score(10) == "bad"


def test_label_tones_handle_partial_phrases():
    assert tone_for_label("STRONG") == "good"
    assert tone_for_label("Healthy but cooling") == "warn"
    assert tone_for_label("SEVERE WEAKNESS") == "bad"
    assert tone_for_label("MODERATELY WEAK") == "warn"
    assert tone_for_label("") == "flat"
    assert tone_for_label("something else entirely") == "flat"


def test_score_badge_carries_the_score_and_its_tone():
    badge_html = score_badge(66.6, "Healthy")
    assert "eh-good" in badge_html
    assert "67" in badge_html
    assert "Healthy" in badge_html


def test_delta_reports_a_change_against_the_previous_assessment():
    assert "no prior assessment" in delta_html(None)
    assert "unchanged" in delta_html(0)
    assert "▲" in delta_html(2.4)
    assert "▼" in delta_html(-2.4)


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------
def test_table_numbers_are_right_aligned_and_never_wrap():
    columns = [
        {"label": "Series"},
        {"label": "Latest", "numeric": True, "align": "right"},
    ]
    html = rows_to_html(columns, [["CPIAUCSL", "312.44"]])
    assert 'class="eh-num"' in html
    assert "text-align:right" in html
    assert "white-space:nowrap" in html


def test_empty_table_renders_a_clear_placeholder():
    html = rows_to_html([{"label": "Series"}], [], empty="Nothing here.")
    assert "Nothing here." in html
    assert "eh-empty" in html


# ---------------------------------------------------------------------------
# rich text
# ---------------------------------------------------------------------------
def test_emphasis_becomes_real_typography():
    assert rich_text("The economy is **STRONG**.") == "The economy is <strong>STRONG</strong>."


def test_no_raw_markdown_marker_ever_reaches_the_screen():
    rendered = rich_text("Body with **emphasis** and a <script> tag")
    assert "**" not in rendered
    assert "&lt;script&gt;" in rendered
    assert "<strong>emphasis</strong>" in rendered


def test_the_heading_marker_is_parsed_out_of_the_narrative():
    sections = parse_sections("#### OVERALL CONDITION\nThe economy is **STRONG**.\n\n#### RISKS\nNone.")
    assert [section["title"] for section in sections] == ["OVERALL CONDITION", "RISKS"]
    assert all("####" not in section["title"] for section in sections)
    assert all("####" not in section["body"] for section in sections)


def test_a_parsed_section_never_carries_a_raw_marker():
    sections = parse_sections("#### HEADING\nBody with **emphasis**")
    body = rich_text(sections[0]["body"])
    assert "**" not in body
    assert "<strong>emphasis</strong>" in body


def test_rich_text_escapes_angle_brackets():
    assert "<b>" not in rich_text("<b>bold</b>")


@pytest.mark.parametrize("text", ["", "plain text", "**", "***both***"])
def test_rich_text_never_raises(text: str):
    assert isinstance(rich_text(text), str)
