"""The reference library and the framework catalogue.

These tests are the guard on the evaluation tool set: a framework that cites
a page the reader cannot open, a dimension with no framework, or an
assessment that concludes without observing anything would all be failures
here.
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

from analytics import frameworks as fw  # noqa: E402
from analytics.economic_condition import DIMENSION_KEYS, analyze_economy  # noqa: E402

BOOK_IDS = ("acemoglu-imeg-2009", "mcconnell-econ-21e")


@pytest.fixture(scope="module")
def library() -> fw.FrameworkLibrary:
    return fw.FrameworkLibrary.load()


# ---------------------------------------------------------------------------
# The reference index
# ---------------------------------------------------------------------------
def test_the_textbooks_are_in_the_repository() -> None:
    books = sorted((ROOT / "reference" / "textbooks").glob("*.pdf"))
    assert len(books) == 2, "both textbooks should be vendored under reference/textbooks"
    assert any("Acemoglu" in book.name for book in books)
    assert any("McConnell" in book.name for book in books)


def test_the_index_covers_every_chapter(library: fw.FrameworkLibrary) -> None:
    """Every chapter of both books is indexed with a page that can be opened."""
    expected = {"acemoglu-imeg-2009": 23, "mcconnell-econ-21e": 42}
    for book_id, count in expected.items():
        book = library.books[book_id]
        chapters = [
            chapter
            for part in book["parts"]
            for chapter in part["chapters"]
        ]
        assert len(chapters) == count, f"{book_id} should index {count} chapters"
        numbers = [chapter["number"] for chapter in chapters]
        assert numbers == list(range(1, count + 1)), f"{book_id} chapters are out of order"
        for chapter in chapters:
            assert chapter["printed_page"], f"{book_id} ch {chapter['number']} has no page"
            assert chapter["pdf_page"], f"{book_id} ch {chapter['number']} has no PDF page"
            assert chapter["title"], f"{book_id} ch {chapter['number']} has no title"


def test_the_pdf_page_offset_is_consistent(library: fw.FrameworkLibrary) -> None:
    """The PDF page is the printed page plus the book's own offset."""
    for book_id in BOOK_IDS:
        book = library.books[book_id]
        offset = book["printed_to_pdf_offset"]
        assert offset > 0
        for part in book["parts"]:
            for chapter in part["chapters"]:
                assert chapter["pdf_page"] == chapter["printed_page"] + offset


def test_the_index_files_point_at_the_vendored_books(library: fw.FrameworkLibrary) -> None:
    for book_id in BOOK_IDS:
        book = library.books[book_id]
        path = ROOT / book["file"]
        assert path.exists(), f"{book_id} points at a missing file"
        assert path.suffix == ".pdf"


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------
def test_every_dimension_has_a_framework(library: fw.FrameworkLibrary) -> None:
    assert library.uncovered_dimensions() == []
    for dimension in DIMENSION_KEYS:
        frameworks = library.for_dimension(dimension)
        assert frameworks, f"{dimension} has no framework"


def test_every_framework_is_complete(library: fw.FrameworkLibrary) -> None:
    for framework in library.frameworks.values():
        assert framework.name
        assert framework.question.endswith("?") or framework.question
        assert framework.mechanism
        assert framework.rules, f"{framework.id} has no rules"
        assert framework.indicators, f"{framework.id} names no indicators"
        for horizon in ("past", "present", "future"):
            assert framework.horizons.get(horizon), f"{framework.id} has no {horizon} horizon"
        assert framework.citations, f"{framework.id} cites nothing"


def test_every_citation_resolves_to_a_real_chapter(library: fw.FrameworkLibrary) -> None:
    assert library.unresolved_citations() == []


def _normalise(text: str | None) -> str:
    """Compare section titles without their typesetting or punctuation."""
    if not text:
        return ""
    return re.sub(r"[^a-z0-9]+", "", text).lower()


def test_every_cited_page_matches_the_index(library: fw.FrameworkLibrary) -> None:
    """A citation's page must be the page its chapter, section or feature opens on."""
    for framework in library.frameworks.values():
        for citation in framework.citations:
            if citation.chapter is None:
                continue
            book = library.books[citation.book]
            chapters = {
                chapter["number"]: chapter
                for part in book["parts"]
                for chapter in part["chapters"]
            }
            chapter = chapters[citation.chapter]
            expected = chapter["printed_page"]
            if citation.section:
                wanted = _normalise(citation.section)
                # A citation may name the chapter itself, one of its
                # sections, or one of McConnell's boxed features
                # ("Consider This", "Last Word"), so all three are searched.
                candidates: list[tuple[str, int]] = [
                    (_normalise(chapter.get("title")), chapter["printed_page"])
                ]
                for section in chapter.get("sections", []):
                    label = section.get("label")
                    title = section.get("title")
                    candidates.append((_normalise(title), section["printed_page"]))
                    candidates.append((_normalise(label), section["printed_page"]))
                    candidates.append(
                        (_normalise(f"{label} {title}"), section["printed_page"])
                    )
                for feature in chapter.get("features", []):
                    title = feature.get("title")
                    candidates.append((_normalise(title), feature["printed_page"]))
                    candidates.append(
                        (
                            _normalise(f"{feature.get('kind')} {title}"),
                            feature["printed_page"],
                        )
                    )
                matches = [page for name, page in candidates if wanted and name == wanted]
                assert matches, (
                    f"{framework.id} cites {citation.book} ch {citation.chapter} "
                    f"({citation.section}), which is not in the index"
                )
                expected = matches[0]
            assert citation.printed_page == expected, (
                f"{framework.id} cites {citation.book} ch {citation.chapter} "
                f"({citation.section}) at p. {citation.printed_page}, but the index "
                f"puts it on p. {expected}"
            )


