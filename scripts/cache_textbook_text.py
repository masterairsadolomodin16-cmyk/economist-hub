"""Cache the full page text of the reference textbooks for fast offline search.

Build-time helper. Output lands in ``data/cache/`` which is git-ignored, so the
repository never carries the extracted text of copyrighted material - only the
distilled framework catalogue in ``reference/frameworks/``.

Run:
    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts/cache_textbook_text.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
BOOKS_DIR = ROOT / "reference" / "textbooks"
CACHE_DIR = ROOT / "data" / "cache" / "textbook_text"

NOISE = re.compile(r"fontTools is required to fully parse")


def slugify(name: str) -> str:
    stem = Path(name).stem
    stem = re.sub(r"\(.*?\)", "", stem).strip()
    return re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for book in sorted(BOOKS_DIR.glob("*.pdf")):
        out = CACHE_DIR / f"{slugify(book.name)}.json"
        if out.exists():
            print(f"cached already: {out.name}")
            continue
        reader = PdfReader(str(book))
        pages = []
        for page in reader.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception as exc:  # pragma: no cover - defensive
                pages.append(f"<<extract error: {exc}>>")
        payload = {"source": book.name, "page_count": len(pages), "pages": pages}
        out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        print(f"wrote {out.name} ({len(pages)} pages)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
