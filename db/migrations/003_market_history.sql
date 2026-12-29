-- ===========================================================================
-- 003_market_history.sql - the daily history of the market proxies.
--
-- The market_quotes table holds the *latest* quote of each proxy, which is
-- what the terminal reads for a live reading.  It cannot answer "what did the
-- dollar do in 2019" or "how far is gold from its 2022 high", because the
-- earlier quote is overwritten by the next sync.
--
-- This table keeps the daily close of each proxy, so the annual and
-- transmission analysis can measure what the dollar and gold actually did.
--
--   symbol     - the provider's ticker (DX-Y.NYB, GC=F)
--   proxy_for  - the hub's name for it (DXY, XAUUSD)
--   obs_date   - the trading day, as an ISO date
--   value      - the close
--   source     - which provider it came from
--
-- Every statement is idempotent.
-- ===========================================================================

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
