# The economic bot — a live scenario reader for Discord

The hub already knows how to read the economy: the economic condition engine
grades the United States, the USD regime engine scores the dollar on four
pillars, and the annual panel classifies each year and measures how the macro
reading reaches the dollar and gold. What was missing was a voice.

The **economic bot** is that voice. It polls, it reads, and it posts a short
scenario update to a Discord webhook when the reading actually changes — when
the regime moves from one reading to another, or when the macro drivers move
the transmission estimate by a band. It never repeats itself.

Source of truth: [`pipelines/econ_bot.py`](../pipelines/econ_bot.py),
[`analytics/annual_regime.py`](../analytics/annual_regime.py),
[`pipelines/notify.py`](../pipelines/notify.py).

---

## 1. What it posts

One `content` line and up to three embeds.

**1. The current regime.** The USD regime score and its label, the economic
condition, the direction, the cycle, the recession risk, the health score and
its band, and where the dollar and gold stand.

**2. The key driver.** The year's classification and what is driving it, plus
the macro part of the fitted transmission model — what the drivers imply for
the dollar and for gold.

**3. What could move it.** The upcoming high- and medium-impact releases, each
with the direction the hub's own polarity rules give, the forecast and the
previous print.

**4. The risk caveats.** What the reading does not cover, every time.

### 1.1 The body

```
USD scenario update · regime Moderately Bullish USD (34.3) · STRONG ·
health 65.1 (Healthy) · IMPROVING · USD neutral · gold negative

[Current regime · USD scenario update]
  Moderately Bullish USD (34.3) · STRONG · health 65.1/100 (Healthy) ·
  IMPROVING · cycle Early Expansion · recession risk LOW · coverage 89%
  Dollar index 106.37 ▲ +0.00% · Gold 3632.6 ▲ +0.39%

[Key driver and risk caveats]
  Prices above the target with output at its trend rate - a cost or supply
  pressure
  Macro transmission: the macro drivers imply +2.8% for the dollar and
  -11.7% for gold.
  · A model estimate over official observations, not a forecast of price.
  · A release's direction is a reaction function — not a price forecast.
  · Market levels are the last stored proxies and may be behind the live market.

[What could move it]
  **13:30 UTC Core PCE Price Index y/y** (High) — USD-positive above the
  forecast, USD-negative below · forecast 2.90%, previous 3.00%
```

The embed colour follows the regime score: **green** at +25 or above, **red**
at −25 or below, **amber** in between. Every embed field is inline and
filled, and the timestamp is ISO-8601, because Discord rejects an embed whose
timestamp is not.

### 1.2 What it is not

A **model estimate over official observations**, never a forecast of price. The
caveats travel with every message.

The bot reuses the platform's own pieces — the sync pipeline, the analytics
engine and the webhook notifier — so there is **one engine and one delivery
path**, not a second dashboard and a second dispatcher.

---

## 2. Running it

```bash
# One cycle: read the scenario, post it if it has changed, exit.
python -m pipelines.econ_bot

# The same, stated explicitly.
python -m pipelines.econ_bot --once

# Build the alert and print it without sending anything.
python -m pipelines.econ_bot --dry-run

# Stay running and post as the reading changes.
python -m pipelines.econ_bot --watch

# A different cadence, and a bounded run (0 iterations = never stop).
python -m pipelines.econ_bot --watch --interval 900 --iterations 40

# Log every step.
python -m pipelines.econ_bot --verbose
```

Exit status is `0` when the alert was sent, when the reading was unchanged, or
when it was a dry run, and `1` when the delivery failed.

Each cycle refreshes the market before it reads: the existing `sync_market`
for the current quotes and `sync_history` for the trailing thirty days of
daily closes. A refresh that fails is logged and the cycle continues on the
last stored prices — a stale price is better than no alert.

---

## 3. Deduplication

The delivery key is a **hash of the reading's discrete parts only**:

