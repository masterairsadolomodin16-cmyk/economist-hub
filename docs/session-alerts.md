# Session briefs - the USD condition note before a session

Twice a day, an hour before the **Tokyo** session opens the Asia day and an
hour before the **New York** session opens the US day, the hub can send a short
note to a Discord webhook: what the US economy reads like, where the dollar
stands, and what could move it.

Source of truth: [`analytics/session_brief.py`](../analytics/session_brief.py),
[`pipelines/session_alerts.py`](../pipelines/session_alerts.py),
[`pipelines/notify.py`](../pipelines/notify.py).

---

## 1. What the brief says

Three things, and nothing else.

**1. The condition of the dollar.** The health score and its band, the
condition (strong / solid / fragile / stressed), the direction, the cycle, the
recession risk, the USD regime and its score, the USD bias, and the scarcity
read - the gap between the liquidity index and the fundamentals index.

**2. Where the dollar stands.** The stored market proxies: the dollar index,
the dollar ETF, EUR/USD, GBP/USD, USD/JPY, gold, the two-year yield and the
ten-year yield, each with its last change.

**3. What could move it.** The day's high- and medium-impact releases, each
with the direction the hub's own polarity rules give and what the release has
to do to print for that direction to hold - followed by what has already
landed.

### 1.1 What a release's direction is

The direction attached to a release is a **reaction function**, not a forecast
of price. It says how the dollar has tended to react to that kind of print:

| Release | Direction | Meaning |
|---|---|---|
| CPI, core PCE, PPI, ISM, PMI, payrolls, wages | USD-positive | Above the forecast is USD-positive, below it is USD-negative. |
| Unemployment rate, jobless claims, retail sales, consumer sentiment | USD-negative | Above the forecast is USD-negative, below it is USD-positive. |
| FOMC rate decision | no clear directional read | The dollar's reaction is not mechanical. |
| Anything the rules do not cover | unclassified | No directional rule covers this release. |

The rules live in
[`connectors/calendar/surprise.py`](../connectors/calendar/surprise.py) and are
the same rules the release alerts use.

### 1.2 What it is not

The brief says this about itself, every time, in its own notes:

- The health reading, the regime and the scarcity read are **this platform's
  own analytical framework** - a model estimate over stored observations, not
  official statistics.
- A release's direction is a **reaction function**, not a forecast of price.
- Market levels are the **last stored proxies** and may be behind the live
  market.

---

## 2. When it fires

The times come from the IANA timezones, not from a fixed local clock, so a
daylight-saving change cannot shift them.

| Session | Opens | Brief is due | In UTC | In Manila (UTC+8) |
|---|---|---|---|---|
| Tokyo | 09:00 JST | 08:00 JST | 23:00 UTC | 07:00 the next day |
| New York (winter) | 09:30 EST | 08:30 EST | 13:30 UTC | 21:30 |
| New York (summer) | 09:30 EDT | 08:30 EDT | 12:30 UTC | 20:30 |

Check the times on your own machine at any time:

```bash
python -m pipelines.session_alerts --times
```

A slot stays due for **half an hour** after its time. A watcher that wakes a
few minutes late still sends the brief; after that the brief is stale and the
reader gets the next one instead.

---

## 3. What is delivered

The Discord body is one `content` line and up to three embeds:

```
New York session opens 09:30 EST (2026-12-29 14:30 UTC) - USD STRONG - health 65.171 (Healthy) - IMPROVING - regime 35.4 Moderately Bullish USD

[USD condition - New York session]
  the health reading, the cycle, the recession risk, the coverage and the
  market line, plus eight fields: health, condition, direction, cycle,
  recession risk, USD regime, USD bias, USD scarcity

[What to watch]
  one line per release: time, name, impact, the direction and what has to
  print for that direction to hold, with the forecast and the previous

[What has already landed]
  one line per released print: actual against forecast, and its direction
```

The embed colour follows the regime: green for a bullish dollar, red for a
bearish one, amber when the regime is neither. The same body is shaped for
Telegram, Pushover and any generic receiver.

The delivery key is `session-<session>-<local date>`, and it is checked
against the webhook log before sending, so **a brief is never sent twice** for
the same session.

### 3.1 When a brief is missed

If the host is off when a slot comes due, the brief is missed — and the
delivery log holds no attempt for it. The **continuity record** shows that
inside the terminal, and the **catch-up digest** tells the reader about it in
the channel: which briefs were missed, the longest refresh gap over that
window, and the age of every source.

See [`continuity.md`](continuity.md) and [`catch-up.md`](catch-up.md).

