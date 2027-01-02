"""Idempotent SQL migration runner.

The hub ships two kinds of schema definition:

``db/schema.sql``
    The full schema a *fresh* database is created with.

``db/migrations/*.sql``
    The incremental changes applied to an *existing* database.

:func:`apply_migrations` walks ``db/migrations/`` in filename order and applies
every file that has not run yet.  A migration is considered applied when the
key ``migration:<name>`` exists in ``schema_meta``, so running the runner
twice is a no-op.

Usage::

    from db.database import Database
    from db.migrations import apply_migrations

    db = Database("data/economist_hub.db")
    db.init_schema()
    applied = apply_migrations(db)
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)

#: Directory holding the ``*.sql`` migration files.
MIGRATIONS_DIR = Path(__file__).with_name("migrations")

#: Prefix of the ``schema_meta`` key that records an applied migration.
MIGRATION_KEY_PREFIX = "migration:"


def migration_files(directory: Path | None = None) -> list[Path]:
    """Every migration file, ordered by file name."""
    folder = Path(directory or MIGRATIONS_DIR)
    if not folder.is_dir():
        return []
    return sorted((path for path in folder.glob("*.sql") if path.is_file()), key=lambda p: p.name)


def applied_migrations(db: Any) -> set[str]:
    """Names of the migrations already recorded in ``schema_meta``."""
    try:
        rows = db.conn.execute(
            "SELECT key FROM schema_meta WHERE key LIKE ?", (f"{MIGRATION_KEY_PREFIX}%",)
        ).fetchall()
    except sqlite3.Error:
        return set()
    return {
        str(row["key"])[len(MIGRATION_KEY_PREFIX):]
        for row in rows
    }


def apply_migrations(db: Any, directory: Path | None = None) -> list[str]:
    """Apply every pending migration and return the names that were applied.

    The runner is idempotent: a migration whose ``migration:<name>`` key is
    already present in ``schema_meta`` is skipped, so the second call returns
    an empty list.  A migration that fails to apply is logged and stops the
    run - the migrations that already succeeded stay applied.
    """
    applied: list[str] = []
    try:
        db.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT)"
        )
        db.conn.commit()
    except sqlite3.Error as exc:  # pragma: no cover - defensive only
        LOGGER.error("Could not prepare schema_meta: %s", exc)
        return applied

    done = applied_migrations(db)

    for path in migration_files(directory):
        name = path.stem
        key = f"{MIGRATION_KEY_PREFIX}{name}"
        if name in done:
            continue
        try:
            sql = path.read_text(encoding="utf-8")
        except OSError as exc:
            LOGGER.error("Could not read migration %s: %s", path.name, exc)
            break
        try:
            db.conn.executescript(sql)
        except sqlite3.Error as exc:
            LOGGER.error("Migration %s failed: %s", path.name, exc)
            break
        try:
            db.conn.execute(
                "INSERT INTO schema_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, path.name),
            )
            db.conn.commit()
        except sqlite3.Error as exc:  # pragma: no cover - defensive only
            LOGGER.error("Could not record migration %s: %s", path.name, exc)
            break
        LOGGER.info("Applied migration %s", path.name)
        applied.append(name)

    return applied
