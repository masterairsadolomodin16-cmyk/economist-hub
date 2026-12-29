"""Calibrate the printed-page -> PDF-page offset for each textbook.

Build-time helper.  A citation that says "p. 597" is only useful if it can be
opened, so the index records both the printed page and the PDF page.

The printed page number is the last standalone number on the page (the folio),
which is how both books mark themselves.

Usage:
    python scripts/calibrate_offsets.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "cache" / "textbook_text"

FOLIO = re.compile(r"(?m)^\s*(\d{1,4})\s*$")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for f in sorted(CACHE_DIR.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        pages = data["pages"]
        offsets: Counter[int] = Counter()
        for pno, text in enumerate(pages):
            folios = FOLIO.findall(text)
            if not folios:
                continue
            printed = int(folios[-1])
            if printed < 1 or printed > len(pages):
                continue
            offsets[pno - printed] += 1
        common = offsets.most_common(4)
        print(f"== {f.stem}  ({len(pages)} pages)")
        for offset, hits in common:
            print(f"   offset {offset:+d}  -> {hits} pages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
