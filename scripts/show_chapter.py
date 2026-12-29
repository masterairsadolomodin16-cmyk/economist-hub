"""Look up a chapter and print its sections (build-time helper).

Usage:
    python scripts/show_chapter.py mcconnell 29
    python scripts/show_chapter.py acemoglu 3.1
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / "reference" / "index"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    stem, wanted = sys.argv[1], sys.argv[2]
    for f in sorted(INDEX_DIR.glob("*.json")):
        if stem not in f.stem:
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        print(f"{data['id']} | {data['title']}")
        for part in data["parts"]:
            for chapter in part["chapters"]:
                if str(chapter["number"]) != wanted:
                    continue
                print(
                    f"\nCh {chapter['number']}: {chapter['title']} "
                    f"(printed p.{chapter['printed_page']}, PDF {chapter['pdf_page']})"
                )
                for section in chapter["sections"]:
                    label = section["label"] or "-"
                    print(
                        f"   {label:>6}  {section['title']} "
                        f"(p.{section['printed_page']}, PDF {section['pdf_page']})"
                    )
                for feature in chapter.get("features", []):
                    print(
                        f"   {feature['kind']:<13} {feature['title']} "
                        f"(p.{feature['printed_page']}, PDF {feature['pdf_page']})"
                    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
