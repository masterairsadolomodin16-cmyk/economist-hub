"""Print the parsed reference index (build-time helper)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_DIR = ROOT / "reference" / "index"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    stem = sys.argv[1] if len(sys.argv) > 1 else ""
    for f in sorted(INDEX_DIR.glob("*.json")):
        if stem and stem not in f.stem:
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        print("#" * 90)
        print(f"{data['id']} | {data['title']} | offset {data['printed_to_pdf_offset']:+d}")
        for part in data["parts"]:
            print(f"\nPART {part['number']}: {part['title']} (p.{part['printed_page']})")
            for chapter in part["chapters"]:
                print(
                    f"  Ch {chapter['number']}: {chapter['title']} "
                    f"(p.{chapter['printed_page']}/pdf {chapter['pdf_page']}) "
                    f"[{len(chapter['sections'])} sections, {len(chapter['features'])} features]"
                )
        if data.get("appendices"):
            print("\nAPPENDICES:")
            for app in data["appendices"]:
                print(f"  {app['label']}: {app['title']} (p.{app['printed_page']})")
        if data.get("backmatter"):
            print("\nBACKMATTER:")
            for item in data["backmatter"]:
                print(f"  {item['label']}: {item['title']} (p.{item['printed_page']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