def test_the_citations_render_with_an_openable_page(library: fw.FrameworkLibrary) -> None:
    for framework in library.frameworks.values():
        for citation in library.resolved_citations(framework):
            rendered = citation.render()
            assert "PDF" in rendered, f"{framework.id} citation has no PDF page: {rendered}"
            assert citation.pdf_page and citation.pdf_page > 0


def test_the_catalogue_is_committed_as_json() -> None:
    path = ROOT / "reference" / "frameworks" / "frameworks.json"
    assert path.exists()
    catalogue = json.loads(path.read_text(encoding="utf-8"))
    assert catalogue["version"]
    assert catalogue["discipline"]["steps"]
    assert len(catalogue["frameworks"]) >= 20


# ---------------------------------------------------------------------------
# The discipline
# ---------------------------------------------------------------------------
def test_grounding_without_evidence_refuses_to_conclude(library: fw.FrameworkLibrary) -> None:
    grounding = fw.ground("growth", [], library=library)
    assert grounding.assessable is False
    assert "cannot be assessed" in grounding.verdict
    assert grounding.observations == []


def test_grounding_records_the_observations(library: fw.FrameworkLibrary) -> None:
    signals = [
        {
            "series_id": "GDPC1",
            "label": "Real GDP",
            "value": 2.4,
            "unit": "%",
            "obs_date": "2026-09-01",
            "source": "FRED",
            "detail": "+2.40% (0.70% vs reference)",
        }
    ]
    grounding = fw.ground("growth", signals, library=library)
    assert grounding.assessable is True
    assert len(grounding.observations) == 1
    observation = grounding.observations[0]
    assert observation.series_id == "GDPC1"
    assert observation.obs_date == "2026-09-01"
    assert observation.source == "FRED"
    assert "Real GDP" in grounding.observed_text()


def test_grounding_discloses_the_indicators_it_could_not_see(
    library: fw.FrameworkLibrary,
) -> None:
    grounding = fw.ground("growth", [], library=library)
    assert grounding.missing
    assert "GDPC1" in grounding.missing


def test_every_usd_pillar_has_a_framework(library: fw.FrameworkLibrary) -> None:
    for pillar in fw.USD_PILLARS:
        assert library.for_usd_pillar(pillar), f"{pillar} has no framework"


def test_indicator_coverage_states_what_the_data_cannot_support(
    library: fw.FrameworkLibrary,
) -> None:
    """A data gap must be visible as the reading it prevents."""
    coverage = fw.indicator_coverage(["GDPC1"], library=library)
    entry = next(item for item in coverage if item["id"] == "ad_as")
    assert "GDPC1" in entry["present"]
    assert "UNRATE" in entry["missing"]
    assert entry["status"] == "partial"
    assert entry["required"]


def test_no_framework_claims_coverage_without_data(
    library: fw.FrameworkLibrary,
) -> None:
    coverage = fw.indicator_coverage([], library=library)
    assert coverage
    assert all(entry["status"] == "uncovered" for entry in coverage)


def test_the_library_summary_reports_the_books(library: fw.FrameworkLibrary) -> None:
    summary = fw.library_summary(library)
    assert summary["frameworks"] == len(library.frameworks)
    assert set(summary["books"]) == set(BOOK_IDS)
    for book in summary["books"].values():
        assert book["title"]
        assert book["authors"]
        assert book["isbn"]


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------
def test_the_assessment_grounds_every_dimension(seeded_db) -> None:
    assessment = analyze_economy(seeded_db)
    assert set(assessment.dimensions) == set(DIMENSION_KEYS)
    for key, dimension in assessment.dimensions.items():
        assert dimension.framework.get("id"), f"{key} carries no framework"
        assert dimension.framework.get("citations"), f"{key} carries no citation"
        assert "observed" in dimension.evidence
        assert "assessable" in dimension.evidence


def test_the_assessment_states_the_observed_data_before_the_judgement(
    seeded_db,
) -> None:
    assessment = analyze_economy(seeded_db)
    for key, dimension in assessment.dimensions.items():
        if not dimension.signals:
            continue
        observed = dimension.evidence.get("observed_text", "")
        assert observed
        assert "no stored observations" not in observed.lower()


def test_a_dimension_without_evidence_is_not_classified(seeded_db) -> None:
    """A conclusion needs something to have been observed first."""
    assessment = analyze_economy(seeded_db)
    business = assessment.dimensions["business"]
    if not business.signals:
        assert business.condition == "n/a"
        assert business.evidence.get("assessable") is False


def test_the_executive_assessment_carries_the_analytical_basis(seeded_db) -> None:
    assessment = analyze_economy(seeded_db)
    titles = [section["title"] for section in assessment.executive_sections]
    assert "ANALYTICAL BASIS" in titles
    basis = assessment.theoretical_basis
    assert basis
    for entry in basis:
        assert entry["name"]
        assert entry["citations"]
        assert entry["question"]


def test_the_dimension_sections_name_their_framework(seeded_db) -> None:
    assessment = analyze_economy(seeded_db)
    bodies = "\n".join(section["body"] for section in assessment.executive_sections)
    assert "Judged against" in bodies
    assert "Observed first" in bodies


def test_the_regime_pillars_are_grounded(seeded_db) -> None:
    from analytics.usd_regime import compute_regime

    report = compute_regime(seeded_db)
    assert report.pillars
    for key, pillar in report.pillars.items():
        assert pillar.framework.get("id"), f"pillar {key} carries no framework"
        assert pillar.framework.get("citations"), f"pillar {key} carries no citation"
