"""The analytical basis of the Economist Hub.

The terminal does not improvise its economics.  Every dimension it scores is
judged against a framework distilled from the reference textbooks in
``reference/textbooks/``, and every framework is recorded in
``reference/frameworks/frameworks.json`` with the question it asks, the
mechanism it relies on, the rules it applies and the pages it comes from.

Three rules govern how the catalogue is used.

**Observe first.**  A framework can only be applied to evidence that has been
observed.  :func:`ground` collects the observations - series, value, unit,
observation date and source - and refuses to conclude without them.  A
dimension with no observations is reported as not assessable rather than given
a neutral score.

**Compare second.**  Each observation is placed against the reference point
the framework names: the policy target, a reference rate of expansion, a
previous turning point, or the series' own trailing history.  The reference
that was used is stated with the reading.

**Conclude third.**  Only then is a reading classified, and the classification
is labelled as this platform's own analytical framework rather than an
official determination.

The catalogues are read from disk and cached.  Nothing in this module fetches
data, forecasts, or reads the PDFs at run time: the textbooks are the cited
source, and the distilled catalogue is what the terminal consults.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

LOGGER = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FRAMEWORK_DIR = ROOT / "reference" / "frameworks"
INDEX_DIR = ROOT / "reference" / "index"

CATALOGUE_FILE = FRAMEWORK_DIR / "frameworks.json"

#: Short labels for the textbooks, used when a citation is rendered.
BOOK_LABELS = {
    "mcconnell-econ-21e": "McConnell, Brue & Flynn, Economics 21e",
    "acemoglu-imeg-2009": "Acemoglu, Introduction to Modern Economic Growth",
}

#: The dimensions of the condition engine, in the order they are scored.
DIMENSIONS = (
    "growth",
    "labor",
    "inflation",
    "consumer",
    "business",
    "monetary",
    "fiscal_trade",
    "stability",
)

#: The pillars of the USD regime engine.
USD_PILLARS = ("growth", "inflation", "labor", "liquidity")


# ---------------------------------------------------------------------------
# Data objects
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Citation:
    """A pointer into the reference library, resolved to a page."""

    book: str
    chapter: int | None = None
    section: str | None = None
    label: str | None = None
    printed_page: int | None = None
    pdf_page: int | None = None

    @property
    def book_label(self) -> str:
        return BOOK_LABELS.get(self.book, self.book)

    def render(self) -> str:
        """The citation as it appears in the interface."""
        parts = [self.book_label]
        if self.chapter is not None:
            parts.append(f"ch. {self.chapter}")
        if self.section:
            parts.append(self.section)
        if self.printed_page is not None:
            parts.append(f"p. {self.printed_page}")
        rendered = ", ".join(parts)
        if self.pdf_page is not None:
            rendered += f" (PDF {self.pdf_page})"
        return rendered

    def to_dict(self) -> dict[str, Any]:
        return {
            "book": self.book,
            "book_label": self.book_label,
            "chapter": self.chapter,
            "section": self.section,
            "label": self.label,
            "printed_page": self.printed_page,
            "pdf_page": self.pdf_page,
            "rendered": self.render(),
        }


@dataclass(frozen=True)
class Rule:
    """One judgement rule of a framework."""

    id: str
    statement: str

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "statement": self.statement}


@dataclass(frozen=True)
class Framework:
    """One framework: how a block of data is judged."""

    id: str
    name: str
    dimension: str | None
    scope: tuple[str, ...]
    question: str
    mechanism: str
    rules: tuple[Rule, ...]
    indicators: tuple[str, ...]
    horizons: dict[str, str]
    citations: tuple[Citation, ...]

    @property
    def applies_to(self) -> tuple[str, ...]:
        return self.scope

    def rule(self, rule_id: str) -> Rule | None:
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "dimension": self.dimension,
            "scope": list(self.scope),
            "question": self.question,
            "mechanism": self.mechanism,
            "rules": [rule.to_dict() for rule in self.rules],
            "indicators": list(self.indicators),
            "horizons": dict(self.horizons),
            "citations": [citation.to_dict() for citation in self.citations],
        }


@dataclass
class Observation:
    """One piece of evidence, stated before any assessment is made."""

    series_id: str
    label: str
    value: float | None
    unit: str = ""
    obs_date: str | None = None
    source: str = "FRED"
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "series_id": self.series_id,
            "label": self.label,
            "value": self.value,
            "unit": self.unit,
            "obs_date": self.obs_date,
            "source": self.source,
            "detail": self.detail,
        }

    def render(self) -> str:
        if self.value is None:
            return f"{self.label}: no value stored"
        stamp = f", {self.obs_date}" if self.obs_date else ""
        unit = f" {self.unit}" if self.unit else ""
        return f"{self.label} {self.value:,.2f}{unit}{stamp} ({self.source})"


@dataclass
class Grounding:
    """The basis on which one dimension was assessed."""

    dimension: str
    framework: Framework
    observations: list[Observation] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    verdict: str = ""
    assessable: bool = False
    comparisons: list[str] = field(default_factory=list)

    @property
    def citations(self) -> tuple[Citation, ...]:
        return self.framework.citations

    def observed_text(self) -> str:
        """The evidence, stated before the assessment."""
        if not self.observations:
            return "No stored observations were available for this dimension."
        return "; ".join(observation.render() for observation in self.observations)

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "framework_id": self.framework.id,
            "framework": self.framework.name,
            "question": self.framework.question,
            "observed": [observation.to_dict() for observation in self.observations],
            "observed_text": self.observed_text(),
            "missing": list(self.missing),
            "verdict": self.verdict,
            "assessable": self.assessable,
            "comparisons": list(self.comparisons),
            "citations": [citation.to_dict() for citation in self.citations],
        }


# ---------------------------------------------------------------------------
# The library
# ---------------------------------------------------------------------------
class FrameworkLibrary:
    """The distilled frameworks and the index of the reference library."""

    def __init__(self, catalogue: dict[str, Any], books: dict[str, dict[str, Any]]) -> None:
        self.catalogue = catalogue
        self.books = books
        self.frameworks: dict[str, Framework] = {}
        for record in catalogue.get("frameworks", []):
            framework = self._framework(record)
            self.frameworks[framework.id] = framework

    # -- construction ----------------------------------------------------
    @staticmethod
    def _framework(record: dict[str, Any]) -> Framework:
        return Framework(
            id=record["id"],
            name=record["name"],
            dimension=record.get("dimension"),
            scope=tuple(record.get("scope", ())),
            question=record.get("question", ""),
            mechanism=record.get("mechanism", ""),
            rules=tuple(
                Rule(id=rule["id"], statement=rule["statement"])
                for rule in record.get("rules", [])
            ),
            indicators=tuple(record.get("indicators", ())),
            horizons=dict(record.get("horizons", {})),
            citations=tuple(
                Citation(
                    book=citation["book"],
                    chapter=citation.get("chapter"),
                    section=citation.get("section"),
                    label=citation.get("label"),
                    printed_page=citation.get("printed_page"),
                    pdf_page=citation.get("pdf_page"),
                )
                for citation in record.get("citations", [])
            ),
        )

    @classmethod
    def load(cls, catalogue_path: Path | None = None) -> "FrameworkLibrary":
        """Read the catalogue and the reference index from disk."""
        path = catalogue_path or CATALOGUE_FILE
        catalogue = json.loads(Path(path).read_text(encoding="utf-8"))
        books: dict[str, dict[str, Any]] = {}
        if INDEX_DIR.exists():
            for index_file in sorted(INDEX_DIR.glob("*.json")):
                index = json.loads(index_file.read_text(encoding="utf-8"))
                books[index["id"]] = index
        return cls(catalogue, books)

    # -- lookups ---------------------------------------------------------
    def by_id(self, framework_id: str) -> Framework | None:
        return self.frameworks.get(framework_id)

    def for_dimension(self, dimension: str) -> list[Framework]:
        """The frameworks that judge one dimension of the condition engine."""
        return [
            framework
            for framework in self.frameworks.values()
            if framework.dimension == dimension
        ]

    def for_scope(self, scope: str) -> list[Framework]:
        """The frameworks that govern one part of the assessment."""
        return [
            framework for framework in self.frameworks.values() if scope in framework.scope
        ]

    def for_usd_pillar(self, pillar: str) -> list[Framework]:
        """The frameworks that bear on one pillar of the USD regime."""
        if pillar == "liquidity":
            return [
                framework
                for framework in self.frameworks.values()
                if framework.dimension in {"monetary", "stability"}
            ]
        return self.for_dimension(pillar)

    def dimension_of(self, framework_id: str) -> str | None:
        framework = self.by_id(framework_id)
        return framework.dimension if framework else None

    # -- citations -------------------------------------------------------
    def resolve(self, citation: Citation) -> Citation:
        """Fill in the page numbers from the reference index.

        A citation that names a page keeps that page; its PDF page is derived
        from the book's own printed-to-PDF offset, because a section's page is
        not the chapter's page.
        """
        book = self.books.get(citation.book)
        if book is None:
            return citation
        printed = citation.printed_page
        pdf = citation.pdf_page
        offset = int(book.get("printed_to_pdf_offset", 0))
        if printed is not None:
            if pdf is None:
                pdf = printed + offset
            return Citation(
                book=citation.book,
                chapter=citation.chapter,
                section=citation.section,
                label=citation.label,
                printed_page=printed,
                pdf_page=pdf,
            )
        if citation.chapter is not None:
            chapter = self._chapter(book, citation.chapter)
            if chapter is not None:
                printed = chapter.get("printed_page")
                pdf = chapter.get("pdf_page")
                if pdf is None and printed is not None:
                    pdf = printed + offset
        return Citation(
            book=citation.book,
            chapter=citation.chapter,
            section=citation.section,
            label=citation.label,
            printed_page=printed,
            pdf_page=pdf,
        )

    @staticmethod
    def _chapter(book: dict[str, Any], number: int) -> dict[str, Any] | None:
        for part in book.get("parts", []):
            for chapter in part.get("chapters", []):
                if chapter.get("number") == number:
                    return chapter
        return None

    def resolved_citations(self, framework: Framework) -> list[Citation]:
        return [self.resolve(citation) for citation in framework.citations]

    def citation_text(self, framework: Framework) -> str:
        """A one-line citation for a framework."""
        citations = self.resolved_citations(framework)
        if not citations:
            return ""
        return "; ".join(citation.render() for citation in citations)

    # -- integrity -------------------------------------------------------
    def unresolved_citations(self) -> list[tuple[str, Citation]]:
        """Citations whose chapter cannot be found in the index."""
        problems: list[tuple[str, Citation]] = []
        for framework in self.frameworks.values():
            for citation in framework.citations:
                if citation.chapter is None:
                    continue
                book = self.books.get(citation.book)
                if book is None:
                    problems.append((framework.id, citation))
                    continue
                if self._chapter(book, citation.chapter) is None:
                    problems.append((framework.id, citation))
        return problems

    def uncovered_dimensions(self) -> list[str]:
        """Dimensions with no framework to judge them."""
        covered = {
            framework.dimension
            for framework in self.frameworks.values()
            if framework.dimension
        }
        return [dimension for dimension in DIMENSIONS if dimension not in covered]


# ---------------------------------------------------------------------------
# Grounding an assessment
# ---------------------------------------------------------------------------
_LIBRARY: FrameworkLibrary | None = None


def get_library() -> FrameworkLibrary:
    """The process-wide catalogue, read once."""
    global _LIBRARY
    if _LIBRARY is None:
        _LIBRARY = FrameworkLibrary.load()
    return _LIBRARY


def _observations_from_signals(signals: Sequence[dict[str, Any]]) -> list[Observation]:
    observations: list[Observation] = []
    for signal in signals:
        if not isinstance(signal, dict):
            continue
        series_id = str(signal.get("series_id") or "")
        label = str(signal.get("label") or series_id or "series")
        if not series_id and not label:
            continue
        value = signal.get("value")
        try:
            value = None if value is None else float(value)
        except (TypeError, ValueError):
            value = None
        observations.append(
            Observation(
                series_id=series_id,
                label=label,
                value=value,
                unit=str(signal.get("unit") or ""),
                obs_date=signal.get("obs_date"),
                source=str(signal.get("source") or "FRED"),
                detail=str(signal.get("detail") or ""),
            )
        )
    return observations


def _matching_rules(
    framework: Framework, dimension: str, condition: str, direction: str
) -> list[Rule]:
    """The rules of a framework that bear on a reading.

    A rule is selected when its identifier carries the dimension, or when the
    reading it describes matches the condition that was reached.
    """
    selected: list[Rule] = []
    tokens = {dimension, condition.lower().replace(" ", "_"), direction.lower()}
    for rule in framework.rules:
        rule_id = rule.id.lower()
        if any(token and token in rule_id for token in tokens):
            selected.append(rule)
    if not selected:
        selected = list(framework.rules[:1])
    return selected


def _ground_with(
    dimension: str,
    frameworks: Sequence[Framework],
    signals: Sequence[dict[str, Any]],
    *,
    condition: str = "",
    direction: str = "",
    library: FrameworkLibrary | None = None,
) -> Grounding:
    """Ground one reading in the first framework that covers it."""
    if not frameworks:
        raise KeyError(f"no framework covers {dimension!r}")
    framework = frameworks[0]
    observations = _observations_from_signals(signals)
    observed_ids = {observation.series_id for observation in observations if observation.series_id}
    missing = [
        indicator for indicator in framework.indicators if indicator not in observed_ids
    ]
    rules = _matching_rules(framework, dimension, condition, direction)
    verdict = " ".join(rule.statement for rule in rules)

    comparisons: list[str] = []
    for observation in observations:
        if observation.detail:
            comparisons.append(observation.detail)

    assessable = bool(observations)
    if not assessable:
        verdict = (
            "No stored observations are available for this dimension, so it cannot be "
            "assessed from the evidence held. The framework that would judge it is "
            f"recorded below for reference: {framework.name}."
        )

    return Grounding(
        dimension=dimension,
        framework=framework,
        observations=observations,
        missing=missing,
        verdict=verdict,
        assessable=assessable,
        comparisons=comparisons,
    )


def ground(
    dimension: str,
    signals: Sequence[dict[str, Any]],
    *,
    condition: str = "",
    direction: str = "",
    library: FrameworkLibrary | None = None,
) -> Grounding:
    """Ground one dimension in its frameworks, observing before concluding.

    ``signals`` are the signals the engine computed for the dimension.  The
    grounding reports the observations, the indicators the framework asked for
    that were not observed, and the rule that applies - or, where there is no
    evidence, says the dimension cannot be assessed.
    """
    lib = library or get_library()
    return _ground_with(
        dimension,
        lib.for_dimension(dimension),
        signals,
        condition=condition,
        direction=direction,
        library=lib,
    )


def ground_pillar(
    pillar: str,
    signals: Sequence[dict[str, Any]],
    *,
    library: FrameworkLibrary | None = None,
) -> Grounding:
    """Ground one pillar of the USD regime in its frameworks."""
    lib = library or get_library()
    return _ground_with(
        pillar,
        lib.for_usd_pillar(pillar),
        signals,
        library=lib,
    )


def ground_scope(
    scope: str,
    signals: Sequence[dict[str, Any]],
    *,
    condition: str = "",
    direction: str = "",
    library: FrameworkLibrary | None = None,
) -> list[Grounding]:
    """Ground every framework that governs a scope."""
    lib = library or get_library()
    groundings: list[Grounding] = []
    for framework in lib.for_scope(scope):
        observations = _observations_from_signals(signals)
        observed_ids = {
            observation.series_id for observation in observations if observation.series_id
        }
        missing = [
            indicator for indicator in framework.indicators if indicator not in observed_ids
        ]
        rules = _matching_rules(framework, framework.dimension or scope, condition, direction)
        groundings.append(
            Grounding(
                dimension=framework.dimension or scope,
                framework=framework,
                observations=observations,
                missing=missing,
                verdict=" ".join(rule.statement for rule in rules),
                assessable=bool(observations),
                comparisons=[
                    observation.detail for observation in observations if observation.detail
                ],
            )
        )
    return groundings


def theory_basis(
    dimension: str, library: FrameworkLibrary | None = None
) -> list[dict[str, Any]]:
    """The theoretical basis of a dimension, for display."""
    lib = library or get_library()
    basis: list[dict[str, Any]] = []
    for framework in lib.for_dimension(dimension):
        citations = lib.resolved_citations(framework)
        basis.append(
            {
                "id": framework.id,
                "name": framework.name,
                "question": framework.question,
                "mechanism": framework.mechanism,
                "rules": [rule.statement for rule in framework.rules],
                "citations": [citation.render() for citation in citations],
                "horizons": dict(framework.horizons),
            }
        )
    return basis


def indicator_coverage(
    available: Iterable[str],
    library: FrameworkLibrary | None = None,
) -> list[dict[str, Any]]:
    """Which framework indicators the stored data actually covers.

    This is the data-health view of the reference library: a framework can
    only judge a dimension from the series it names, so the gaps between the
    indicators a framework requires and the series the terminal holds are the
    readings it cannot make.  Nothing is inferred here - a series is either
    held or it is not.
    """
    lib = library or get_library()
    held = {str(series_id) for series_id in available if series_id}
    coverage: list[dict[str, Any]] = []
    for framework in lib.frameworks.values():
        required = [indicator for indicator in framework.indicators if indicator]
        present = [indicator for indicator in required if indicator in held]
        missing = [indicator for indicator in required if indicator not in held]
        coverage.append(
            {
                "id": framework.id,
                "name": framework.name,
                "dimension": framework.dimension,
                "scope": list(framework.scope),
                "required": required,
                "present": present,
                "missing": missing,
                "ratio": (len(present) / len(required)) if required else 0.0,
                "status": (
                    "complete"
                    if required and not missing
                    else "partial"
                    if present
                    else "uncovered"
                ),
            }
        )
    coverage.sort(key=lambda entry: (entry["dimension"] or "", entry["ratio"]))
    return coverage


def library_summary(library: FrameworkLibrary | None = None) -> dict[str, Any]:
    """A short description of the catalogue, for the interface and the docs."""
    lib = library or get_library()
    dimensions = {
        dimension: [
            framework.id for framework in lib.for_dimension(dimension)
        ]
        for dimension in DIMENSIONS
    }
    return {
        "version": lib.catalogue.get("version"),
        "frameworks": len(lib.frameworks),
        "books": {
            book_id: {
                "title": book.get("title"),
                "authors": book.get("authors"),
                "edition": book.get("edition"),
                "publisher": book.get("publisher"),
                "year": book.get("year"),
                "isbn": book.get("isbn"),
                "file": book.get("file"),
                "page_count": book.get("page_count"),
            }
            for book_id, book in lib.books.items()
        },
        "dimensions": dimensions,
        "scopes": sorted(
            {scope for framework in lib.frameworks.values() for scope in framework.scope}
        ),
        "discipline": lib.catalogue.get("discipline", {}),
    }


def all_observed_signals(assessment: dict[str, Any]) -> list[dict[str, Any]]:
    """Every signal of an assessment, across all its dimensions."""
    signals: list[dict[str, Any]] = []
    dimensions = assessment.get("dimensions", {})
    if isinstance(dimensions, dict):
        for dimension in dimensions.values():
            if isinstance(dimension, dict):
                for signal in dimension.get("signals", []) or []:
                    if isinstance(signal, dict):
                        signals.append(signal)
    return signals


def iter_frameworks(library: FrameworkLibrary | None = None) -> Iterable[Framework]:
    lib = library or get_library()
    return iter(lib.frameworks.values())
