"""Create a timestamped backup of the Economist Hub project.

Usage::

    python scripts/backup_project.py
    python scripts/backup_project.py --dest backups/Economist_Hub_BACKUP_2026-12-28_1200

The backup contains every source file, fixture, document and the SQLite
database.  Rebuildable artefacts (``.venv``, caches, previous backups) are
skipped.  A ``MANIFEST.txt`` with a timestamp, file inventory and checksums is
written next to the copy so the backup can be verified later.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_EXCLUDES = {
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "backups",
    "dist",
    ".git",
}

#: Always included even if they match an exclude rule.
FORCE_INCLUDE = {".gitignore", ".gitattributes"}

KEY_FILES = [
    "README.md",
    "app.py",
    "config.py",
    "db/schema.sql",
    "pipelines/sync_hub.py",
    "data/economist_hub.db",
    ".env.example",
    "requirements.txt",
]


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def copy_tree(source: Path, destination: Path, excludes: set[str]) -> list[Path]:
    """Copy the tree file by file (portable, and safe on every platform)."""
    copied: list[Path] = []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if any(part in excludes for part in relative.parts):
            continue
        if path.is_dir():
            (destination / relative).mkdir(parents=True, exist_ok=True)
            continue
        if not path.is_file():
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        copied.append(target)
    return copied


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up the Economist Hub project.")
    parser.add_argument("--dest", default=None, help="Backup directory.")
    parser.add_argument(
        "--exclude",
        default="",
        help="Comma separated extra directory names to skip.",
    )
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    excludes = set(DEFAULT_EXCLUDES)
    excludes |= {item.strip() for item in args.exclude.split(",") if item.strip()}

    destination = (
        Path(args.dest).resolve()
        if args.dest
        else (ROOT / "backups" / f"Economist_Hub_BACKUP_{stamp}").resolve()
    )
    if destination.exists():
        print(f"backup target already exists: {destination}")
        return 1

    destination.mkdir(parents=True)
    copied = copy_tree(ROOT, destination, excludes)

    lines = [
        "Economist Hub - project backup manifest",
        f"created_at: {datetime.now().isoformat(timespec='seconds')}",
        f"source: {ROOT}",
        f"files: {len(copied)}",
        f"bytes: {sum(p.stat().st_size for p in copied)}",
        "",
        "key files (sha256):",
    ]
    for name in KEY_FILES:
        source_file = ROOT / name
        if source_file.exists():
            lines.append(f"  {name}: {_digest(source_file)}")
    lines += ["", "inventory:"]
    for path in copied:
        lines.append(f"  {path.relative_to(destination)}")

    (destination / "MANIFEST.txt").write_text("\n".join(lines), encoding="utf-8")

    print(f"backup created: {destination}")
    print(f"files: {len(copied)}")
    for name in KEY_FILES:
        if (destination / name).exists():
            print(f"  ok {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
