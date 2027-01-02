# System Health & Observability

How the platform reports its own condition, and what each operational status
means.

Source of truth: [`analytics/data_quality.py`](../analytics/data_quality.py),
[`pipelines/sync_hub.py`](../pipelines/sync_hub.py),
[`db/database.py`](../db/database.py).

---

## 1. Operational statuses

**The hub as a whole** (`analytics/data_quality.py`):

| Status | Meaning |
|---|---|
| `HEALTHY` | Every tracked series has observations, none is behind schedule, and no calendar release is duplicated. |
| `DEGRADED` | A series is missing, a series is behind schedule, or the calendar holds a duplicated release. |
| `DISCONNECTED` | Nothing is stored at all - no series, no calendar event, no market quote. |

**A single series** (§2): `HEALTHY`, `DELAYED`, `STALE`, `MISSING`.

**A model reading**: `DATA LIMITED` is used by the recession-risk model when
fewer than three risk indicators are stored. The level below is **not** a
low-risk reading.

**A delivery** (`pipelines/notify.py`): a webhook delivery is `sent` or
`failed`, and a `failed` delivery is written to `webhook_log` with its HTTP
code and error. `FAILED` is a badge the formatting vocabulary knows
(`ui/formatting.py`); it is not a status the data-quality engine produces.

---

## 2. Series-level data health

Each tracked series is assessed individually and reported with a status. The
status comes from the **age of the newest observation** against the threshold
for the series' frequency:

| Status | Rule |
|---|---|
| `HEALTHY` | The staleness is **at or below** the threshold for the frequency. |
| `DELAYED` | The staleness is **above** the threshold but **at or below twice** it. |
| `STALE` | The staleness is **beyond twice** the threshold. |
| `MISSING` | No observation is stored at all. |

A frequency with no threshold configured is reported as *no threshold
configured* rather than judged - the engine never guesses.

`DATA_STALENESS_DAYS` sets that window, and it is keyed by **observation
frequency**, not by series:

| Frequency | Threshold (days) | Why |
|---|---|---|
| `daily` | 5 | covers a weekend plus a holiday or two |
| `weekly` | 10 | covers one missed week |
| `monthly` | 100 | a monthly series is 28 to 31 days apart, so it may sit three prints behind before it counts as delayed |
| `quarterly` | 235 | two quarters are 183 days, and a quarterly series that publishes with a lag sits at roughly 185 days |
| `annual` | 400 | an annual print can be a year and a half old before the next one is due |

The environment value is a `frequency=days` map that is **merged over** the
defaults: naming one frequency never drops the threshold of the others.

### 2.1 Publication-cadence overrides

FRED dates some series daily that it *releases* weekly. Judged against the
daily threshold, a series that is exactly on schedule reads as delayed - the
engine cries wolf. `config.py::PUBLICATION_CADENCE_OVERRIDES` states the real
release cadence for those series, and the data-quality engine uses it in place
of the FRED label:

| Series | FRED label | Real cadence |
|---|---|---|
| `DTWEXBGS` | Daily | Weekly (H.10 exchange rates) |
| `DPRIME` | Daily | Weekly (bank prime loan rate) |

`RBUSBIS` is deliberately left alone: FRED labels it monthly, the release it
belongs to is weekly, but the series as published is on a monthly cadence and
stays inside the monthly threshold.

### 2.2 Gaps inside a series

A hole in the middle of a series is detected against the **expected step** for
its frequency, not against a median: a gap wider than
**1.5 × the expected step** (`MISSING_GAP_FACTOR`) is flagged as a missing
observation. The expected step is one day for a daily series, seven days for a
weekly one, and so on.

A daily series publishes on **business** days, so the gap between a Friday
and the following Monday is the weekend and **not** a missing observation: the
engine measures a daily gap in weekdays, not in calendar days. A single
skipped session (a market holiday) stays inside the tolerance, the way a
single missed monthly print does for a monthly series; a hole of two or more
skipped sessions is reported.

