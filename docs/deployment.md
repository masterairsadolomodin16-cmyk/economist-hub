# Deployment, operations and recovery

## 1. Local installation (Windows)

```powershell
cd "D:\Economists Hub"
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# put your FRED key in .env, then:
.\.venv\Scripts\python.exe pipelines\sync_hub.py --mode all --offline   # seed
.\.venv\Scripts\python.exe -m server.app --port 8610                   # the terminal
```

Open <http://127.0.0.1:8610>.

### 1.1 The terminal's web server

The terminal is a web application.  `server/app.py` serves both halves of it:
the JSON API of `server/api.py` and the front end under `web/`.  It is written
against the standard library only - `ThreadingHTTPServer` - so it needs no web
framework and no build step.

```powershell
python -m server.app --port 8610        # a fixed port
python -m server.app --port 0            # pick a free one
```

The server **binds to the loopback interface only** (`127.0.0.1`).  The
terminal is a local application and nothing about it needs to be reachable
from the network, so it is never exposed to one.  The server is threaded,
because building the printable terminal takes a few seconds and must not
freeze the screen that asked for it.

`--host` exists for completeness, but the supported deployment is the
loopback interface.

The Streamlit dashboard is kept and is reachable on purpose:

```powershell
python desktop_app.py --streamlit
```

It is the older surface over the same engine, and it is the maintenance view
for comparing the two.  The web terminal is what the desktop shortcut opens.

### Desktop application (no console, no browser tab)

`desktop_app.py` starts the terminal's web server headless and opens it in a
native WebView2 window (Edge runtime).  The desktop shortcut points at the
launcher, which performs the first-run setup and then starts the app:

```powershell
# refresh the shortcut (icon and arguments included)
python scripts\create_shortcut.py
```

The shortcut targets `launch_dashboard.cmd` with **no arguments**.  The
launcher forwards only real switches (`--browser`, `--port`, `--no-server`) to
`desktop_app.py`; a stray path would be rejected by argparse and the app
would exit before a window ever appeared.  The shortcut opens the **web
terminal**; `launch_dashboard.cmd --streamlit` opens the older dashboard
instead.

Fallbacks are automatic: native window → Edge `--app` window → default
browser.  Use `launch_dashboard.cmd --browser` to force the browser.

Diagnostics are written to `data/desktop_app.log`.

**If the shortcut seems to do nothing.**  `pythonw.exe` has no console, so a
failure is invisible unless the app says so.  Any fatal error - an invalid
command line, a server that never starts, an unexpected exception - is now
shown in a Windows message box and written to the log.  Check the log first:

```powershell
Get-Content "D:\Economists Hub\data\desktop_app.log" -Tail 20
```

Opening the app a second time focuses the window that is already open rather
than starting a duplicate.

## 2. Local installation (Linux / macOS)

```bash
cd ~/Economist\ Hub
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env && $EDITOR .env
.venv/bin/python pipelines/sync_hub.py --mode all --offline
.venv/bin/python -m server.app --port 8610
```

Open <http://127.0.0.1:8610>.  The server binds to the loopback interface only,
on every platform.  The older Streamlit dashboard is still available with
`.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1`.

## 3. VPS deployment

```bash
sudo useradd --system --home /opt/economist-hub --shell /usr/sbin/nologin eh
sudo mkdir -p /opt/economist-hub && sudo chown -R eh:eh /opt/economist-hub
sudo -u eh git clone <your-repo> /opt/economist-hub
sudo -u eh python3 -m venv /opt/economist-hub/.venv
sudo -u eh /opt/economist-hub/.venv/bin/pip install -r /opt/economist-hub/requirements.txt
sudo -u eh cp /opt/economist-hub/.env.example /opt/economist-hub/.env
sudo -u eh chmod 600 /opt/economist-hub/.env      # contains the API key
sudo -u eh /opt/economist-hub/.venv/bin/python /opt/economist-hub/pipelines/sync_hub.py --mode all --offline
```

