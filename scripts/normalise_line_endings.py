"""Normalise the line endings of files to CRLF, matching the repository.

The working tree is CRLF (``core.autocrlf=true``).  Files written by tools that
emit LF would otherwise show up as modified without a real diff.

Usage:
    python scripts/normalise_line_endings.py <path> [<path> ...]
"""

from __future__ import annotations

import sys
from pathlib import Path


def normalise(path: Path) -> bool:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    text = data.decode("utf-8")
    normalised = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    if normalised.encode("utf-8") == data:
        return False
    path.write_bytes(normalised.encode("utf-8"))
    return True


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: normalise_line_endings.py <path> [<path> ...]")
        return 2
    for raw in sys.argv[1:]:
        path = Path(raw)
        if not path.exists():
            print(f"missing: {path}")
            continue
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file() and child.suffix in {
                    ".py",
                    ".md",
                    ".json",
                    ".txt",
                    ".toml",
                    ".cfg",
                    ".cmd",
                    ".css",
                    ".js",
                    ".html",
                }:
                    if normalise(child):
                        print(f"normalised {child}")
            continue
        if normalise(path):
            print(f"normalised {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
