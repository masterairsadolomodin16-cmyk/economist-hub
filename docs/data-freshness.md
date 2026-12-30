# Data freshness - how the hub stays current, and how you check it

A terminal that is right once and then stale is worse than one that is
obviously wrong. The hub's answer is that **every reading carries the stamp
of the source it came from**, and that the screen repaints itself when the
evidence moves.

Source of truth: [`db/database.py`](../db/database.py) (`freshness`),
[`server/api.py`](../server/api.py) (`freshness`),
[`pipelines/sync_hub.py`](../pipelines/sync_hub.py),
[`web/js/app.js`](../web/js/app.js).

---

## 1. What is actually refreshed, and how often

| Source | What it is | Local cadence | Cloud cadence |
|---|---|---|---|
| **FRED macro series** | the official macro layer and the economic-intelligence layer | every 15 min (`EconomistHub-MacroSync`) | every 5 min, on the short window |
| **Market proxies** | DXY, gold and the rest, from Yahoo | every 5 min (the bot's refresh) | every 5 min (the bot's refresh) |
| **Release calendar** | Forex Factory + Investing.com | every 5 min (`EconomistHub-CalendarPoll`) | every 5 min |
| **Assessment, regime, annual panel, transmission models** | model estimates | recomputed on every request | recomputed on every request |

The macro layer is the one that was not being kept current, and it is the
one the readings rest on. It is now pulled on a **short window**: the run
re-requests the last 30 days of every stored series (`FRED_FAST_LOOKBACK_DAYS`),
which finds every new print and every revision of the recent past at a
fraction of the traffic of a full pull.

```powershell
# the fast refresh - what the scheduled task runs
& 'D:\Economists Hub\.venv\Scripts\python.exe' pipelines\sync_hub.py --mode macro --fast

# a wider window, when you want the longer memory
& 'D:\Economists Hub\.venv\Scripts\python.exe' pipelines\sync_hub.py --mode macro --fred-lookback-days 120
```

> A series that publishes less often than the window - quarterly GDP, annual
> debt - has nothing inside it. That is not a failure: the log says so at
> `INFO`, and the stored observations of that series stay as they are until
> the daily full pull re-reads them.

---

## 2. How the screen updates itself

The server reads the store fresh on every request (`Cache-Control: no-store`,
a new database handle per request) and **recomputes** the assessment, the
regime, the annual panel and the transmission models from the stored
observations. Nothing is cached in the middle.

The page used to fetch its payloads once and never look again - the API
client memoises them for the life of the session. It now:

1. asks the server for the summary every minute, **bypassing the memo**;
2. compares the **fingerprint** of the stored evidence with the one it last
   saw;
3. repaints the current view only when the evidence actually moved - a new
   print, a revision, a new close, a new calendar event. A sync that merely
   re-reads what was already stored leaves the screen alone, so the reading
   does not flicker under you.

The repaint is quiet: no loading spinner, and the memoised payloads are
forgotten first, so every number on the screen is recomputed from the store.

---

## 3. How you check it

**The header** carries the age of each source and a live marker:

```
FRED 4m · Market 2m · Calendar 1m          live
```

Hover the freshness stamp for the full timestamps and the data each source
is as of. The **Live** marker turns to `offline` if the last check failed.

**Data Health** opens with the same evidence as a table - the source, when
it was last refreshed, how old that is, the data it is as of, and the
fingerprint the screen compares against.

**Every payload** carries `freshness` as well, so the Discord briefs and the
printed document can be checked the same way.

---

## 4. The fingerprint

The fingerprint is a hash of the *stored evidence*:

| Part | Moves when |
|---|---|
| macro | a sync records a new print or a revision |
| market | a quoted value changes, or a new daily close lands |
| calendar | an event is added or its status changes |

It does **not** move when a sync re-reads data that was already stored, so
"the data was checked five minutes ago" and "the data changed" are different
events on the screen.

The macro part counts the prints and the revisions the syncs have recorded,
rather than digesting the observation table: a revision published on the same
day as the print it corrects replaces the row in place, so the stored dates
and the count of observations would not show that a number moved. The digest
is cheap enough to run on every request.

---

## 5. The scheduled refreshes

```powershell
# the local macro refresher - every 15 minutes
powershell -ExecutionPolicy Bypass -File scripts\install_macro_sync_task.ps1

# remove it again (when the cloud host refreshes the same store)
powershell -ExecutionPolicy Bypass -File scripts\install_macro_sync_task.ps1 -Remove
```

The run log is `data\macro_sync.log`.

On the cloud the same engine runs from
[`.github/workflows/macro_sync.yml`](../.github/workflows/macro_sync.yml):
the **fast refresh** every five minutes, and the **full refresh** daily at
06:10 UTC, which re-reads the wider window, writes the curated parquet
snapshot and commits the store to the repository. The two workflows share
one concurrency group, because they write the same store.

---

## 6. What is *not* refreshed, and what is a model estimate

- The **reference library** (the frameworks and the textbook index) is
  static: it is metadata, not data.
- The **assessment, the regime, the annual panel and the transmission
  models** are *model estimates* over the stored observations, recomputed
  when they are asked for. They are not official history, and the screen
  says so where it matters.
- A **revision** is stored as a new vintage beside the old one, so the
  store keeps the trail; the newest vintage is the one the readings use.
- The **parquet snapshot** in `data/curated` is written by the full refresh,
  not by the fast one.
