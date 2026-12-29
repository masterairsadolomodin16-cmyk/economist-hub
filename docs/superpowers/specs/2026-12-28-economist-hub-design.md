# Economist Hub — Design

**Date:** 2026-12-28
**Status:** Implemented

## 1. Objective

A production-ready hub that keeps an accurate historical record of USD macro fundamentals
*and* reacts to every economic announcement within minutes, with a dashboard that turns the data
into an actionable read on the dollar.

Three requirements drove the design:

1. **Historical accuracy** — official data, with revisions visible rather than silently overwritten.
2. **Automatic freshness** — new releases and revised prints must be detected without a human.
3. **Resilience** — no upstream (rate limit, captcha, markup change, outage) may break the hub.

## 2. Architecture

Three data layers feed one SQLite store; one analytics module reads that store; two consumers
(the sync pipeline and the dashboard) sit on top.

```
FRED ─────────────┐
Forex Factory ────┼─→ connectors/ ─→ merge + surprise ─┐
Investing.com ───┘                                      │
                                                         ├─→ SQLite ─→ analytics/usd_regime ─→ app.py
Market proxies ────→ connectors/market_client ─────────┘         │
                                                                   └─→ pipelines/sync_hub ─→ webhook
```

### Decisions and rationale

| Decision | Rationale |
|---|---|
| SQLite as the primary store | Zero-ops, transactional, one file to back up or commit. Parquet is an *export* for analytics, not the system of record. |
| `macro_series` keyed by `(series_id, obs_date, vintage_date)` | Revisions become new rows instead of overwrites; the original vintage stays auditable. Unchanged values are not rewritten, so a daily job does not duplicate history. |
| Full history pull on every macro sync | Revisions frequently hit *old* observations (e.g. a GDP annual update). A windowed pull would miss them. |
| Canonical-name clustering for de-duplication | Forex Factory publishes ET, other feeds publish UTC — exact timestamp matching fails. Names are canonicalised (synonyms + `m/m`→`mom` normalisation), then clustered within a tolerance window. |
| Indicator polarity registry | The same surprise means opposite things for different indicators: higher CPI is hawkish, higher unemployment is dovish. A registry keeps this declarative and auditable. |
| Percent values kept in percentage points | `0.4` means 0.4 %, so a surprise is expressed in the indicator's natural unit (`actual - forecast` stays meaningful). |
| Every provider returns `[]` instead of raising | One broken upstream must never abort a sync. Failures are logged and the connector falls back to its fixture. |
| Webhook payload is plain JSON | Drops straight into n8n; Telegram and Pushover are detected from the URL and adapted. |

## 3. Module map

| Module | Responsibility |
|---|---|
| `config.py` | Single source of truth for settings, loaded from `.env`. |
| `connectors/base.py` | Retrying HTTP client; every method returns `None` instead of raising. |
| `connectors/fred_client.py` | Series metadata + observations for a given real-time vintage. |
| `connectors/market_client.py` | DXY / UUP / EURUSD / 2Y / 10Y, Yahoo → Stooq → fixture. |
| `connectors/calendar/models.py` | `CalendarEvent`, value parsing, UTC normalisation. |
| `connectors/calendar/surprise.py` | Polarity registry, surprise metric, USD bias. |
| `connectors/calendar/merge.py` | Canonical names, time clustering, event id. |
| `connectors/calendar/*_client.py` | Provider adapters with fixture fallback. |
| `db/database.py` | Upserts, revision detection, event release detection, queries. |
| `analytics/usd_regime.py` | Four pillars → composite → Hawkish/Neutral/Dovish. |
| `pipelines/sync_hub.py` | CLI: `--mode macro \| calendar \| market \| all`, poll loop, export. |
| `pipelines/notify.py` | Payload building + n8n / Telegram / Pushover delivery + log. |
| `app.py` | Streamlit dashboard. |

## 4. Data model

