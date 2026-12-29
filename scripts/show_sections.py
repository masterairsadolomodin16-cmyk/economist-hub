"""List the section titles of selected chapters (build-time helper)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / "reference" / "index"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    stem = sys.argv[1]
    wanted = {int(part) for part in sys.argv[2].split(",")}
    for path in sorted(INDEX_DIR.glob("*.json")):
        if stem not in path.stem:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for part in data["parts"]:
            for chapter in part["chapters"]:
                if chapter["number"] not in wanted:
                    continue
                print(
                    f"-- ch {chapter['number']} {chapter['title']} "
                    f"(p{chapter['printed_page']})"
                )
                for section in chapter["sections"]:
                    print(f"     {section['title']} | p{section['printed_page']}")
                for feature in chapter.get("features", []):
                    print(f"     [{feature['kind']}] {feature['title']} | p{feature['printed_page']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