| Part | Why it is in the key |
|---|---|
| the USD regime label | a change of label is a change of scenario |
| the health band | a change of band is a change of scenario |
| the direction | a change of direction is a change of scenario |
| the year's regime class | a reclassification of the year is a change of scenario |
| the USD bias | the call itself |
| the gold bias | the call itself |
| the dollar transmission estimate, in **5-point bands** | a model revision worth half a point is not a new scenario |
| the gold transmission estimate, in **5-point bands** | the same |

The prices themselves are deliberately **not** in the key: a dollar that moves
by a cent must not produce a new alert, but a reading that moves from
"moderately bullish" to "strongly bullish" must.

The hash becomes the delivery key `econbot-regime-<12 hex>`, and
`db.has_webhook_for(event_id)` is consulted **before** sending. A scenario
that returns to a state already published therefore stays quiet, and a
scenario already published is never repeated — the same guard the release
alerts and the session briefs use.

A price move that does not change any discrete part produces the answer
`unchanged`, and nothing is sent:

```
unchanged [econbot-regime-3f1a9c47b2e0]
```

---

## 4. Delivery, retries and errors

The bot posts through the platform's own `WebhookNotifier.send_payload`, so
the Discord body shape, the channel detection, the scheme validation and the
delivery log are the ones the rest of the platform uses.

* **Three attempts** per alert, with a backoff of 3 seconds × the attempt
  number between them (3 s, then 6 s).
* A failed attempt is logged with its HTTP code and its error; the last
  attempt's result is the one reported.
* Discord answers **204 No Content** on success, **400** when it rejects the
  body (usually a timestamp that is not ISO-8601) and **429** when the webhook
  is rate limited.
* A failure is recorded in `webhook_log` with its error, so the Data Health
  view shows it like any other delivery.
* A cycle that raises is caught and logged; the watcher survives it and runs
  the next cycle.

---

## 5. The webhook

The bot reads `DISCORD_WEBHOOK_URL` from `.env`, and falls back to
`WEBHOOK_URL` when it is empty. The separate variable exists so the scenario
updates can be pointed at a different channel from the release alerts without
a second configuration.

```ini
# .env  (git-ignored - never commit this file)
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/<id>/<token>
```

`.env.example` carries only a placeholder. **The webhook URL is never written
to a tracked file** — not in the source, not in the documentation, not in the
git history.

> A Discord webhook URL is a credential: anyone holding it can post to the
> channel. It has been pasted into a chat more than once — **rotate it** in
> the Discord channel settings and put the new URL in `.env`. The old token
> stays valid until you delete it.

Discord is detected by its host (`discord.com` / `discordapp.com`) and its
`/api/webhooks/` path, so no channel switch is needed.

---

## 6. Scheduling

The bot is safe to run on a timer: the deduplication decides whether an alert
is warranted, not the schedule. A run that finds nothing new answers
`unchanged` and sends nothing.

### 6.1 Windows Task Scheduler

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1
```

One task is registered — `EconomistHub-EconBot` — running every five minutes
through `scripts\run_econ_bot.cmd`, which appends to `data\econ_bot.log`:

```
==== Tue 12/29/2026 17:00:00.76 economic bot cycle ====
unchanged [econbot-regime-fe70bd650589]
```

Check what it did:

```powershell
Get-ScheduledTaskInfo -TaskName 'EconomistHub-EconBot' |
    Select-Object LastRunTime, LastTaskResult
Get-Content 'D:\Economists Hub\data\econ_bot.log' -Tail 20
```

`LastTaskResult 0` means the cycle ran cleanly; `unchanged` means the reading
had not moved, so nothing was posted.

Remove the task again with `-Remove`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1 -Remove
```

To register it by hand instead:

```powershell
$action = New-ScheduledTaskAction `
    -Execute 'D:\Economists Hub\.venv\Scripts\python.exe' `
    -Argument '-m pipelines.econ_bot --once' `
    -WorkingDirectory 'D:\Economists Hub'
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) `
    -RepetitionInterval (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName 'EconomistHub-EconBot' `
    -Action $action -Trigger $trigger `
    -Description 'Live USD economic scenario updates to Discord'
```

### 6.2 VPS / cron

