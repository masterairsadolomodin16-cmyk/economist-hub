"""Search the cached textbook page text (build-time helper).

Usage:
    python scripts/search_textbooks.py "<phrase>" [--book acemoglu|mcconnell] [--ctx N] [--pages N]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "cache" / "textbook_text"


def load_books() -> dict[str, dict]:
    books = {}
    for f in sorted(CACHE_DIR.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        books[f.stem] = data
    return books


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    needle = args[0] if args else ""
    book_filter = None
    ctx = 0
    max_pages = 40
    for flag in flags:
        if flag.startswith("--book="):
            book_filter = flag.split("=", 1)[1]
        elif flag.startswith("--ctx="):
            ctx = int(flag.split("=", 1)[1])
        elif flag.startswith("--pages="):
            max_pages = int(flag.split("=", 1)[1])

    pattern = re.compile(needle, re.IGNORECASE)
    shown = 0
    for stem, data in load_books().items():
        if book_filter and book_filter.lower() not in stem:
            continue
        for pno, text in enumerate(data["pages"]):
            if not pattern.search(text):
                continue
            shown += 1
            if shown > max_pages:
                print("... (truncated)")
                return 0
            print(f"===== {stem} | pdf page {pno} =====")
            lines = text.splitlines()
            for i, line in enumerate(lines):
                if pattern.search(line):
                    lo = max(0, i - ctx)
                    hi = min(len(lines), i + ctx + 1)
                    print("\n".join(lines[lo:hi]))
                    print("  ...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
