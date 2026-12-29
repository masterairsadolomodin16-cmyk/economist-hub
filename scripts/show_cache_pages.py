"""Print a PDF page range from the cached textbook text (build-time helper)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "data" / "cache" / "textbook_text"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    needle = sys.argv[1]
    lo, hi = sys.argv[2].split("-", 1)
    for f in sorted(CACHE_DIR.glob("*.json")):
        if needle.lower() not in f.stem.lower():
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        for pno in range(int(lo), int(hi) + 1):
            if pno >= len(data["pages"]):
                break
            print(f"-------- PDF PAGE {pno} --------")
            print(data["pages"][pno])
    return 0


if __name__ == "__main__":
    sys.exit(main())
