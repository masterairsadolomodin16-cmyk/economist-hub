# Continuity - what the hub delivered, and what it could not

A hub that only knows what it knows because it was awake to learn it has to
say so.  The **continuity record** is that sentence: it says how much of the
last days the platform was watching, what it sent, and where it stopped.

It is **read from the delivery log and the refresh record** - the evidence the
rest of the terminal is already built on.  Nothing in it is inferred from a
number, and nothing in it is estimated.

Source of truth: [`analytics/continuity.py`](../analytics/continuity.py),
[`db/database.py`](../db/database.py),
[`server/api.py`](../server/api.py) (`continuity`),
[`web/js/app.js`](../web/js/app.js).

---

## 1. What the record holds

| Field | Meaning |
|---|---|
| `checked_at` | when the record was taken (UTC) |
| `window_days` | how many days of session slots the record covers - 14 by default |
| `service_start` | when the platform first recorded anything |
| `channel_start` | when the platform first tried to reach the reader |
| `verdict` | `continuous` when nothing was missed and no gap opened, `interrupted` otherwise |
| `delivered` / `missed` / `pending` | the session slots, in total |
| `coverage` | delivered ÷ (delivered + missed), as a fraction |
| `unfinished_runs` | refresh runs that started and never finished |
| `sessions` | one entry per session, with its slots |
| `gaps` | up to ten refresh gaps, longest first |
| `notes` | the plain-language reading of the record |

---

## 2. Delivered and missed

The unit of account is a **session slot**: the moment a session brief came
due.  A brief is due an hour before its session opens, and the slot stays
open for half an hour after that, so the scheduler can still deliver it.

| Status | When |
|---|---|
| `delivered` | the delivery log holds the slot's key - the brief went out |
| `missed` | the log does not hold it, and the slot's window has closed |
| `pending` | the log does not hold it, and the slot's window is still open |

The delivery keys come from `webhook_log` with the status `sent`
(`db.delivered_event_ids()`); a delivery that failed is not a delivery, and a
slot whose delivery failed counts as missed once its window has closed.

**The window never reaches back before the channel existed.**  A slot that
came due before the platform first tried to reach the reader was not missed -
it simply did not exist yet.  The test is on the *moment the slot came due*,
not on the day: a channel that opened at noon has not missed the morning's
slot.

---

## 3. The refresh gaps

A gap is a period **between two finished runs of the same mode** that is
longer than the cadence can explain.  The threshold is 45 minutes
(`DEFAULT_GAP_MINUTES`); anything longer is reported, longest first, with the
mode, the length in minutes and the two ends.

A gap is not an estimate: both of its ends are timestamps the platform wrote
itself, in `sync_runs.finished_at`.

---

## 4. The unfinished runs

A run that **started and never finished** is counted separately
(`unfinished_runs`).  It is evidence about the **host**, not about the data:
the pull was cut short, most often because the machine was switched off in
the middle of it.

This is why the freshness stamp of a source is the newest run that
*finished* - a run that never finished says nothing about how current the
data is.  The unfinished count belongs here, in the continuity record, and
not in the freshness stamp.  See
[`data-freshness.md`](data-freshness.md) §3.1 and §3.2.

---

## 5. The verdict

The verdict is `continuous` when **no slot was missed and no refresh gap
opened**, and `interrupted` otherwise.

The notes say which of the two it was, in plain language: how many briefs
were missed out of the slots that came due, how long the longest refresh gap
was and when it ran, and how many refresh runs died on the way.

The point is not to look apologetic.  It is to let a reader see, in one line,
whether the readings in front of them are the product of a hub that never
stopped watching.

---

## 6. The API route

```
GET /api/continuity
```

The route is served by `server/app.py` and assembled by
`server/api.py::continuity`, which is a thin call into
`analytics/continuity.py::continuity`.  The payload shape is described in
[`interface.md`](interface.md) §1.8.

The same record also rides along in the **Data Health** payload, under
`continuity`:

```
GET /api/data-health   ->  { ..., "continuity": { ... } }
```

---

## 7. Where it shows in the terminal

The **Data Health** view (the seventh of the eight) carries it:

* a **Coverage** tile - the share of the slots that came due and were
  delivered;
* a **per-session table** - delivered, missed, pending and coverage for the
  Tokyo session and the New York session;
* a **where the refreshes stopped** table - the mode, the length, the two
  ends of each gap.

The verdict itself is shown as the reading of the record, next to the
freshness evidence, so a reader can tell in one look whether the numbers on
the screen were collected by a hub that was running.

The record also has a **voice**. When the economic bot's cycle finds session
slots that came due and were never delivered, it posts a **catch-up digest**
telling the reader which briefs were missed, the longest refresh gap over that
window and the age of every source. See [`catch-up.md`](catch-up.md).

---

## 8. The evidence it is read from

| Question | Answered by |
|---|---|
| Which briefs went out? | `webhook_log` rows with the status `sent` |
| When did the platform start? | the earliest `sync_runs.started_at` and `webhook_log.created_at` |
| When did the channel start? | the earliest `webhook_log.created_at` |
| When did each mode last refresh? | the finished runs in `sync_runs`, per mode |
| Which runs died on the way? | the `sync_runs` rows with no `finished_at` |

Full reference: [`system-health.md`](system-health.md),
[`data-freshness.md`](data-freshness.md), [`catch-up.md`](catch-up.md).
