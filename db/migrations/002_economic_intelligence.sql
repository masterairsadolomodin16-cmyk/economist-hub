-- ===========================================================================
-- 002_economic_intelligence.sql - economic assessments, regime history,
-- system events and indicator metadata.
--
-- These tables back the Phase-2 intelligence layer:
--
--   economic_assessments - one row per generated assessment (health score,
--                           band, condition, direction, cycle, recession risk,
--                           USD bias, confidence and the raw payload)
--   regime_history       - the USD regime scorecard of every run
--   system_events        - one row per connector outcome
--   indicator_meta       - tier / category / polarity / source of a series
--
-- Every statement is idempotent.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS economic_assessments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_at   TEXT NOT NULL UNIQUE,
    health_score   REAL,
    health_band    TEXT,
    condition      TEXT,
    direction      TEXT,
    cycle          TEXT,
    recession_risk TEXT,
    usd_bias       TEXT,
    confidence     REAL,
    payload        TEXT
);

CREATE INDEX IF NOT EXISTS idx_economic_assessments_generated
    ON economic_assessments (generated_at DESC);

CREATE TABLE IF NOT EXISTS regime_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at  TEXT NOT NULL,
    regime_score REAL,
    regime_label TEXT,
    composite    REAL,
    confidence   REAL,
    coverage     REAL,
    payload      TEXT
);

CREATE INDEX IF NOT EXISTS idx_regime_history_recorded
    ON regime_history (recorded_at DESC);

CREATE TABLE IF NOT EXISTS system_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    component   TEXT NOT NULL,
    operation   TEXT NOT NULL,
    status      TEXT NOT NULL,
    message     TEXT,
    duration_ms REAL,
    retry_count INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_system_events_component
    ON system_events (component, created_at DESC);

CREATE TABLE IF NOT EXISTS indicator_meta (
    series_id   TEXT PRIMARY KEY,
    tier        TEXT,
    category    TEXT,
    polarity    TEXT,
    source_url  TEXT,
    verified_at TEXT,
    note        TEXT
);

CREATE INDEX IF NOT EXISTS idx_indicator_meta_category
    ON indicator_meta (category);

-- Duplicate-alert prevention: the delivery history is indexed by event_id so
-- the pipeline can check whether a release was already alerted on.
CREATE INDEX IF NOT EXISTS idx_webhook_log_event
    ON webhook_log (event_id);
