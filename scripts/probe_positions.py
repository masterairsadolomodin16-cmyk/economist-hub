"""Inspect text coordinates on a PDF page (build-time helper).

Usage:
    python scripts/probe_positions.py mcconnell 32
"""

from __future__ import annotations

import sys
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT / "reference" / "textbooks"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pattern, page_no = sys.argv[1], int(sys.argv[2])
    for book in sorted(BOOKS_DIR.glob("*.pdf")):
        if pattern.lower() not in book.name.lower():
            continue
        reader = PdfReader(str(book))
        chunks: list[tuple[float, float, str]] = []

        def visitor(text, cm, tm, font_dict, font_size):  # noqa: ANN001
            if text.strip():
                chunks.append((round(tm[5], 1), round(tm[4], 1), text))

        reader.pages[page_no].extract_text(visitor_text=visitor)
        for y, x, text in chunks:
            print(f"y={y:>8} x={x:>7} | {text!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