### systemd units

```ini
# /etc/systemd/system/economist-sync.service
[Unit]
Description=Economist Hub sync
After=network-online.target

[Service]
Type=oneshot
User=eh
WorkingDirectory=/opt/economist-hub
ExecStart=/opt/economist-hub/.venv/bin/python pipelines/sync_hub.py --mode all
```

```ini
# /etc/systemd/system/economist-hub-terminal.service
[Unit]
Description=Economist Hub web terminal
After=network-online.target

[Service]
User=eh
WorkingDirectory=/opt/economist-hub
Environment=EH_FORCE_BROWSER=1
ExecStart=/opt/economist-hub/.venv/bin/python -m server.app --port 8610
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
```

The unit starts the hub's own server, which binds to `127.0.0.1` by default.
Put nginx in front of it if the terminal is to be reachable from outside the
host - the terminal itself never binds to a public interface.

```bash
sudo systemctl enable --now economist-sync.service economist-hub-terminal.service
sudo crontab -u eh crontab.example      # fast calendar poller + daily macro sync
```

Reverse proxy with nginx (optional):

```nginx
location / {
    proxy_pass http://127.0.0.1:8610;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

### Concurrency safety

The SQLite database runs in WAL mode, so a background sync and a terminal
reader never block each other.  Sync processes are serialised by the
`economist-hub-sync` concurrency group in GitHub Actions and by `flock` in the
crontab on Linux:

```cron
* 13-21 * * * flock -n /tmp/economist-hub.lock /opt/economist-hub/.venv/bin/python pipelines/sync_hub.py --mode calendar
```

## 4. Database initialisation and migrations

```python
from db.database import Database
from db.migrations import apply_migrations

db = Database("data/economist_hub.db")
db.init_schema()          # base schema (idempotent, CREATE TABLE IF NOT EXISTS)
apply_migrations(db)       # versioned .sql migrations in db/migrations/, tracked in schema_meta
```

Migrations are applied in filename order and recorded in `schema_meta`, so
running them twice is safe.

## 5. Backups

```bash
# full project backup (source, fixtures, database) with a manifest and checksums
.venv/bin/python scripts/backup_project.py
# -> backups/Economist_Hub_BACKUP_YYYY-MM-DD_HHMM/

# database-only snapshot
sqlite3 data/economist_hub.db ".backup 'backups/economist_hub_$(date +%F).db'"
```

The manifest lists every file with a SHA-256 for the key artefacts, so a
restore can be verified.  `scripts/scrub_secrets.py --target <dir>` removes any
live credential from a backup before it is copied off the machine.

Recommended cron:

```cron
0 3 * * * cd /opt/economist-hub && .venv/bin/python scripts/backup_project.py >> /var/log/economist-hub/backup.log 2>&1
```

## 6. Recovery

| Situation | Recovery |
|---|---|
| Database corrupted | Restore the newest `backups/Economist_Hub_BACKUP_*` copy of `data/economist_hub.db`, then re-run `--mode macro --full-history` to rebuild the series history |
| Interrupted sync (process killed) | SQLite transactions are atomic per batch; re-run the same mode - the upserts are idempotent, so no duplicates are created |
| Wrong or broken release data | Delete the affected `calendar_events` rows (they are keyed by a stable `event_id`), then re-run `--mode calendar` |
| Stale market quotes | `--mode market` refreshes the quotes; the terminal shows the age of every feed |
| Application will not start | Check `data/desktop_app.log`; run `python -m server.app --port 8610` directly to see the traceback |
| API key rotated | Update `.env` (or the CI secret) and re-run the sync - nothing else changes |
| Schema changed | `apply_migrations(db)` before starting the terminal |

## 7. Health checks

```bash
# database reachable and populated
.venv/bin/python scripts/inspect_state.py

# connector reachability
.venv/bin/python scripts/verify_series.py        # every tracked id still resolves
.venv/bin/python -c "import requests; print(requests.get('https://nfs.faireconomy.media/ff_calendar_thisweek.json', timeout=10).status_code)"