Every series report carries its tier, category, polarity, source URL, latest
observation, previous observation, absolute change, percentage change where
meaningful, staleness in days, last successful synchronisation and the number
of revisions seen.

**Percentage change is suppressed** when the denominator is zero or negative
and the ratio would be misleading; the absolute change is always reported.

---

## 3. Component status

| Component | Source | Status is derived from |
|---|---|---|
| FRED | `sync_macro` | last run status, last successful sync, error count |
| Economic calendar | `sync_calendar` | provider failures, fallback use, events returned |
| Market data | `sync_market` | provider failures, quotes returned |
| Market history | `sync_history` | provider failures, points stored |
| Database | always available | connectivity check, integrity check |
| Scheduler | host | last expected run vs last recorded run |
| Webhooks | `webhook_log` | failed deliveries, duplicate skips |

The Data Health view in the dashboard renders all of them, including the
missing-series list and the stale-series list, which are kept disjoint: a
series that is missing is not also reported as stale.

---

## 4. Structured logging

Every operational event is written to the `system_events` table with a
structured row rather than only to a log file:

| Column | Meaning |
|---|---|
| `created_at` | UTC timestamp |
| `component` | `fred`, `calendar`, `market`, … |
| `operation` | `sync_macro`, `sync_calendar`, `sync_market`, … |
| `status` | `ok`, `empty`, `failed`, `degraded`, … |
| `message` | Human-readable detail |
| `duration_ms` | How long the operation took |
| `retry_count` | How many provider failures were absorbed |

Each synchronisation run is additionally recorded in `sync_runs`, with the
mode, start and finish time, status, and the counts of new observations,
revised observations, inserted and updated events, newly released events and
alerts sent.

A run with no `finished_at` is a run that **started and never finished** — the
host was switched off in the middle of it. It is evidence about the host, not
about the data, and it is counted in the **continuity record** rather than in
the freshness stamp. Full reference:
[`continuity.md`](continuity.md).

---

## 5. Failure handling

* **One provider failing never breaks a run.** The calendar layer catches a
  provider exception, counts it as a failed provider, continues with the other
  providers, and records the failure in `system_events`.
* **Fallbacks are labelled.** When Investing.com cannot be reached the
  bundled fixture is used and the run records that a fallback was used. The
  same applies to the market provider and to the FRED client in offline mode.
  The labels are `fred-fixture`, `yahoo-fixture`, `forexfactory-fixture` and
  `investing-fixture`; because each carries the `fixture` token, a fallback
  row is tiered `simulated` and never `official`.
* **Outages never corrupt stored data.** A failed fetch writes nothing; the
  previously stored observations stay exactly as they were. Verified by the
  offline runs, which each recorded `new_observations: 0, revised_observations: 0`.
* **Requests are bounded.** Every HTTP client carries a timeout and a retry
  count, and retries use exponential backoff.
* **Alerts never crash a sync.** A webhook failure is caught, recorded with
  its error, and the sync continues.

---

## 6. Duplicate alert prevention

Two independent guards stop the same release producing two alerts:

1. **Release detection** — an event only becomes a candidate when its actual
   was empty and is now populated, or when it is seen for the first time
   *with* an actual inside the alert window.
2. **Delivery tracking** — every successful delivery is written to
   `webhook_log` with a persistent `event_id`. `db.has_webhook_for(event_id)`
   is consulted before sending, so even a re-presented candidate is skipped
   and logged as `duplicate-skipped`.

The `event_id` is derived deterministically from the currency, the canonical
event name and the release timestamp, so it is stable across providers and
across runs.

---

## 7. Webhook channels

