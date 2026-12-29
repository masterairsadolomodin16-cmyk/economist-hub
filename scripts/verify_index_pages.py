"""Spot-check the reference index against the PDFs themselves.

Reads a handful of anchor pages and confirms the page the index points at
really does carry the chapter the index claims.  This is the check that the
printed-to-PDF offset is right, and that the citations can be opened.

Run:
    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts/verify_index_pages.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / "reference" / "index"

#: book id -> [(chapter number, a phrase that must appear on that page)]
ANCHORS: dict[str, list[tuple[int, str]]] = {
    "mcconnell-econ-21e": [
        (1, "Limits, Alternatives, and Choices"),
        (27, "Measuring Domestic Output and National Income"),
        (29, "Business Cycles, Unemployment, and Inflation"),
        (32, "Aggregate Demand and Aggregate Supply"),
        (36, "Interest Rates and Monetary Policy"),
        (41, "Balance of Payments"),
    ],
    "acemoglu-imeg-2009": [
        (1, "Economic Growth and"),
        (3, "Solow Model and the Data"),
        (8, "Neoclassical Growth Model"),
        (17, "Stochastic Growth Models"),
        (23, "Political Institutions and Economic Growth"),
    ],
}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    failures = 0
    for path in sorted(INDEX_DIR.glob("*.json")):
        index = json.loads(path.read_text(encoding="utf-8"))
        book_id = index["id"]
        anchors = ANCHORS.get(book_id, [])
        if not anchors:
            continue
        reader = PdfReader(str(ROOT / index["file"]))
        chapters = {
            chapter["number"]: chapter
            for part in index["parts"]
            for chapter in part["chapters"]
        }
        for number, phrase in anchors:
            chapter = chapters.get(number)
            if chapter is None:
                print(f"FAIL {book_id} ch {number}: not in the index")
                failures += 1
                continue
            pdf_page = chapter["pdf_page"]
            if pdf_page is None:
                print(
                    f"FAIL {book_id} ch {number:>2}: no page recorded in the index"
                )
                failures += 1
                continue
            text = reader.pages[pdf_page].extract_text() or ""
            flat = " ".join(text.split())
            if phrase.lower() in flat.lower():
                print(
                    f"OK   {book_id} ch {number:>2} -> pdf {pdf_page} "
                    f"(printed {chapter['printed_page']}): '{phrase}' found"
                )
            else:
                print(
                    f"FAIL {book_id} ch {number:>2} -> pdf {pdf_page} "
                    f"(printed {chapter['printed_page']}): '{phrase}' NOT found"
                )
                failures += 1
    print(f"\n{'PASS' if failures == 0 else f'{failures} FAILURE(S)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