# end-to-end offline smoke test
.venv/bin/python pipelines/sync_hub.py --mode all --offline
```

The terminal's **Data Health** view shows the same information at runtime:
per-series status, staleness in days, missing series, revised series,
duplicate calendar events, the last sync run and every webhook delivery.

## 8. Graceful shutdown and restart recovery

* `desktop_app.py` terminates the terminal server when its window closes, and
  the whole process tree with it.
* The systemd unit uses `Restart=always` with a 15-second backoff.
* The GitHub Actions workflow uses `concurrency` with
  `cancel-in-progress: false`, so two syncs never write the database at the
  same time and a run is never cancelled halfway through a write.
* Every run is recorded in `sync_runs` with its status, counters and details,
  so an interrupted run is visible in the terminal.

## 9. Logging

Structured events are written to the `system_events` table (component,
operation, status, message, duration, retry count) and surfaced in the
dashboard.  Connectors retry with exponential backoff and never raise into
the application: a failed upstream degrades that one connector only.

---

## 10. The session briefs

The USD condition brief that goes to the Discord webhook an hour before the
Tokyo and the New York session opens has to be *scheduled*, and the schedule
must survive a daylight-saving change.  Both requirements are met by
computing the times from the IANA zones inside the hub and letting a timer
poll: the brief itself decides whether it is due.

### 10.1 Windows Task Scheduler

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_session_alerts_task.ps1
```

Two tasks are registered - `EconomistHub-SessionBrief-Tokyo` and
`EconomistHub-SessionBrief-NewYork` - each running every five minutes
through `scripts\run_session_brief.cmd`, which appends to
`data\session_alerts.log`.

A run that finds no session due records `not-due` and exits cleanly; that is
the normal state between briefs, not a failure.  The task result is visible
from Task Scheduler, and the run's own output is in the log:

```powershell
Get-ScheduledTaskInfo -TaskName 'EconomistHub-SessionBrief-NewYork' |
    Select-Object LastRunTime, LastTaskResult
Get-Content 'D:\Economists Hub\data\session_alerts.log' -Tail 20
```

Remove the tasks again with `-Remove`.

### 10.2 VPS

```cron
*/5 * * * * cd $HUB && $PY -m pipelines.session_alerts --session tokyo >> $LOGDIR/session_tokyo.log 2>&1
*/5 * * * * cd $HUB && $PY -m pipelines.session_alerts --session newyork >> $LOGDIR/session_newyork.log 2>&1
```

On a small VPS the cheaper way to run them is one long-lived process under
systemd, which wakes exactly when a brief is due instead of starting Python
every five minutes:

```ini
# /etc/systemd/system/economist-hub-sessions.service
[Unit]
Description=Economist Hub session briefs
After=network-online.target

[Service]
User=eh
WorkingDirectory=/opt/economist-hub
ExecStart=/opt/economist-hub/.venv/bin/python -m pipelines.session_alerts --watch
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
```

### 10.3 Timezones

`zoneinfo` reads the IANA database.  On Windows that database is not part of
the operating system, so `tzdata` is declared in `requirements.txt` for
Windows and must be installed in the virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install tzdata
```

Without it the hub falls back to UTC and the brief times are wrong - which
`python -m pipelines.session_alerts --times` will show immediately.

Full reference: [`session-alerts.md`](session-alerts.md).

---

## 11. The economic bot

The bot posts live USD economic scenario updates to Discord. It reads the
economy with the platform's own engine, so it needs nothing of its own beyond
the webhook and a schedule.

### 11.1 The webhook

The bot prefers `DISCORD_WEBHOOK_URL` and falls back to `WEBHOOK_URL`:

```ini
# .env  (git-ignored - never commit this file)
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/<id>/<token>
```

`.env.example` carries only a placeholder. The URL is never written to a
tracked file — not in the source, not in the documentation, not in the git
history. Because a Discord webhook URL is a credential, rotate it in the
Discord channel settings and put the new one in `.env`.

### 11.2 Windows Task Scheduler

The bot is safe on a timer: the deduplication decides whether an alert is
warranted, not the schedule, so a run that finds nothing new sends nothing.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1
```