| Channel | Detection | Required configuration |
|---|---|---|
| n8n / generic JSON | a plain `https://` endpoint | `WEBHOOK_URL` |
| Telegram | a `telegram.org` host | `WEBHOOK_URL`, `TELEGRAM_CHAT_ID` |
| Pushover | a `pushover.net` host | `WEBHOOK_URL`, `PUSHOVER_TOKEN`, `PUSHOVER_USER` |
| Discord | a `discord.com` or `discordapp.com` host with an `/api/webhooks/` path | `WEBHOOK_URL` |

The webhook URL scheme is validated against `WEBHOOK_ALLOWED_SCHEMES`
(`https` and `http` by default). A URL with a scheme outside that list is
**blocked** and the run records `blocked-scheme` rather than sending.

### 7.1 Discord

Discord is detected by **host and path together**: the host has to be
`discord.com` or `discordapp.com` and the path has to contain
`/api/webhooks/`. A generic receiver that merely mentions Discord in its
query string is therefore not mis-detected. The endpoint is configured like
any other channel, as the full webhook URL:

```
https://discord.com/api/webhooks/<WEBHOOK_ID>/<WEBHOOK_TOKEN>
```

Discord does not accept the hub's flat n8n payload, so the event is re-rendered
into the shape its webhook API expects: one short plain-text `content` line
carrying the event name and the USD bias, and a single embed carrying the
`title`, the `description`, the `color`, the `fields`, the `timestamp` and the
`footer.text`. A missing number renders as `n/a`, because Discord rejects an
empty field value.

The embed colour follows the dollar bias: green for a USD-positive surprise,
red for a USD-negative one, and amber when there is no directional surprise.
Discord answers `204 No Content` on a successful delivery and `429` when the
webhook is rate limited; the first counts as sent and the second is recorded
as a failed delivery.

The generic, Telegram and Pushover channels are unchanged by this: only the
Discord body shape and its transport are new.

### 7.2 The session briefs

The session briefs use the same `WEBHOOK_URL` and the same `webhook_log`. They
are not release events, so they carry their own body: one `content` line and up
to three embeds - the condition of the dollar, the watch list, and what has
already landed. The Discord embed follows the same rules as the release
alert's: every field is inline and filled, a missing number renders as `n/a`,
and the timestamp is ISO-8601, because Discord rejects an embed whose
timestamp is not.

A brief's delivery key is `session-<session>-<local date>` and
`db.has_webhook_for(event_id)` is consulted before sending, so a brief is
never sent twice for the same session - the same guard the release alerts
use.

The scheduled runs are recorded by the host scheduler. On Windows the runner
appends to `data/session_alerts.log`; on a VPS it is the cron log. A run that
finds no session due records `not-due` and exits cleanly - that is the normal
state between briefs, not a failure.

Full reference: [`session-alerts.md`](session-alerts.md).

### 7.3 The economic bot

The economic bot posts live USD economic scenario updates. It reads the
economy with the platform's own engine, refreshes the market through the
platform's own sync, and posts through the platform's own notifier — so
there is one engine, one fetch path and one delivery path.

Its webhook is `DISCORD_WEBHOOK_URL` when it is set, and `WEBHOOK_URL`
otherwise. The URL itself is never written to a tracked file; `.env` is
git-ignored and `.env.example` carries only a placeholder.

Two things make it quiet:

* **The delivery guard.** The key is a hash of the reading's *discrete* parts
  — the regime label, the health band, the direction, the year's class, the
  two biases, and the two transmission estimates bucketed into five-point
  bands. `db.has_webhook_for(event_id)` is consulted before sending, so an
  identical scenario is never sent twice and a scenario that returns to a
  published state stays quiet. A price tick cannot produce a new alert.
* **The retries.** A failed delivery is attempted three times, with a backoff
  of 3 s and 6 s, and every attempt's failure is recorded in `webhook_log`
  with its HTTP code and error.

A cycle that cannot refresh the market logs the failure and continues on the
last stored prices; a stale price is better than no alert.

