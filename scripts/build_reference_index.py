"""Build the machine-readable index of the reference textbooks.

The index records *structure only* - part, chapter and section titles with
their page numbers - so an assessment can cite "McConnell ch. 32, p. 647
(PDF 683)" and the reader can open the book at that page.  No passage of the
copyrighted works is reproduced: the index is a table of contents, which is
factual metadata.

The table of contents is read from the PDF's own text coordinates rather than
from the flattened text layer.  Both books set their contents in columns with
an indent hierarchy, and the indent is what tells a sub-heading from a
heading whose title wrapped onto the next line - a distinction the flattened
text cannot make.  McConnell's contents run in two columns per page and
Acemoglu's in one; the reader below works out the columns from the page
number positions and keeps the reading order straight.

Run:
    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts/build_reference_index.py
"""

from __future__ import annotations

import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / "reference" / "index"

RE_CHAPTER = re.compile(r"^Chapter\s+(\d+)\s*(.*)$")
RE_CHAPTER_APPENDIX = re.compile(r"^Chapter\s+(\d+)\s+Appendix:?\s*(.*)$")
RE_APPENDIX = re.compile(r"^Appendix\s+([A-Z])\b\s*(.*)$")
RE_PART_ACEMOGLU = re.compile(r"^Part\s+([IVX]+):\s*(.*)$")
RE_PART_MCCONNELL = re.compile(r"^PART\s+([A-Z]+)\s*(.*)$")
RE_SECTION = re.compile(r"^([A-D]\.\d+|\d+\.\d+)\s+(.*)$")
RE_FEATURE = re.compile(r"^(Consider This|Last Word)\s*:\s*(.*)$")
RE_EPILOGUE = re.compile(r"^Epilogue\s*:?\s*(.*)$")
#: Back matter entries, whose page references carry a letter prefix
#: ("Glossary G-0", "Index I-1").  Two of them can share a line in
#: McConnell's contents, so the pattern allows for a pair.
RE_BACKMATTER = re.compile(
    r"^(?:Glossary|Index|Tables|Key Graphs)(?:[A-Z]-\d+)?"
    r"(?:\s+(?:Glossary|Index|Tables|Key Graphs)(?:[A-Z]-\d+)?)*$"
)

#: Running heads and other furniture that is never an entry.
NOISE_TEXT = {
    "contents",
    "index",
    "preface",
    "key graphs",
    "reviewers",
    "list of key graphs",
    "brief contents",
}

ROMAN_ONLY = re.compile(r"^[ivxlIVXL]{1,7}$")
#: The indent of a sub-heading below its heading, in points.
SUBHEADING_INDENT = 10.0
#: Two heading origins further apart than this are different columns.
COLUMN_GAP = 30.0
#: A digit chunk further than this from the text before it is a page number.
PAGE_GAP = 12.0


# ---------------------------------------------------------------------------
# Book specifications
# ---------------------------------------------------------------------------
@dataclass
class BookSpec:
    """One textbook and how its table of contents is laid out."""

    book_id: str
    title: str
    authors: list[str]
    edition: str
    publisher: str
    year: int
    isbn: str
    pdf_file: str
    toc_pages: range
    brief_contents_pages: range | None = None
    style: str = "acemoglu"
    multi_column: bool = False
    #: Whether the page number is set inline at the end of the heading text.
    #: Acemoglu sets it there; McConnell sets it in a separate, right-aligned
    #: chunk, so reading it inline would pick up digits that belong to the
    #: title itself ("The 12 Federal Reserve Banks").
    inline_page_numbers: bool = False


BOOKS = [
    BookSpec(
        book_id="acemoglu-imeg-2009",
        title="Introduction to Modern Economic Growth",
        authors=["Daron Acemoglu"],
        edition="First edition",
        publisher="Princeton University Press",
        year=2009,
        isbn="978-0-691-13292-1",
        pdf_file="reference/textbooks/Acemoglu - Introduction to Modern Economic Growth (2009).pdf",
        toc_pages=range(7, 15),
        style="acemoglu",
        inline_page_numbers=True,
    ),
    BookSpec(
        book_id="mcconnell-econ-21e",
        title="Economics: Principles, Problems, and Policies",
        authors=["Campbell R. McConnell", "Stanley L. Brue", "Sean M. Flynn"],
        edition="Twenty-First Edition",
        publisher="McGraw-Hill Education",
        year=2018,
        isbn="978-1-259-72322-3",
        pdf_file="reference/textbooks/McConnell Brue Flynn - Economics 21st Edition.pdf",
        toc_pages=range(25, 36),
        multi_column=True,
        brief_contents_pages=range(24, 25),
        style="mcconnell",
    ),
]


