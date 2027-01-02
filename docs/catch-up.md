# The catch-up digest — what the hub missed while it was away

A reader who gets a brief every session does not need to be told what happened
while the host was off. A reader who **missed** a brief needs to know that they
missed it, and why — otherwise the silence looks like a reading that had nothing
to say.

The catch-up digest is that message. It is one short post, sent when the hub
comes back from an outage and finds that session briefs came due and were never
delivered.

Source of truth: [`analytics/catchup.py`](../analytics/catchup.py),
[`analytics/continuity.py`](../analytics/continuity.py),
[`pipelines/econ_bot.py`](../pipelines/econ_bot.py).

---

## 1. What it says

Three things, all of them read from the record:

**1. The briefs that were missed.** Each one, with its due time in the
session's own timezone — `31 Dec 08:00 JST` is the Tokyo brief that was due
an hour before the Tokyo session opened.

**2. The longest refresh gap that overlaps the missed window.** The period
between two finished refreshes that the cadence cannot explain. The digest
names the gap and says that no refresh finished in that period — it does not
claim the gap explains every missed brief, because it may not: a brief can be
missed because the brief task was never running while the refreshes were.

**3. The age of every source.** FRED, the market proxies and the calendar, each
with how long ago it was last refreshed. The screen's own freshness stamp, in
one line.

The closing line is **derived, never asserted**: the readings are called current
only when every source says so — that is, when each was refreshed within the
hour. Otherwise the digest says that the source ages are listed above, because
a stale source and a fresh one are not the same claim.

### 1.1 What it is not

- It is **not an apology and not a forecast**. It reports the delivery record
  and the refresh record; nothing in it is estimated.
- It does **not** claim a cause it cannot see. The reason a brief was missed
  is always the same and always the same true thing: *the delivery log holds
  no attempt for that slot*. The gap is offered as evidence about the host,
  not as a verified cause.
- It does **not** invent a reading, a price or a release that was missed. The
  briefs it lists are the ones the hub was supposed to send, not the ones it
  makes up.

---

## 2. When it fires

A digest is due when there is at least one session slot that:

1. **came due** — an hour before a session opened;
2. **was never delivered** — the delivery log holds no successful delivery for
   its key (`session-<session>-<local date>`), and no attempt at all;
3. **has closed** — its half-hour tolerance has passed;
4. **has not been reported** — the last digest did not already cover it.

The window never reaches back before the channel existed. A slot that came due
before the platform had ever reached the reader was not missed — it did not
exist yet. A platform with no delivery record and no refresh record has no
history at all, so it missed nothing.

The digest looks back **seven days** by default. The continuity record behind
it covers **fourteen**.

---

## 3. The key — why the same outage is never reported twice

The delivery key is `catchup-<newest missed slot due_at>`:

```
catchup-2027-01-01T23:00:00Z
```

The digest covers **every missed slot after the last one it reported**, so:

* the same outage is reported **once**. After the digest is delivered, its key
  is in the webhook log, and the slots it covered are no longer new;
* a **later outage** is reported on its own, with its own key — the reader
  hears about it separately, which is what they need;
* a **failed** delivery is not recorded as a report, so the next cycle tries
  again.

The key is written to the same `webhook_log` table every other delivery uses,
and it is checked before sending. The delivery log is the only memory the
digest has — there is no second table and no second scheduler.

---

## 4. Where it runs

The digest is part of the **economic bot's cycle**. There is no new scheduled
task and no second dispatcher: the bot already refreshes the market, already
reads the scenario, and already owns the webhook.

```
cycle
 ├─ refresh the market proxies
 ├─ catch-up digest      ← sent first, when there is something to report
 └─ scenario update      ← sent only when the reading has changed
```

The order matters. A reader who missed a brief has to hear about it **before**
the new reading lands on top of it — otherwise the scenario update arrives
first and the digest reads as an aside.

The digest is sent even when the scenario has **not** changed. That is the case
that matters most: the hub came back, the reading is the same as before, and
the only thing new is the fact that the briefs were missed.

```bash
python -m pipelines.econ_bot --dry-run   # prints the digest under the scenario
```

---

## 5. What is delivered

The Discord body is one `content` line and one embed:

```
Catch-up: 5 session briefs were missed.

[What was missed]
· New York session — brief due 29 Dec 08:30 EST
· Tokyo session — brief due 31 Dec 08:00 JST
· Tokyo session — brief due 01 Jan 08:00 JST
· New York session — brief due 01 Jan 08:30 EST
· Tokyo session — brief due 02 Jan 08:00 JST
  The longest refresh gap: 15.9 hours (2027-01-01T08:49:57Z → 2027-01-02T00:44:35Z) — no refresh finished in that period
  The evidence now: FRED 9m · Market now · Calendar now
  Economist Hub · the delivery log holds no attempt for these slots · the readings are current now
```

The embed is amber — it is neither a bullish nor a bearish reading, it is an
account of an absence. The same body is shaped for Telegram, Pushover and any
generic receiver.

---

## 6. Reading it without sending it

```bash
# The digest, exactly as it would go out, with the scenario under it.
python -m pipelines.econ_bot --dry-run
```

The dry run returns the digest under `catch_up`:

```json
{
  "catch_up": {
    "event_id": "catchup-2027-01-01T23:00:00Z",
    "status": "dry-run",
    "count": 5,
    "missed": [ ... ],
    "body": { "content": "...", "embeds": [ ... ] }
  }
}
```

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| No digest after an outage. | Every missed slot was already reported by an earlier digest. | Check `webhook_log` for a row whose `event_id` starts with `catchup-`; the digest is idempotent by design. |
| No digest, and the briefs really were missed. | The delivery log holds a *failed* attempt, or no attempt, for the slot — but the slot is older than the seven-day window, or it came due before the channel existed. | `GET /api/continuity` shows the coverage and the gaps; the window never reaches back before the channel started. |
| The digest lists briefs that were sent. | The delivery row was deleted by hand. | The digest reads `webhook_log`; do not delete those rows. |
| The digest says the readings are stale. | A source was last refreshed more than an hour ago. | That is the point of the line — check `GET /api/data-health` for the source that is behind. |
| The digest never arrives. | `DISCORD_WEBHOOK_URL` is not set, or the delivery failed. | The delivery is retried three times with a backoff, and a failed delivery is not recorded as a report, so the next cycle tries again. |

The last run of the bot task is recorded by Task Scheduler itself:

```powershell
Get-ScheduledTaskInfo -TaskName 'EconomistHub-EconBot' |
    Select-Object LastRunTime, LastTaskResult
```

`LastTaskResult 0` means the cycle ran cleanly. The run's own output is in
`data\econ_bot.log`.
