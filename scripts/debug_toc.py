"""Debug the table-of-contents assembly (build-time helper)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pypdf import PdfReader  # noqa: E402

from build_reference_index import (  # noqa: E402
    BOOKS,
    _assemble_acemoglu,
    _assemble_mcconnell,
    _read_lines,
)

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    stem = sys.argv[1] if len(sys.argv) > 1 else ""
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    for spec in BOOKS:
        if stem and stem not in spec.book_id:
            continue
        reader = PdfReader(str(ROOT / spec.pdf_file))
        lines = _read_lines(reader, spec)
        print(f"== {spec.book_id}: {len(lines)} lines")
        entries = (
            _assemble_mcconnell(lines) if spec.style == "mcconnell" else _assemble_acemoglu(lines)
        )
        for entry in entries[:limit]:
            subs = entry.subheading_items()
            print(
                f"   p.{entry.page_number!s:>5} | {entry.text[:74]}"
                + (f"  [{len(subs)} subs]" if subs else "")
                + (f"  <{len(entry.features)} feat>" if entry.features else "")
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
