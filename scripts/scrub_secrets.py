"""Redact secret values from a directory tree.

The FRED key that was originally shipped in ``.env.example`` was exposed in
source control and has to be treated as compromised.  This utility replaces any
secret VALUE found in ``.env`` with a placeholder inside the target tree, so
backups, archives and exports never carry a live credential.

Usage::

    python scripts/scrub_secrets.py --target backups/Economist_Hub_BACKUP_2026-12-28_1124
    python scripts/scrub_secrets.py --target . --env .env --dry-run
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: Environment variables whose values are treated as secrets.
SECRET_KEYS = {
    "FRED_API_KEY",
    "APIFY_TOKEN",
    "WEBHOOK_URL",
    "TELEGRAM_CHAT_ID",
    "PUSHOVER_TOKEN",
    "PUSHOVER_USER",
    "INVESTING_API_URL",
    "INVESTING_APIFY_ACTOR",
}

PLACEHOLDER = "REDACTED_BY_SCRUB_SECRETS"
TEXT_SUFFIXES = {".md", ".txt", ".example", ".env", ".json", ".yml", ".yaml", ".cfg", ".ini", ".sql"}


def load_secrets(env_path: Path) -> dict[str, str]:
    """Read the secret values from an env file."""
    secrets: dict[str, str] = {}
    if not env_path.exists():
        return secrets
    for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if key in SECRET_KEYS and value and "YOUR_" not in value and "REDACTED" not in value:
            secrets[key] = value
    return secrets


def scrub(target: Path, secrets: dict[str, str], dry_run: bool = False) -> list[str]:
    """Replace every secret value inside ``target`` with a placeholder."""
    changed: list[str] = []
    if not secrets:
        return changed
    for path in sorted(target.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in {".env", ".env.example"}:
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        updated = content
        for value in secrets.values():
            if value and value in updated:
                updated = updated.replace(value, PLACEHOLDER)
        if updated != content:
            changed.append(str(path.relative_to(target)))
            if not dry_run:
                path.write_text(updated, encoding="utf-8")
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description="Redact secret values from a tree.")
    parser.add_argument("--target", default=".", help="Directory to scrub.")
    parser.add_argument("--env", default=".env", help="Env file holding the live secrets.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    target = (ROOT / args.target).resolve() if not Path(args.target).is_absolute() else Path(args.target)
    secrets = load_secrets(ROOT / args.env if not Path(args.env).is_absolute() else Path(args.env))
    if not secrets:
        print("no secret values found - nothing to scrub")
        return 0

    changed = scrub(target, secrets, dry_run=args.dry_run)
    print(f"secrets tracked: {', '.join(sorted(secrets))}")
    print(f"files {'would be ' if args.dry_run else ''}scrubbed: {len(changed)}")
    for name in changed:
        print(f"  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