One task is registered — `EconomistHub-EconBot` — running every five minutes
through `scripts\run_econ_bot.cmd`, which appends to `data\econ_bot.log`.

```powershell
Get-ScheduledTaskInfo -TaskName 'EconomistHub-EconBot' |
    Select-Object LastRunTime, LastTaskResult
Get-Content 'D:\Economists Hub\data\econ_bot.log' -Tail 20
```

Remove it again with `-Remove`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1 -Remove
```

### 11.3 VPS / cron

```cron
*/5 * * * * cd $HUB && $PY -m pipelines.econ_bot --once >> $LOGDIR/econ_bot.log 2>&1
```

On a small VPS the cheaper way to run it is one long-lived process under
systemd, which polls on its own cadence instead of starting Python every five
minutes:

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

The watcher's default poll interval is **300 seconds**; `--interval` changes
it and `--iterations 0` means "never stop".

### 11.4 The release-alert poller

The alert that fires when a **High-impact release publishes a new actual** is
sent by the calendar sync, so it needs a poller of its own:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1
```

`EconomistHub-CalendarPoll` polls the release calendar every five minutes;
the run log is `data\calendar_poll.log`. Remove it with `-Remove` once the
always-on host (§12) posts the same channel, or the same print would arrive
twice.

### 11.5 The daily market history

The annual regime panel needs the daily dollar and gold history. It is
backfilled once and then refreshed in a trailing window:

```bash
.venv/bin/python pipelines/sync_hub.py --mode history --history-years 12
.venv/bin/python pipelines/sync_hub.py --mode history --history-since 2026-01-01
```

`--mode history` is deliberately **not** part of `--mode all`: a routine run
must not pull twelve years of history every time. The bot refreshes the
trailing thirty days on each cycle instead.

Full reference: [`economic-bot.md`](economic-bot.md).

---

## 12. The always-on host

Everything in §10 and §11 runs on the machine it was registered on. A laptop
that is closed is a host that is not there: the session briefs, the scenario
updates and the release alerts all stop with it.

**GitHub Actions** is the runner that never sleeps.
`.github/workflows/discord_bot.yml` polls every five minutes, reads the
economy with the platform's own engine and posts the scenario updates and the
session briefs - whether or not anybody's laptop is awake.

### 12.1 What it needs

Three repository secrets, and a remote:

| Secret | Value |
|---|---|
| `FRED_API_KEY` | the FRED key |
| `WEBHOOK_URL` | the Discord webhook - the release alerts |
| `DISCORD_WEBHOOK_URL` | the Discord webhook - the scenario updates and the briefs |

The store on the runner seeds itself: when the database holds fewer than a
thousand observations the workflow pulls the macro history and the daily
market history once, and every later run reuses the cached store.

### 12.2 The double-post rule

The guard that stops a repeat lives in **each runner's own database**. Two
runners polling the same calendar post the same print twice, so once the
cloud host is live the local poller comes off:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1 -Remove
```

### 12.3 The minutes

A public repository has unlimited free minutes on GitHub's own runners, so a
five-minute cadence is free. A **private** repository has 2 000 a month, and
a five-minute cadence needs about 8 600 - so a private repository has to slow
the cron down to roughly an hour, which is no longer real time for the
briefs. If a private repository is what you want, a small VPS at $4-6 a month
(§11) is the honest answer.

### 12.4 The textbooks

The two reference textbooks (41 MB) are tracked, and they are somebody else's
copyrighted material: a **public** repository would publish them. One
command prepares the public copy - the books stay on this machine, the
copyright-safe index (titles, chapters, printed page numbers) stays in the
repository:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\prepare_github_publish.ps1
```

Full reference: [`github-actions-24x7.md`](github-actions-24x7.md).