# ---------------------------------------------------------------------------
# Reading the table of contents
# ---------------------------------------------------------------------------
@dataclass
class TocLine:
    """One logical line of the table of contents."""

    pdf_page: int
    column: int
    y: float
    x: float
    text: str
    page_number: int | None = None
    origin: float = 0.0


@dataclass
class Entry:
    """A heading, with the indented sub-heading list that follows it."""

    text: str
    page_number: int | None = None
    subheadings: list[str] = field(default_factory=list)
    features: list[dict[str, Any]] = field(default_factory=list)

    def subheading_items(self) -> list[str]:
        joined = " ".join(self.subheadings)
        return [part.strip() for part in joined.split(" / ") if part.strip()]


def _clean(text: str) -> str:
    text = text.replace("Â­", "").replace("ï¬", "fi").replace("ï¬‚", "fl")
    text = text.replace("â€™", "'").replace("â€˜", "'")
    text = re.sub(r"(?<=[A-Za-z])(?=\d{1,2}\s)", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _page_chunks(reader: PdfReader, page_numbers: range) -> list[dict[str, Any]]:
    """The raw, positioned chunks of the contents pages, grouped into rows."""
    pages: list[dict[str, Any]] = []
    for pno in page_numbers:
        if pno >= len(reader.pages):
            continue
        chunks: list[tuple[float, float, str]] = []

        def visitor(text, cm, tm, font_dict, font_size) -> None:  # noqa: ANN001
            if text.strip():
                chunks.append((round(float(tm[5]), 1), float(tm[4]), text))

        reader.pages[pno].extract_text(visitor_text=visitor)

        by_y: dict[float, list[tuple[float, str]]] = {}
        for y, x, text in chunks:
            by_y.setdefault(y, []).append((x, text))
        rows = [
            {"y": y, "items": sorted(by_y[y], key=lambda item: item[0])}
            for y in sorted(by_y, reverse=True)
        ]
        pages.append({"pdf_page": pno, "rows": rows})
    return pages


def _row_runs(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Split one row into runs of text, each ending at a page number.

    A page number is a chunk of digits set far to the right of the text it
    belongs to; digits that sit close behind a word are part of it (``M1``,
    ``M2``), not a page.
    """
    runs: list[dict[str, Any]] = []
    current: list[tuple[float, str]] = []

    def close(page_number: int | None) -> None:
        nonlocal current
        if current:
            runs.append(
                {
                    "x": current[0][0],
                    "text": _clean("".join(chunk for _, chunk in current)),
                    "page_number": page_number,
                }
            )
        current = []

    previous_x: float | None = None
    previous_text = ""
    for x, text in row["items"]:
        stripped = text.strip()
        if stripped.isdigit():
            # A number set apart from the text is a page number; a number
            # glued to the end of a word ("M1", "Man725") is part of it.
            glued = (
                previous_x is not None
                and x - previous_x <= PAGE_GAP
                and not text[:1].isspace()
                and not previous_text[-1:].isspace()
            )
            if not glued:
                close(int(stripped))
                previous_x = x
                previous_text = text
                continue
        if ROMAN_ONLY.match(stripped):
            close(None)
            previous_x = x
            previous_text = text
            continue
        current.append((x, text))
        if len(current) >= 2 and current[-2][1][-1:].isalpha() and text[:1].isdigit():
            # A chunk boundary can fall between a word and its number
            # ("of" + "2007"); the space belongs there.
            current[-1] = (current[-1][0], current[-1][1] + " ")
        previous_x = x
        previous_text = text
    close(None)
    return [run for run in runs if re.search(r"[A-Za-z0-9]", run["text"])]


def _column_origins(runs: list[dict[str, Any]]) -> list[float]:
    """The left edge of each column of headings on a page.

    A heading is found by the run that sits in front of its page number, so
    the origins are the left edges of those runs.  Runs without a page number
    (a part title, a sub-heading list) sit at or just below the origin of the
    column they belong to and are folded into the nearest cluster.
    """
    candidates = sorted({run["x"] for run in runs})
    if not candidates:
        return []
    origins: list[float] = [candidates[0]]
    for value in candidates[1:]:
        if value - origins[-1] > COLUMN_GAP:
            origins.append(value)
    return origins


def _column_for(x: float, origins: list[float]) -> int:
    """The column a chunk belongs to: the nearest origin at or to its left."""
    index = 0
    for position, origin in enumerate(origins):
        if origin <= x + 0.5:
            index = position
        else:
            break
    return index


def _cluster(values: list[float], gap: float = COLUMN_GAP) -> list[float]:
    """Group values that sit within ``gap`` of each other, keeping the lowest."""
    origins: list[float] = []
    for value in sorted(values):
        if origins and value - origins[-1] <= gap:
            continue
        origins.append(value)
    return origins


def _read_lines(reader: PdfReader, spec: BookSpec) -> list[TocLine]:
    """The contents, as ordered logical lines.

    McConnell's contents run in two columns per page and the two columns
    share their row positions, so the chunks are assigned to a column before
    the lines are cut out of them; otherwise the two columns are spliced
    together line by line.
    """
    lines: list[TocLine] = []
    for page in _page_chunks(reader, spec.toc_pages):
        rows = page["rows"]

        # A heading is found by the run of text in front of its page number;
        # those runs start at the left edge of their column.
        candidates: list[float] = []
        for row in rows:
            for run in _row_runs(row):
                if run["page_number"] is not None:
                    candidates.append(run["x"])
        if candidates and spec.multi_column:
            origins = _cluster(candidates)
        else:
            starts = [row["items"][0][0] for row in rows if row["items"]]
            origins = [min(starts)] if starts else []

        staged: list[tuple[int, int, TocLine]] = []
        for row_index, row in enumerate(rows):
            buckets: dict[int, list[tuple[float, str]]] = {}
            for x, text in row["items"]:
                if spec.multi_column:
                    column = _column_for(x, origins)
                else:
                    column = 0
                buckets.setdefault(column, []).append((x, text))
            for column, items in buckets.items():
                for run in _row_runs({"items": items}):
                    text = run["text"]
                    page_number = run["page_number"]
                    if page_number is None and spec.inline_page_numbers:
                        inline = re.search(r"(?:^|\s)(\d{1,4})$", text)
                        if inline and not re.fullmatch(
                            r"(Chapter\s+\d+|PART\s+[A-Z]+|Part\s+[IVX]+:)", text
                        ):
                            page_number = int(inline.group(1))
                            text = text[: inline.start()].strip()
                    if not text or text.lower() in NOISE_TEXT:
                        continue
                    staged.append(
                        (
                            column,
                            row_index,
                            TocLine(
                                pdf_page=page["pdf_page"],
                                column=column,
                                y=row["y"],
                                x=run["x"],
                                text=text,
                                page_number=page_number,
                                origin=origins[column] if origins else run["x"],
                            ),
                        )
                    )

        staged.sort(key=lambda item: (item[0], item[1]))
        lines.extend(line for _, _, line in staged)
    return lines


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------
def _assemble_acemoglu(lines: list[TocLine]) -> list[Entry]:
    """Acemoglu's contents: part, chapter and numbered section entries."""
    entries: list[Entry] = []
    for line in lines:
        if RE_PART_ACEMOGLU.match(line.text) or RE_CHAPTER.match(line.text):
            entries.append(Entry(text=line.text, page_number=line.page_number))
            continue
        if RE_SECTION.match(line.text) or RE_APPENDIX.match(line.text):
            entries.append(Entry(text=line.text, page_number=line.page_number))
            continue
        if RE_EPILOGUE.match(line.text):
            entries.append(Entry(text=line.text, page_number=line.page_number))
            continue
        # The tail of a chapter title, which carries the chapter's page.
        if entries and entries[-1].page_number is None:
            entries[-1].text = f"{entries[-1].text} {line.text}".strip()
            entries[-1].page_number = line.page_number
            continue
        entries.append(Entry(text=line.text, page_number=line.page_number))
    return entries


def _assemble_mcconnell(lines: list[TocLine]) -> list[Entry]:
    """McConnell's contents: a heading level and an indented sub-heading level."""
    entries: list[Entry] = []
    current: Entry | None = None
    pending_feature: dict[str, Any] | None = None
    for line in lines:
        feature = RE_FEATURE.match(line.text)
        if feature:
            pending_feature = {
                "kind": feature.group(1),
                "title": _clean(feature.group(2)),
                "printed_page": line.page_number,
            }
            if current is not None:
                current.features.append(pending_feature)
            continue
        if pending_feature is not None:
            if pending_feature["printed_page"] is None:
                # The tail of a feature title, which carries its page.
                pending_feature["title"] = (
                    f"{pending_feature['title']} {line.text}".strip()
                )
                pending_feature["printed_page"] = line.page_number
                pending_feature = None
                continue
            # The feature already had its page, so this line is not its tail.
            pending_feature = None
        indented = (line.x - line.origin) >= SUBHEADING_INDENT
        if indented and line.page_number is None:
            # A sub-heading list belongs to the heading above it.
            if current is not None:
                current.subheadings.append(line.text)
            continue
        if (
            current is not None
            and current.page_number is None
            and not re.fullmatch(r"Chapter\s+\d+", current.text)
            and not re.fullmatch(r"Chapter\s+\d+", line.text)
            and not RE_PART_MCCONNELL.match(line.text)
            and not RE_PART_ACEMOGLU.match(line.text)
        ):
            # A heading whose title wrapped onto this line.
            current.text = f"{current.text} {line.text}".strip()
            current.page_number = line.page_number
            continue
        current = Entry(text=line.text, page_number=line.page_number)
        entries.append(current)
    return entries


def _offset(pages: list[str]) -> int:
    """The modal PDF-page minus printed-page offset."""
    counts: dict[int, int] = {}
    for pno, text in enumerate(pages):
        folios = re.findall(r"(?m)^\s*(\d{1,4})\s*$", text)
        if not folios:
            continue
        printed = int(folios[-1])
        if printed < 1 or printed > len(pages):
            continue
        counts[pno - printed] = counts.get(pno - printed, 0) + 1
    if not counts:
        raise RuntimeError("no folio found - cannot calibrate page offset")
    return max(counts.items(), key=lambda kv: kv[1])[0]


def _page_fields(printed: int | None, offset: int) -> dict[str, Any]:
    return {
        "printed_page": printed,
        "pdf_page": None if printed is None else printed + offset,
    }


# ---------------------------------------------------------------------------
# Brief contents (McConnell's part grouping)
# ---------------------------------------------------------------------------
def _parse_brief_contents(text: str) -> list[dict[str, Any]]:
    """Read McConnell's BRIEF CONTENTS page.

    McConnell's full table of contents runs in two columns, so the text layer
    interleaves the columns and the part a chapter belongs to cannot be read
    off it.  The BRIEF CONTENTS page lists each part with its chapters in a
    single column and is authoritative, so it is used for the grouping.
    """
    parts: list[dict[str, Any]] = []
    label: str | None = None
    pending: list[str] = []
    chapters: list[int] = []
    chapter_number: int | None = None

    def finish_chapter() -> None:
        nonlocal chapter_number
        if chapter_number is not None:
            chapters.append(chapter_number)
        chapter_number = None

    def finish_part() -> None:
        nonlocal label, pending, chapters
        title = " ".join(pending).strip()
        printed = None
        page_match = re.search(r"\s(\d{1,4})$", title)
        if page_match:
            printed = int(page_match.group(1))
            title = title[: page_match.start()].strip()
        if label is not None:
            parts.append(
                {
                    "label": label,
                    "title": title,
                    "printed_page": printed,
                    "chapters": chapters,
                }
            )
        label, pending, chapters = None, [], []

    for raw in text.splitlines():
        line = _clean(raw)
        if not line:
            continue
        if re.match(r"^(Tables|Glossary|Index)\b", line):
            break
        part_match = RE_PART_MCCONNELL.match(line)
        if part_match:
            finish_chapter()
            finish_part()
            label = part_match.group(1)
            inline = part_match.group(2).strip()
            if inline:
                pending.append(inline)
            continue
        chapter_match = re.match(r"^(\d{1,2})\s+(.+)$", line)
        if chapter_match and label is not None:
            finish_chapter()
            chapter_number = int(chapter_match.group(1))
            continue
        if chapter_number is not None:
            if re.search(r"\s(\d{1,4})$", line):
                finish_chapter()
            continue
        if label is not None and not chapters:
            pending.append(line)
    finish_chapter()
    finish_part()
    return parts


# ---------------------------------------------------------------------------
# Index construction
# ---------------------------------------------------------------------------
def _page_texts(reader: PdfReader) -> list[str]:
    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:  # pragma: no cover - defensive
            pages.append("")
    return pages


def build(spec: BookSpec) -> dict[str, Any]:
    reader = PdfReader(str(ROOT / spec.pdf_file))
    pages = _page_texts(reader)
    offset = _offset(pages)

    lines = _read_lines(reader, spec)
    entries = (
        _assemble_mcconnell(lines) if spec.style == "mcconnell" else _assemble_acemoglu(lines)
    )

    parts: list[dict[str, Any]] = []
    appendices: list[dict[str, Any]] = []
    backmatter: list[dict[str, Any]] = []
    all_chapters: list[dict[str, Any]] = []

    current_part: dict[str, Any] | None = None
    current_chapter: dict[str, Any] | None = None
    current_appendix: dict[str, Any] | None = None
    pending_chapter_number: int | None = None

    def open_part(title: str, printed: int | None) -> dict[str, Any]:
        return {
            "number": 0,
            "title": _clean(title),
            "label": None,
            **_page_fields(printed, offset),
            "chapters": [],
        }

    def new_chapter(number: int, title: str, printed: int | None, features) -> dict[str, Any]:
        return {
            "number": number,
            "title": _clean(title),
            **_page_fields(printed, offset),
            "sections": [],
            "features": [
                {
                    "kind": feature["kind"],
                    "title": feature["title"],
                    **_page_fields(feature["printed_page"], offset),
                }
                for feature in features
            ],
        }

    for entry in entries:
        text = entry.text
        page = entry.page_number

        part_match = RE_PART_ACEMOGLU.match(text) or RE_PART_MCCONNELL.match(text)
        if part_match:
            marker = RE_PART_ACEMOGLU.match(text) or RE_PART_MCCONNELL.match(text)
            title = marker.group(2) if marker else ""
            current_part = open_part(title, page)
            current_part["label"] = part_match.group(1)
            parts.append(current_part)
            current_chapter = None
            current_appendix = None
            continue

        chapter_appendix = RE_CHAPTER_APPENDIX.match(text)
        if chapter_appendix:
            if current_chapter is not None:
                current_chapter["appendix"] = {
                    "title": _clean(chapter_appendix.group(2)),
                    **_page_fields(page, offset),
                }
            continue

        chapter_match = RE_CHAPTER.match(text)
        if chapter_match:
            number = int(chapter_match.group(1))
            title = chapter_match.group(2).strip()
            if current_appendix is not None:
                current_appendix["sections"].append(
                    {
                        "label": f"Chapter {number}",
                        "title": _clean(title),
                        **_page_fields(page, offset),
                    }
                )
                continue
            if not title:
                # A bare "Chapter N" marker: the title is the next entry.
                pending_chapter_number = number
                continue
            current_chapter = new_chapter(number, title, page, entry.features)
            if current_part is None:
                current_part = open_part("", None)
                parts.append(current_part)
            current_part["chapters"].append(current_chapter)
            all_chapters.append(current_chapter)
            pending_chapter_number = None
            continue

        appendix_match = RE_APPENDIX.match(text)
        if appendix_match:
            label = appendix_match.group(1)
            title = appendix_match.group(2)
            if current_appendix is not None and any(
                existing["label"] == label for existing in appendices
            ):
                current_appendix["sections"].append(
                    {
                        "label": f"Appendix {label}",
                        "title": _clean(title),
                        **_page_fields(page, offset),
                    }
                )
                continue
            current_appendix = {
                "label": label,
                "title": _clean(title),
                **_page_fields(page, offset),
                "sections": [],
            }
            appendices.append(current_appendix)
            current_chapter = None
            continue

        feature_match = RE_FEATURE.match(text)
        if feature_match:
            if current_chapter is not None:
                current_chapter["features"].append(
                    {
                        "kind": feature_match.group(1),
                        "title": _clean(feature_match.group(2)),
                        **_page_fields(page, offset),
                    }
                )
            continue

        section_match = RE_SECTION.match(text)
        if section_match:
            label = section_match.group(1)
            title = section_match.group(2)
            entry_obj = {
                "label": label,
                "title": _clean(title),
                **_page_fields(page, offset),
            }
            if current_chapter is not None:
                current_chapter["sections"].append(entry_obj)
            elif appendices:
                appendices[-1]["sections"].append(entry_obj)
            continue

        epilogue_match = RE_EPILOGUE.match(text)
        if epilogue_match:
            backmatter.append(
                {
                    "label": "Epilogue",
                    "title": _clean(epilogue_match.group(1)),
                    **_page_fields(page, offset),
                }
            )
            current_chapter = None
            continue

        if RE_BACKMATTER.match(text):
            for found in re.finditer(
                r"(Glossary|Index|Tables|Key Graphs)([A-Z]-\d+)?", text
            ):
                backmatter.append(
                    {
                        "label": found.group(1),
                        "title": found.group(1),
                        "printed_page": None,
                        "pdf_page": None,
                        "page_label": found.group(2),
                    }
                )
            current_chapter = None
            continue

        if pending_chapter_number is not None:
            # The title of the chapter whose marker came before it.
            current_chapter = new_chapter(
                pending_chapter_number, text, page, entry.features
            )
            if current_part is None:
                current_part = open_part("", None)
                parts.append(current_part)
            current_part["chapters"].append(current_chapter)
            all_chapters.append(current_chapter)
            pending_chapter_number = None
            continue

        # A plain heading inside the current chapter.
        if current_chapter is not None:
            section = {
                "label": None,
                "title": _clean(text),
                **_page_fields(page, offset),
            }
            items = entry.subheading_items()
            if items:
                section["subheadings"] = items
            current_chapter["sections"].append(section)
            for feature in entry.features:
                current_chapter["features"].append(
                    {
                        "kind": feature["kind"],
                        "title": feature["title"],
                        **_page_fields(feature["printed_page"], offset),
                    }
                )
        else:
            backmatter.append(
                {"label": None, "title": _clean(text), **_page_fields(page, offset)}
            )

    if spec.brief_contents_pages:
        brief = _parse_brief_contents(
            "\n".join(pages[p] for p in spec.brief_contents_pages if p < len(pages))
        )
        if brief:
            by_number = {chapter["number"]: chapter for chapter in all_chapters}
            grouped: list[dict[str, Any]] = []
            used: set[int] = set()
            for index_number, brief_part in enumerate(brief, start=1):
                part = open_part(brief_part["title"], brief_part.get("printed_page"))
                part["number"] = index_number
                part["label"] = brief_part["label"]
                for number in brief_part["chapters"]:
                    chapter = by_number.get(number)
                    if chapter is None:
                        continue
                    used.add(number)
                    part["chapters"].append(chapter)
                grouped.append(part)
            leftovers = [c for c in all_chapters if c["number"] not in used]
            if leftovers:
                extra = open_part("", None)
                extra["number"] = len(grouped) + 1
                extra["chapters"] = leftovers
                grouped.append(extra)
            parts = grouped

    return {
        "id": spec.book_id,
        "title": spec.title,
        "authors": spec.authors,
        "edition": spec.edition,
        "publisher": spec.publisher,
        "year": spec.year,
        "isbn": spec.isbn,
        "file": spec.pdf_file,
        "page_count": len(reader.pages),
        "printed_to_pdf_offset": offset,
        "note": (
            "Structural metadata only - part, chapter and section titles with "
            "page numbers, so an assessment can cite a page that can be opened. "
            "No passage of the copyrighted work is reproduced."
        ),
        "parts": parts,
        "appendices": appendices,
        "backmatter": backmatter,
    }


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    for spec in BOOKS:
        index = build(spec)
        out = INDEX_DIR / f"{spec.book_id}.json"
        out.write_text(json.dumps(index, indent=1, ensure_ascii=False), encoding="utf-8")
        chapters = sum(len(part["chapters"]) for part in index["parts"])
        sections = sum(
            len(chapter["sections"])
            for part in index["parts"]
            for chapter in part["chapters"]
        )
        features = sum(
            len(chapter["features"])
            for part in index["parts"]
            for chapter in part["chapters"]
        )
        print(
            f"{spec.book_id}: {len(index['parts'])} parts, {chapters} chapters, "
            f"{sections} sections, {features} features, "
            f"{len(index['appendices'])} appendices, "
            f"offset {index['printed_to_pdf_offset']:+d} -> {out.name}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
