-- 004_macro_revision_seq.sql
--
-- A same-day revision - FRED republishes an observation on the day it first
-- published it - used to collide with the vintage key of the original print
-- and overwrite it.  The vintage key now carries a sequence number, so the
-- original print and the revision of the same day are two rows and both
-- survive: the revision trail is a trail, not a rewrite.
--
-- The table is rebuilt rather than altered because SQLite cannot add a
-- column to a primary key.  The copy runs first, so a failure mid-migration
-- leaves the data in ``macro_series_with_seq`` rather than nowhere.

CREATE TABLE IF NOT EXISTS macro_series_with_seq (
    series_id    TEXT NOT NULL,
    obs_date     TEXT NOT NULL,
    value        REAL,
    vintage_date TEXT NOT NULL,
    fetched_at   TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'fred',
    revision_seq INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (series_id, obs_date, vintage_date, revision_seq)
);

INSERT OR IGNORE INTO macro_series_with_seq
    (series_id, obs_date, value, vintage_date, fetched_at, source)
SELECT series_id, obs_date, value, vintage_date, fetched_at, source
FROM macro_series;

DROP TABLE IF EXISTS macro_series;
ALTER TABLE macro_series_with_seq RENAME TO macro_series;

CREATE INDEX IF NOT EXISTS idx_macro_series_lookup
    ON macro_series (series_id, obs_date DESC, vintage_date DESC, revision_seq DESC);

CREATE INDEX IF NOT EXISTS idx_macro_series_vintage
    ON macro_series (series_id, vintage_date);
