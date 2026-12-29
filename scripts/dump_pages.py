"""Dump the raw text of specific PDF pages for review (build-time helper)."""

from __future__ import annotations

import sys
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT / "reference" / "textbooks"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pattern = sys.argv[1]
    pages = sys.argv[2] if len(sys.argv) > 2 else "0-3"
    if "-" in pages:
        lo, hi = pages.split("-", 1)
        rng = range(int(lo), int(hi) + 1)
    else:
        rng = [int(p) for p in pages.split(",")]

    for book in sorted(BOOKS_DIR.glob(f"*{pattern}*.pdf")):
        reader = PdfReader(str(book))
        print("#" * 100)
        print(f"# {book.name}  ({len(reader.pages)} pages)")
        print("#" * 100)
        for p in rng:
            if p >= len(reader.pages):
                continue
            print(f"-------- PDF PAGE {p} --------")
            try:
                print(reader.pages[p].extract_text() or "")
            except Exception as exc:
                print(f"<<error {exc}>>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