The scheduled runs are recorded by the host scheduler. On Windows the runner
appends to `data/econ_bot.log`; on a VPS it is the cron log. A cycle that
finds nothing new records `unchanged` and posts nothing - that is the normal
state between scenarios, not a failure.

Full reference: [`economic-bot.md`](economic-bot.md).

### 7.4 The release-alert poller and the always-on host

The alert that fires when a **High-impact release publishes a new actual** is
sent by the calendar sync, so it has a poller of its own: on Windows the
task `EconomistHub-CalendarPoll` runs it every five minutes through
`scripts/run_calendar_poll.cmd`, and the run log is `data/calendar_poll.log`.
A run that finds nothing new records no alert and posts nothing - that is the
normal state between prints, not a failure.

The **always-on host** is the same code on GitHub's runners, and it keeps its
own store - and therefore its own delivery log. Two runners polling the same
calendar have two guards, so the same print would arrive twice: **one runner
per channel**. When the cloud host goes live, remove the local poller:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1 -Remove
```

Full reference: [`github-actions-24x7.md`](github-actions-24x7.md).

---

## 8. Health checks

For a deployment, the following queries answer the operational questions:

```sql
-- last successful synchronisation per component
SELECT component, operation, status, created_at, duration_ms, retry_count
FROM system_events ORDER BY created_at DESC LIMIT 20;

-- runs that failed
SELECT mode, started_at, status, details FROM sync_runs
WHERE status <> 'ok' ORDER BY started_at DESC;

-- webhook deliveries that failed
SELECT created_at, event_name, channel, http_code, error
FROM webhook_log WHERE status <> 'sent' ORDER BY created_at DESC;

-- duplicate alerts that were suppressed
SELECT created_at, event_name FROM webhook_log
WHERE event_id IN (SELECT event_id FROM webhook_log GROUP BY event_id HAVING COUNT(*) > 1);

-- the daily market history the annual panel is built on
SELECT proxy_for, COUNT(*), MIN(obs_date), MAX(obs_date)
FROM market_history GROUP BY proxy_for;

-- database integrity
PRAGMA integrity_check;
PRAGMA foreign_key_check;
```

---

## 9. Database integrity and migrations

* Migrations live in `db/migrations/` and are applied by
  `db/migrations.apply_migrations(db)`, which is idempotent and records every
  applied file in `schema_meta`. Running it twice is a no-op.
* `003_market_history.sql` adds the `market_history` table — the daily
  closes for the dollar index and for gold — that the annual regime panel
  and the transmission model are estimated on.
* `004_macro_revision_seq.sql` adds the `revision_seq` column to the macro
  series' primary key, so a same-day revision is kept as a second row under
  the same vintage instead of overwriting the original print. The table is
  rebuilt rather than altered, because SQLite cannot add a column to a
  primary key.
* `PRAGMA integrity_check` and `PRAGMA foreign_key_check` are the acceptance
  checks after any restore or migration.
* The dashboard reads and the background synchronisation writes to the same
  SQLite file. WAL mode plus the upsert-based write path means a concurrent
  read never sees a partially written batch, and two synchronisation runs
  cannot double-write the same observation.
* The curated export (`data/curated/*.parquet`, with a CSV fallback) is
  written atomically enough to be regenerated at any time.

---

## 10. Recovery

| Situation | Action |
|---|---|
| A synchronisation was interrupted | Re-run the same mode. The upsert path is idempotent, so the interrupted batch is simply re-fetched. Check `sync_runs` for a row with no `finished_at`. |
| The database is corrupt | Restore the most recent backup, then run `PRAGMA integrity_check` before restarting the scheduler. |
| The database was restored from a backup | Re-run `apply_migrations` — it is idempotent — and then one `--mode all` synchronisation to bring the data current. |
| A provider is down | Nothing to do. The run degrades, records the failure, and the next run recovers. |
| The terminal shows stale data | Check `system_events` for the last successful sync and the `last_sync` block in the dashboard header. |
