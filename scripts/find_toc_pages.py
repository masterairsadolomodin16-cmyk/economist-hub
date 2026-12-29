"""List PDF pages that look like table-of-contents pages (build-time helper)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "cache" / "textbook_text"

TOC_LINE = re.compile(r"(?m)^.{6,70}?\s(\d{1,3})\s*$")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    needle = sys.argv[1] if len(sys.argv) > 1 else ""
    for f in sorted(CACHE_DIR.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        for pno, text in enumerate(data["pages"]):
            hits = TOC_LINE.findall(text)
            if len(hits) < 12:
                continue
            if needle and needle.lower() not in text.lower():
                continue
            print(f"===== {f.stem} | pdf page {pno} | {len(hits)} toc-like lines =====")
            print(text[:2600])
            print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
