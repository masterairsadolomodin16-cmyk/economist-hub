"""One-off probe: page counts, front matter and TOC pages for the reference textbooks.

Run:
    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts/probe_textbooks.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT / "reference" / "textbooks"
OUT = ROOT / "data" / "textbook_probe.json"

HEADING = re.compile(
    r"^\s*(?:chapter\s+\d+|part\s+[ivx]+|appendix\s+[a-z]|\d{1,2}(?:\.\d{1,2})?)\s+.{3,90}$",
    re.IGNORECASE,
)


def probe(path: Path) -> dict:
    reader = PdfReader(str(path))
    pages = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except Exception as exc:  # pragma: no cover - defensive
            text = f"<<extract error: {exc}>>"
        pages.append(text)
    return {"path": path.name, "page_count": len(pages), "pages": pages}


def main() -> int:
    out = {}
    for book in sorted(BOOKS_DIR.glob("*.pdf")):
        info = probe(book)
        out[info["path"]] = {
            "page_count": info["page_count"],
            "front_matter": info["pages"][:12],
            "headings": [
                {"page": n, "lines": [ln for ln in txt.splitlines() if HEADING.match(ln.strip())]}
                for n, txt in enumerate(info["pages"])
            ],
        }
        print(f"{info['path']}: {info['page_count']} pages")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
