"""Tests for the migration runner and the new persistence methods."""

from __future__ import annotations

import pytest

from db.database import Database
from db.migrations import applied_migrations, apply_migrations


# ---------------------------------------------------------------------------
# Migration runner
# ---------------------------------------------------------------------------
def test_migration_files_are_ordered():
    from db.migrations import migration_files

    names = [path.name for path in migration_files()]
    assert names == sorted(names)
    assert "001_baseline.sql" in names
    assert "002_economic_intelligence.sql" in names


def test_apply_migrations_creates_the_new_tables(tmp_path):
    """A database that was never migrated reaches the current schema.

    ``init_schema`` applies the migrations as well, so the runner is called
    on a raw database here - the case it exists for.
    """
    raw = Database(tmp_path / "raw.db")
    applied = apply_migrations(raw)

    assert "001_baseline" in applied
    assert "002_economic_intelligence" in applied

    tables = {
        row["name"]
        for row in raw.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {
        "economic_assessments",
        "regime_history",
        "system_events",
        "indicator_meta",
    } <= tables
    raw.close()


def test_init_schema_brings_an_existing_database_up_to_date(tmp_path):
    """The schema a process opens is the schema the code expects.

    ``init_schema`` runs the migrations as well as the schema file, so a
    database that was created by an older version of the hub reaches the
    current shape without anyone having to remember to migrate it.
    """
    legacy = Database(tmp_path / "legacy.db")
    legacy.conn.execute(
        "CREATE TABLE macro_series ("
        "series_id TEXT NOT NULL, obs_date TEXT NOT NULL, value REAL, "
        "vintage_date TEXT NOT NULL, fetched_at TEXT NOT NULL, "
        "source TEXT NOT NULL DEFAULT 'fred', "
        "PRIMARY KEY (series_id, obs_date, vintage_date))"
    )
    legacy.conn.commit()

    legacy.init_schema()

    columns = {
        row["name"] for row in legacy.conn.execute("PRAGMA table_info(macro_series)")
    }
    assert "revision_seq" in columns
    assert "004_macro_revision_seq" in applied_migrations(legacy)
    legacy.close()


def test_apply_migrations_is_idempotent(tmp_path):
    raw = Database(tmp_path / "idempotent.db")
    first = apply_migrations(raw)
    assert first, "the first run applies the pending migrations"

    second = apply_migrations(raw)
    assert second == [], "a second run must not apply anything"

    third = apply_migrations(raw)
    assert third == []
    raw.close()


def test_migrations_are_recorded_in_schema_meta(db: Database):
    apply_migrations(db)

    recorded = applied_migrations(db)
    assert "001_baseline" in recorded
    assert "002_economic_intelligence" in recorded

    row = db.conn.execute(
        "SELECT value FROM schema_meta WHERE key = ?", ("migration:001_baseline",)
    ).fetchone()
    assert row is not None


def test_migrations_apply_to_a_fresh_database(tmp_path):
    fresh = Database(tmp_path / "fresh.db")
    fresh.init_schema()

    recorded = applied_migrations(fresh)
    assert "001_baseline" in recorded
    assert "004_macro_revision_seq" in recorded

    # Nothing is left to apply.
    assert apply_migrations(fresh) == []
    fresh.close()


def test_webhook_log_stores_the_event_id(db: Database):
    db.log_webhook(
        event_id="evt-42",
        event_name="Core CPI m/m",
        channel="generic",
        payload="{}",
        status="sent",
        http_code=200,
    )
    row = db.conn.execute(
        "SELECT event_id FROM webhook_log WHERE id = 1"
    ).fetchone()
    assert row["event_id"] == "evt-42"


# ---------------------------------------------------------------------------
# Duplicate alert prevention
# ---------------------------------------------------------------------------
def test_has_webhook_for_detects_a_successful_delivery(db: Database):
    assert db.has_webhook_for("evt-1") is False

    db.log_webhook(
        event_id="evt-1",
        event_name="Core CPI m/m",
        channel="generic",
        payload="{}",
        status="sent",
        http_code=200,
    )
    assert db.has_webhook_for("evt-1") is True


def test_has_webhook_for_ignores_failed_deliveries(db: Database):
    db.log_webhook(
        event_id="evt-2",
        event_name="Core CPI m/m",
        channel="generic",
        payload="{}",
        status="failed",
        http_code=500,
        error="boom",
    )
    assert db.has_webhook_for("evt-2") is False


def test_has_webhook_for_ignores_unknown_and_empty_ids(db: Database):
    assert db.has_webhook_for("never-seen") is False
    assert db.has_webhook_for("") is False
    assert db.has_webhook_for(None) is False


# ---------------------------------------------------------------------------
# Assessment / regime / system event persistence
# ---------------------------------------------------------------------------
def test_economic_assessment_round_trip(db: Database):
    assessment = {
        "generated_at": "2026-12-28T10:00:00Z",
        "health_score": 72.5,
        "health_band": "expansion",
        "condition": "resilient",
        "direction": "improving",
        "cycle": "late_cycle",
        "recession_risk": "low",
        "usd_bias": "hawkish",
        "confidence": 0.81,
        "payload": {"pillars": {"growth": 70}},
    }
    db.upsert_economic_assessment(assessment)

    latest = db.latest_economic_assessment()
    assert latest is not None
    assert latest["health_score"] == pytest.approx(72.5)
    assert latest["health_band"] == "expansion"
    assert latest["usd_bias"] == "hawkish"
    assert "pillars" in latest["payload"]

    history = db.economic_assessment_history()
    assert len(history) == 1
    assert history[0]["generated_at"] == "2026-12-28T10:00:00Z"


def test_economic_assessment_is_replaced_not_duplicated(db: Database):
    base = {
        "generated_at": "2026-12-28T10:00:00Z",
        "health_score": 50.0,
        "health_band": "neutral",
    }
    db.upsert_economic_assessment(base)
    db.upsert_economic_assessment({**base, "health_score": 61.0})

    history = db.economic_assessment_history()
    assert len(history) == 1
    assert history[0]["health_score"] == pytest.approx(61.0)


def test_regime_round_trip(db: Database):
    db.record_regime(
        {
            "recorded_at": "2026-12-28T10:00:00Z",
            "regime_score": 63.0,
            "regime_label": "Hawkish",
            "composite": 63.0,
            "confidence": 0.72,
            "coverage": 0.91,
            "payload": {"drivers": ["CPI"]},
        }
    )

    history = db.regime_history()
    assert len(history) == 1
    assert history[0]["regime_label"] == "Hawkish"
    assert history[0]["coverage"] == pytest.approx(0.91)
    assert "drivers" in history[0]["payload"]


def test_system_events_round_trip(db: Database):
    db.log_system_event(
        "fred",
        "sync_macro",
        "ok",
        message="pulled 43/43 series",
        duration_ms=1234.5,
        retry_count=2,
    )
    events = db.system_events()
    assert len(events) == 1
    assert events[0]["component"] == "fred"
    assert events[0]["operation"] == "sync_macro"
    assert events[0]["status"] == "ok"
    assert events[0]["duration_ms"] == pytest.approx(1234.5)
    assert events[0]["retry_count"] == 2


def test_indicator_meta_round_trip(db: Database):
    db.upsert_indicator_meta(
        "CPILFESL",
        "official",
        "inflation",
        "higher_hawkish",
        source_url="https://fred.stlouisfed.org/series/CPILFESL",
        note="core CPI",
    )
    rows = db.indicator_meta("CPILFESL")
    assert len(rows) == 1
    assert rows[0]["tier"] == "official"
    assert rows[0]["category"] == "inflation"
    assert rows[0]["polarity"] == "higher_hawkish"
    assert rows[0]["verified_at"]

    db.upsert_indicator_meta("CPILFESL", "revised", "inflation", "higher_hawkish")
    rows = db.indicator_meta()
    assert len(rows) == 1
    assert rows[0]["tier"] == "revised"


# ---------------------------------------------------------------------------
# Defensive behaviour before the migrations ran
# ---------------------------------------------------------------------------
def test_new_methods_never_raise_on_a_missing_table(tmp_path):
    plain = Database(tmp_path / "plain.db")
    try:
        assert plain.latest_economic_assessment() is None
        assert plain.economic_assessment_history() == []
        assert plain.regime_history() == []
        assert plain.system_events() == []
        assert plain.indicator_meta() == []
        assert plain.has_webhook_for("evt-1") is False
        assert plain.upsert_economic_assessment({"generated_at": "2026-12-28T10:00:00Z"}) == 0
        assert plain.record_regime({"recorded_at": "2026-12-28T10:00:00Z"}) == 0
        assert plain.log_system_event("fred", "sync_macro", "ok") == 0
        plain.upsert_indicator_meta("X", "official", "growth", "neutral")
    finally:
        plain.close()
