-- ===========================================================================
-- 001_baseline.sql - the original Economist Hub schema.
--
-- This migration documents (and, on a database that was never initialised
-- with db/schema.sql, creates) the tables the hub shipped with:
--
--   schema_meta      - schema bookkeeping
--   macro_series     - FRED observations, keyed by (series, date, vintage)
--   series_meta      - FRED series metadata (title, units, frequency...)
--   calendar_events  - merged Forex Factory / Investing.com releases
--   market_quotes    - fast market proxies
--   sync_runs        - sync bookkeeping
--   webhook_log      - outbound alert history
--
-- Every statement is idempotent, so the migration is a no-op on a database
-- that already runs db/schema.sql.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS macro_series (
    series_id    TEXT NOT NULL,
    obs_date     TEXT NOT NULL,
    value        REAL,
    vintage_date TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'fred',
    PRIMARY KEY (series_id, obs_date, vintage_date)
);

CREATE INDEX IF NOT EXISTS idx_macro_series_lookup
    ON macro_series (series_id, obs_date DESC, vintage_date DESC);

CREATE INDEX IF NOT EXISTS idx_macro_series_vintage
    ON macro_series (series_id, vintage_date);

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