```cron
*/5 * * * * cd $HUB && $PY -m pipelines.econ_bot --once >> $LOGDIR/econ_bot.log 2>&1
```

`crontab.example` carries the entry.

### 6.3 A single always-on process

On a small VPS the cheaper way to run it is one long-lived process that wakes
on its own cadence instead of starting Python every five minutes:

```ini
# /etc/systemd/system/economist-hub-econbot.service
[Unit]
Description=Economist Hub economic bot
After=network-online.target

[Service]
User=eh
WorkingDirectory=/opt/economist-hub
ExecStart=/opt/economist-hub/.venv/bin/python -m pipelines.econ_bot --watch
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

The watcher's default cadence is **300 seconds** (five minutes); `--interval`
changes it. `--iterations 0` means "never stop".

### 6.4 The cadence, stated plainly
| Trigger | When |
|---|---|
| Poll interval | every **300 s** by default (`--interval`) |
| Price refresh | every cycle — quotes plus a 30-day history window |
| An alert is posted | only when the reading's discrete parts change |
| Delivery attempts | up to **3** per alert, 3 s and 6 s apart |

The bot does **not** wait for a macro release to decide to speak — it reads the
whole scenario every cycle, and the release list is part of the message. The
calendar itself is refreshed by the platform's calendar sync, which is what
fires the release alerts.

### 6.5 The runner that never sleeps

Everything above runs on the machine it was registered on. A laptop that is
closed is a host that is not there.

**GitHub Actions** is the runner that stays awake:
`.github/workflows/discord_bot.yml` polls every five minutes, reads the
economy with the same engine and posts the same alert, with the same
deduplication - the guard travels with the store the runner keeps. It needs
three secrets and seeds its own store on a cold runner.

Full reference: [`github-actions-24x7.md`](github-actions-24x7.md).

---

## 7. The annual panel behind the reading

The bot's "year" block and its transmission numbers come from
[`analytics/annual_regime.py`](../analytics/annual_regime.py), the module
that computes the 2018–2026 panel. The full method — the growth
decomposition, the equations, the decision matrix, the fitted transmission
models and where they diverge — is in
[`docs/annual-regime-2018-2026.md`](annual-regime-2018-2026.md).

The report tables can be regenerated at any time:

```bash
python scripts/annual_regime_report.py            # the tables
python scripts/annual_regime_report.py --markdown # the whole section
```

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Nothing arrives. | `DISCORD_WEBHOOK_URL` and `WEBHOOK_URL` are both empty. | Check `.env`; `--dry-run` prints the body that would be sent. |
| The answer is always `unchanged`. | The reading has not changed since the last alert — the normal state. | The scenario only changes when the regime, the band, the direction, the year class, a bias or a transmission band moves. |
| Discord answers `HTTP 400`. | The embed was rejected — usually a timestamp that is not ISO-8601. | `tests/test_econ_bot.py` covers the embed shape; run the suite. |
| Discord answers `HTTP 429`. | The webhook is rate limited. | The bot already retried three times; wait and let the next cycle try again. |
| The message shows an old price. | The market refresh failed and the bot fell back to the last stored quote. | The warning is in the log; check the market provider (`MARKET_PROVIDER`, `DXY_SYMBOL`, `XAUUSD_SYMBOL`). |
| The transmission numbers are missing. | The transmission model could not be estimated. | It needs the weekly sample: the real 10-year yield, the NFCI and the market history. Run `python -m pipelines.sync_hub --mode history --history-years 12` and the macro sync. |
| The year is classified oddly. | The year is partial (the current year is always partial). | The panel flags it; see the limits section of the annual document. |

---

## 9. Tests

```bash
python -m pytest tests/test_econ_bot.py -o addopts=
```

They cover the reading's shape, the signature's stability under a price move
and its change under a regime change, the Discord body shape (every field
inline and filled, an ISO-8601 timestamp), the deduplication guard, the retry
behaviour, and the preference for `DISCORD_WEBHOOK_URL` over `WEBHOOK_URL`.

The suite is fully offline: no test sends anything to Discord.
