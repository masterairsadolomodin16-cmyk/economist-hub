"""The decision terminal and the scarcity read in the USD economy.

The terminal answers questions in a browser; a decision has to be able to leave
the building.  These tests are the guard on that: a scarcity read that
concludes without observing, a driver read the wrong way round, a document
that loses the evidence or the citations, or a score that the document and the
screen disagree about.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics import decision_report as report  # noqa: E402
from analytics import usd_scarcity as scarcity  # noqa: E402
from analytics.economic_condition import report_score  # noqa: E402

VERDICTS = {
    scarcity.VERDICT_SCARCITY,
    scarcity.VERDICT_FUNDAMENTALS,
    scarcity.VERDICT_TWO_WAY,
}


def _seed_scarcity_series(db) -> None:
    """The series the scarcity drivers are read from."""
    import math

    series = {
        # Loose conditions and low stress: the scarcity leg must read *low*.
        "NFCI": [-0.60 + 0.002 * i + math.sin(i / 4) * 0.05 for i in range(48)],
        "STLFSI4": [-0.30 + 0.001 * i for i in range(48)],
        # A real yield that has fallen against its own history.
        "DFII10": [2.90 - 0.012 * i for i in range(48)],
        # A wide credit spread.
        "BAMLH0A0HYM2": [3.40 + 0.03 * i for i in range(48)],
    }
    for series_id, values in series.items():
        db.upsert_macro_observations(
            series_id,
            [
                {
                    "obs_date": f"{2022 + i // 12:04d}-{i % 12 + 1:02d}-01",
                    "value": value,
                    "vintage_date": "2026-12-01",
                }
                for i, value in enumerate(values)
            ],
        )


# ---------------------------------------------------------------------------
# The scarcity read
# ---------------------------------------------------------------------------
def test_the_scarcity_read_observes_before_it_concludes(seeded_db) -> None:
    read = scarcity.compute_scarcity(seeded_db)
    assert read.assessable is True
    assert read.observations
    for observation in read.observations:
        assert observation["series_id"]
        assert observation["value"] is not None
        assert observation["obs_date"]
        assert observation["source"]
    assert read.observed_text


def test_the_scarcity_read_is_bounded_and_labelled(seeded_db) -> None:
    read = scarcity.compute_scarcity(seeded_db)
    assert 0.0 <= read.scarcity_index <= 100.0
    assert 0.0 <= read.fundamentals_index <= 100.0
    assert read.verdict in VERDICTS
    assert read.implication


def test_a_scarcity_read_without_evidence_refuses_to_conclude(db) -> None:
    read = scarcity.compute_scarcity(db)
    assert read.assessable is False
    assert read.observations == []
    assert "cannot be assessed" in read.implication.lower()
    assert read.missing


def test_the_scarcity_read_names_the_series_it_did_not_find(db) -> None:
    """A driver with no stored series is disclosed, never quietly dropped."""
    read = scarcity.compute_scarcity(db)
    assert "NFCI" in read.missing
    assert any(
        "NFCI" in note for note in read.notes
    ), "the missing driver must be named in the notes"


def test_loose_conditions_do_not_read_as_scarcity(seeded_db) -> None:
    """The standardised indices are read against their published zero.

    A negative financial-conditions reading means conditions are *looser* than
    average, which is abundant liquidity - not scarcity.  Reading it the wrong
    way round would invert the whole conclusion.
    """
    _seed_scarcity_series(seeded_db)
    read = scarcity.compute_scarcity(seeded_db)
    conditions = next(
        component
        for component in read.components
        if component.series_id == "NFCI"
    )
    assert conditions.value is not None and conditions.value < 0
    assert conditions.pressure < 50, "loose conditions must not read as scarcity"
    assert conditions.reading in {"easing", "ample", "neutral"}

    stress = next(
        component for component in read.components if component.series_id == "STLFSI4"
    )
    assert stress.value is not None and stress.value < 0
    assert stress.pressure < 50


def test_the_fundamentals_leg_excludes_the_liquidity_pillar(seeded_db) -> None:
    """The scarcity leg must not also explain itself.

    The fundamentals index is built from growth, inflation and labour only;
    the liquidity pillar belongs to the scarcity side.
    """
    from analytics.usd_regime import compute_regime

    regime = compute_regime(seeded_db)
    read = scarcity.compute_scarcity(seeded_db, regime=regime)
    weights = {"growth": 0.30, "inflation": 0.30, "labor": 0.20}
    expected = sum(
        float(regime.pillars[key].score) * weights[key]
        for key in weights
        if key in regime.pillars
    ) / sum(weights[key] for key in weights if key in regime.pillars)
    assert read.fundamentals_index == pytest.approx(expected, abs=0.01)


def test_the_scarcity_read_is_judged_against_a_framework(seeded_db) -> None:
    read = scarcity.compute_scarcity(seeded_db)
    assert read.framework.get("id") == "financial_pricing"
    assert read.framework.get("citations")
    assert read.contrast_framework.get("id") == "usd_fundamentals"
    assert read.contrast_framework.get("citations")


def test_the_scarcity_read_is_serialisable(seeded_db) -> None:
    read = scarcity.compute_scarcity(seeded_db)
    payload = read.to_dict()
    assert json.loads(json.dumps(payload, ensure_ascii=False))
    assert payload["verdict"] in VERDICTS


# ---------------------------------------------------------------------------
# The decision terminal
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def payload(request):
    """A decision terminal built from the live database."""
    db_path = ROOT / "data" / "economist_hub.db"
    if not db_path.exists():
        pytest.skip("no live database to build the decision terminal from")
    return report.build_decision_terminal(db_path, with_charts=False)


def test_the_decision_terminal_carries_the_whole_output(payload) -> None:
    assert payload["verdict"]["health_score"]
    assert payload["verdict"]["condition"]
    assert payload["verdict"]["cycle"]
    assert payload["narrative"]
    assert len(payload["dimensions"]) == 8
    assert payload["regime"]["pillars"]
    assert payload["scarcity"]["verdict"] in VERDICTS
    assert payload["coverage"]
    assert payload["reference"]["books"]
    assert payload["reference"]["frameworks"]


def test_every_dimension_carries_its_evidence_and_its_citation(payload) -> None:
    for dimension in payload["dimensions"]:
        assert dimension["framework"], f"{dimension['key']} names no framework"
        assert dimension["citations"], f"{dimension['key']} cites nothing"
        assert dimension["observed"], f"{dimension['key']} observed nothing"


def test_the_document_quotes_the_score_the_terminal_shows(payload) -> None:
    """The document and the screen must never disagree about the headline."""
    score = payload["verdict"]["health_score"]
    shown = f"{report_score(score):.0f}"
    assert f"{score:.0f}" == shown
    html = report.render_decision_html(payload)
    assert f"economic health score of <strong>{shown}/100</strong>" in html


def test_the_document_has_a_clickable_contents(payload) -> None:
    html = report.render_decision_html(payload)
    anchors = set(re.findall(r'id="([a-z0-9\-]+)"', html))
    links = set(re.findall(r'href="#([a-z0-9\-]+)"', html))
    assert links, "the contents must link to its sections"
    assert links <= anchors, "every contents entry must point at a section"


def test_the_document_carries_the_scarcity_read_and_its_citations(payload) -> None:
    html = report.render_decision_html(payload)
    assert "scarcity effect" in html
    assert payload["scarcity"]["verdict"] in html
    assert "McConnell" in html, "the pages the readings come from must be printed"


def test_the_regime_carries_the_scarcity_attribution(payload) -> None:
    """The dollar's call cannot be quoted without what is carrying it."""
    attribution = payload["regime"]["scarcity"]
    assert attribution["verdict"] in VERDICTS
    assert attribution["observed"]
    assert attribution["implication"]


