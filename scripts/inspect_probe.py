"""Inspect the textbook probe output: front matter and detected headings."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "data" / "textbook_probe.json"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    data = json.loads(PROBE.read_text(encoding="utf-8"))
    mode = sys.argv[1] if len(sys.argv) > 1 else "front"
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 8

    for book, info in data.items():
        print("=" * 100)
        print(f"BOOK: {book}   PAGES: {info['page_count']}")
        if mode == "front":
            for i, page in enumerate(info["front_matter"][:limit]):
                print(f"---- front page {i} ----")
                print(page[:1500])
        elif mode == "headings":
            shown = 0
            for entry in info["headings"]:
                lines = entry["lines"]
                if not lines:
                    continue
                print(f"[pdf page {entry['page']}] " + " | ".join(lines[:6]))
                shown += 1
                if shown >= limit:
                    break
        elif mode == "find":
            needle = sys.argv[2].lower()
            for entry in info["headings"]:
                for line in entry["lines"]:
                    if needle in line.lower():
                        print(f"[pdf page {entry['page']}] {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
