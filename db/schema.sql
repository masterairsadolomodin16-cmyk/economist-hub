-- ===========================================================================
-- Economist Hub - SQLite schema
-- Two core tables (macro_series, calendar_events) plus operational support
-- tables for series metadata, market proxies, sync bookkeeping and webhook
-- delivery history.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- ---------------------------------------------------------------------------
-- Official macro series (FRED). One row per (series, observation, vintage).
-- Keeping the vintage in the primary key is what makes revision tracking
-- possible: a revised print is stored as a new vintage rather than an
-- overwrite of history.  ``revision_seq`` numbers the prints that share one
-- vintage - FRED can republish an observation on the day it first published
-- it, and that revision must not overwrite the original print.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS macro_series (
    series_id    TEXT NOT NULL,
    obs_date     TEXT NOT NULL,
    value        REAL,
    vintage_date TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'fred',
    revision_seq INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (series_id, obs_date, vintage_date, revision_seq)
);

-- The lookup index is created without the revision sequence so that this
-- file applies cleanly to a database that predates it; the migration that
-- adds the sequence rebuilds the index with it.
CREATE INDEX IF NOT EXISTS idx_macro_series_lookup
    ON macro_series (series_id, obs_date DESC, vintage_date DESC);

CREATE INDEX IF NOT EXISTS idx_macro_series_vintage
    ON macro_series (series_id, vintage_date);

-- Metadata returned by the FRED series endpoint (title, units, frequency...).
CREATE TABLE IF NOT EXISTS series_meta (
    series_id          TEXT PRIMARY KEY,
    title              TEXT,
    units              TEXT,
    units_short        TEXT,
    frequency          TEXT,
    frequency_short    TEXT,
    seasonal_adjustment TEXT,
    observation_start  TEXT,
    observation_end    TEXT,
    last_updated       TEXT,
    updated_at         TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- Economic calendar events (Forex Factory + Investing.com merged).
-- event_id is the stable dedupe key derived from
-- (normalised event name, currency, release time bucket).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS calendar_events (
    event_id        TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    event_name      TEXT NOT NULL,
    currency        TEXT NOT NULL,
    impact          TEXT,
    impact_rank     INTEGER,
    release_time_utc TEXT NOT NULL,
    actual          REAL,
    forecast        REAL,
    previous        REAL,
    surprise        REAL,
    surprise_pct    REAL,
    polarity_signal TEXT,
    status          TEXT NOT NULL DEFAULT 'upcoming',
    updated_at      TEXT NOT NULL,
    -- provenance / extras ------------------------------------------------
    source_event_id TEXT,
    event_key       TEXT,
    unit            TEXT,
    merged_sources  TEXT,
    raw_actual      TEXT,
    raw_forecast    TEXT,
    raw_previous    TEXT
);

CREATE INDEX IF NOT EXISTS idx_calendar_events_time
    ON calendar_events (release_time_utc);

CREATE INDEX IF NOT EXISTS idx_calendar_events_currency
    ON calendar_events (currency, status);

CREATE INDEX IF NOT EXISTS idx_calendar_events_key
    ON calendar_events (event_key);

-- ---------------------------------------------------------------------------
-- Market proxy layer (DXY / UUP / EURUSD / 2Y / 10Y) - fast cadence quotes.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS market_quotes (
    symbol     TEXT PRIMARY KEY,
    name       TEXT,
    proxy_for  TEXT,
    value      REAL,
    prev_close REAL,
    change     REAL,
    change_pct REAL,
    as_of      TEXT,
    source     TEXT,
    updated_at TEXT NOT NULL
);

-- ---------------------------------------------------------------------------
-- The daily history of the market proxies.  market_quotes keeps the *latest*
-- quote only, so it cannot answer "what did the dollar do in 2019"; this table
-- keeps every daily close, which is what the annual and transmission analysis
-- reads.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS market_history (
    symbol    TEXT NOT NULL,
    proxy_for TEXT NOT NULL,
    obs_date  TEXT NOT NULL,
    value     REAL,
    source    TEXT,
    PRIMARY KEY (symbol, obs_date)
);

CREATE INDEX IF NOT EXISTS idx_market_history_proxy
    ON market_history (proxy_for, obs_date DESC);

-- ---------------------------------------------------------------------------
-- Operational bookkeeping
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sync_runs (
    run_id             INTEGER PRIMARY KEY AUTOINCREMENT,
    mode               TEXT NOT NULL,
    started_at         TEXT NOT NULL,
    finished_at        TEXT,
    status             TEXT NOT NULL DEFAULT 'running',
    new_observations   INTEGER DEFAULT 0,
    revised_observations INTEGER DEFAULT 0,
    inserted_events    INTEGER DEFAULT 0,
    updated_events     INTEGER DEFAULT 0,
    newly_released     INTEGER DEFAULT 0,
    alerts_sent        INTEGER DEFAULT 0,
    details            TEXT
);

CREATE TABLE IF NOT EXISTS webhook_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id   TEXT,
    event_name TEXT,
    channel    TEXT,
    payload    TEXT,
    status     TEXT,
    http_code  INTEGER,
    error      TEXT,
    created_at TEXT NOT NULL
);

-- Duplicate-alert prevention: the calendar merge can produce more than one
-- event_id for the same release, so the delivery history is indexed by
-- event_id and checked before a webhook is fired.
CREATE INDEX IF NOT EXISTS idx_webhook_log_event
    ON webhook_log (event_id);

-- ---------------------------------------------------------------------------
-- Economic assessments (analytics/economic_condition.py writes them).
-- One row per generated assessment, keyed by its generation timestamp so a
-- re-run replaces the same assessment instead of duplicating it.
-- ---------------------------------------------------------------------------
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

-- ---------------------------------------------------------------------------
-- Regime history - the scorecard of every run, so the USD regime can be
-- charted over time instead of only showing the latest snapshot.
-- ---------------------------------------------------------------------------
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

-- ---------------------------------------------------------------------------
-- System events - one row per connector outcome (component / operation /
-- status / duration / retry count) so a failing feed is visible without
-- reading the logs.
-- ---------------------------------------------------------------------------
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

-- ---------------------------------------------------------------------------
-- Indicator metadata - what a series *is*: its tier (official / preliminary /
-- revised / market / forecast / calculated / simulated), its category, its
-- polarity and where it was verified.
-- ---------------------------------------------------------------------------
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