def test_the_document_states_what_is_carrying_the_dollar(payload) -> None:
    html = report.render_decision_html(payload)
    assert "What is carrying the dollar" in html
    assert payload["regime"]["scarcity"]["verdict"] in html


def test_the_document_carries_no_raw_markdown(payload) -> None:
    html = report.render_decision_html(payload)
    body = html.split("<body>", 1)[-1]
    assert "**" not in body, "emphasis markers must not reach the page"
    assert "<em>" in body or "<strong>" in body


@pytest.mark.skipif(
    report.find_browser() is None, reason="no browser that can print to PDF"
)
def test_the_decision_terminal_prints_to_pdf(payload) -> None:
    pdf = report.render_decision_pdf(payload)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 20_000
    from pypdf import PdfReader
    import io

    reader = PdfReader(io.BytesIO(pdf))
    assert len(reader.pages) >= 5
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Decision Terminal" in text


# ---------------------------------------------------------------------------
# Getting the document out of the application
# ---------------------------------------------------------------------------
def test_the_document_can_be_saved_to_downloads(tmp_path, monkeypatch) -> None:
    """The native window has to be able to put the document in the user's hands.

    The desktop shell is a WebView2 surface, where a browser download is
    awkward.  The save path copies the document to the Downloads folder and
    opens it, so the file always reaches the disk.
    """
    import app as terminal

    source = tmp_path / "decision_terminal.pdf"
    source.write_bytes(b"%PDF-1.4 a decision terminal")
    folder = tmp_path / "Downloads"
    opened: list[str] = []

    monkeypatch.setattr(terminal, "_downloads_folder", lambda: folder)
    monkeypatch.setattr(
        terminal.os, "startfile", lambda path: opened.append(str(path)), raising=False
    )

    ok, message = terminal._save_decision_pdf(source)

    assert ok is True, message
    saved = folder / "decision_terminal.pdf"
    assert saved.exists()
    assert saved.read_bytes() == b"%PDF-1.4 a decision terminal"
    assert opened == [str(saved)], "the document must be opened for the reader"
    assert str(saved) in message, "the message must say where the file is"


def test_a_document_that_was_never_written_is_reported(tmp_path) -> None:
    import app as terminal

    ok, message = terminal._save_decision_pdf(tmp_path / "missing.pdf")
    assert ok is False
    assert "not written to disk" in message


def test_the_desktop_window_allows_downloads() -> None:
    """pywebview cancels every download unless it is told to allow them.

    Without this the download button in the native window does nothing at
    all, and it does it silently.
    """
    import desktop_app

    assert desktop_app.enable_downloads() is True
    import webview

    assert webview.settings["ALLOW_DOWNLOADS"] is True