```sql
macro_series(series_id, obs_date, value, vintage_date, fetched_at, source)
             PK (series_id, obs_date, vintage_date)

calendar_events(event_id, source, event_name, currency, impact, release_time_utc,
                actual, forecast, previous, surprise, polarity_signal, status, updated_at,
                -- provenance
                source_event_id, event_key, surprise_pct, unit, merged_sources,
                raw_actual, raw_forecast, raw_previous, impact_rank)
             PK (event_id)

market_quotes(symbol, name, proxy_for, value, prev_close, change, change_pct, as_of, source, updated_at)
series_meta(series_id, title, units, frequency, …, updated_at)
sync_runs(run_id, mode, started_at, finished_at, status, counters…, details)
webhook_log(id, event_id, event_name, channel, payload, status, http_code, error, created_at)
```

`event_id = sha1(currency | canonical_name | release_time_utc)[:16]` — stable across runs, so the
same release is updated instead of duplicated.

## 5. Surprise → bias rules

```
surprise     = actual - forecast
surprise_pct = surprise / |forecast| * 100
tolerance    = max(2 % of |forecast|, 0.03 pp for percentage indicators)
```

| Surprise vs tolerance | `higher_hawkish` indicator | `higher_dovish` indicator |
|---|---|---|
| above | `bullish_usd` | `bearish_usd` |
| below | `bearish_usd` | `bullish_usd` |
| inside | `inline` | `inline` |

## 6. Regime scoring

1. For each series derive the indicator (YoY %, QoQ %, 3 m change, level).
2. Z-score the derived series against its own trailing history; when the derived series is
   degenerate (a perfectly linear trend yields a constant rate), fall back to the level versus
   its trend, then blend the two 50/50 when both exist.
3. Map to −1…+1 (`z / 2`, clipped) and apply the indicator's sign (unemployment is inverted).
4. Weight inside the pillar, then `pillar_score = 50 + 50 × weighted_average`.
5. Composite = weighted pillar average (30/30/20/20) → Hawkish ≥ 60, Dovish ≤ 40, else Neutral.
6. Calendar surprises are blended per keyword group, weighted by impact and recency.

## 7. Sync modes

| Mode | Cadence | Work |
|---|---|---|
| `macro` | daily / post-release | full FRED pull, new prints, revisions, parquet export |
| `calendar` | 1–5 min (hourly off-session) | poll feeds, merge, detect new `actual`, fire webhooks |
| `market` | 5 min | refresh DXY/UUP/EURUSD/2Y/10Y |
| `all` | – | all three plus a single curated export |

**Release detection** has two paths, because a provider may correct a timestamp:
1. the row existed with a NULL `actual` and now has one → release;
2. the row is new, already carries an `actual`, and was released inside
   `--alert-window-hours` → release (avoids alerting on historical backfill).

## 8. Failure handling

| Failure | Behaviour |
|---|---|
| FRED unreachable | falls back to the per-series fixture; the series is skipped and reported |
| Forex Factory 404/403 | next feed URL is tried, then the fixture |
| Investing.com 403 | JSON endpoint → Apify → HTML scrape → fixture, each step logged |
| Webhook target down | delivery failure recorded in `webhook_log`; the sync continues |
| Corrupt JSON fixture | logged, empty result, the rest of the run continues |

## 9. Testing strategy

74 offline tests: value parsing and polarity registry, surprise maths, both calendar clients
(fixture / JSON / HTML paths), cross-source de-duplication, revision detection and vintage
handling, release detection + webhook firing, regime scoring (hawkish and dovish scenarios) and
webhook dispatch for all three channels.

## 10. Verification performed

* `pytest tests -q` → **74 passed**.
* `python pipelines/sync_hub.py --mode all --offline` → 1 366 observations, 16 calendar events,
  5 market quotes, parquet export, regime = Hawkish 67.4.
* `python pipelines/sync_hub.py --mode all` (live) → 65 128 FRED observations, Forex Factory live
  (37 events / 10 USD), Investing degraded to its fixture after a 403, Yahoo quotes for 5 proxies,
  regime = Hawkish 67.4.
* `streamlit run app.py` → dashboard verified in the browser: theme-aware header, 14 KPI cards,
  market proxies, regime badge with four pillar bars, calendar table with colour-coded
  beat/miss pills and one row per de-duplicated event.