---

## 4. Running it

```bash
# The next brief that is due (the normal scheduled entry point).
python -m pipelines.session_alerts

# One session, whether or not it is due.
python -m pipelines.session_alerts --session tokyo
python -m pipelines.session_alerts --session newyork

# Send now, even if the session is not an hour away.
python -m pipelines.session_alerts --session newyork --force

# Build the brief and print it without sending anything.
python -m pipelines.session_alerts --session newyork --dry-run

# When the next briefs are due.
python -m pipelines.session_alerts --times

# Stay running and send every brief as it falls due.
python -m pipelines.session_alerts --watch
```

`--session <name>` only sends when that session's slot is due. That is what
makes a timer safe: the task can run as often as it likes and the brief still
goes out exactly once.

---

## 5. Scheduling

### 5.1 Windows Task Scheduler

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_session_alerts_task.ps1
```

Two tasks are registered, one per session, each running every five minutes:

| Task | Runs |
|---|---|
| `EconomistHub-SessionBrief-Tokyo` | `scripts\run_session_brief.cmd tokyo` |
| `EconomistHub-SessionBrief-Newyork` | `scripts\run_session_brief.cmd newyork` |

The runner writes to `data\session_alerts.log`:

```powershell
Get-Content 'D:\Economists Hub\data\session_alerts.log' -Tail 20
```

Remove them again with `-Remove`.

### 5.2 VPS / cron

`crontab.example` carries the cron entries:

```cron
*/5 * * * * cd $HUB && $PY -m pipelines.session_alerts --session tokyo >> $LOGDIR/session_tokyo.log 2>&1
*/5 * * * * cd $HUB && $PY -m pipelines.session_alerts --session newyork >> $LOGDIR/session_newyork.log 2>&1
```

On a small VPS the cheaper way to run them is one long-lived process under
systemd, which wakes exactly when a brief is due instead of starting Python
every five minutes:

```ini
[Service]
WorkingDirectory=/opt/economist-hub
ExecStart=/opt/economist-hub/.venv/bin/python -m pipelines.session_alerts --watch
Restart=always
RestartSec=30
```

### 5.3 The watcher

`--watch` keeps one process alive and sends every brief as it falls due. It
remembers the slot it has already handled, so it never re-reads the same brief,
and the delivery guard stops it sending one twice even if the process is
restarted in between.

### 5.4 The runner that never sleeps

All of the above runs on the machine it was registered on: close the laptop
and the briefs stop with it. **GitHub Actions** is the runner that stays
awake - `.github/workflows/discord_bot.yml` polls every five minutes and
sends each brief when it falls due, with the same times computed from the
IANA zones and the same delivery guard.

Full reference: [`github-actions-24x7.md`](github-actions-24x7.md).

---

## 6. The webhook

The webhook URL is read from `WEBHOOK_URL` in `.env`. It is never written to a
tracked file. `.env.example` carries only a placeholder.

```ini
WEBHOOK_URL=https://discord.com/api/webhooks/<id>/<token>
```

Discord is detected by its host and its `/api/webhooks/` path, so no channel
switch is needed.

> A Discord webhook URL is a credential: anyone holding it can post to the
> channel. It was pasted into a chat once already - **rotate it** in the
> Discord channel settings and put the new one in `.env`.

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Nothing arrives. | `WEBHOOK_URL` is not set, or the file is not there. | Check `.env`; `python -m pipelines.session_alerts --dry-run` shows the body that would be sent. |
| The task says `not-due` every run. | The slot is not due yet - this is the normal state. | `python -m pipelines.session_alerts --times` shows the next due time. |
| The brief arrives, but it is the wrong session. | The `--session` argument does not match the slot. | The task arguments are `tokyo` and `newyork`. |
| The same brief arrives twice. | The delivery log was cleared by hand. | The guard reads `webhook_log`; do not delete those rows. |
| Discord answers `HTTP 400`. | The embed was rejected - usually a timestamp that is not ISO-8601. | `tests/test_session_alerts.py` covers the embed shape; run the suite. |
| The times look wrong after a DST change. | The machine has no tz database. | `pip install tzdata` (declared in `requirements.txt` for Windows). |

The last run of every scheduled task is recorded by Task Scheduler itself:

```powershell
Get-ScheduledTaskInfo -TaskName 'EconomistHub-SessionBrief-Newyork' |
    Select-Object LastRunTime, LastTaskResult
```

`LastTaskResult 0` means the task ran cleanly. The run's own output is in
`data\session_alerts.log`.
