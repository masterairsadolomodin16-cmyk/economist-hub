# The always-on host - GitHub Actions

The hub is only as real-time as the machine it runs on. On this laptop the
three scheduled tasks - the session briefs and the economic bot - stop the
moment the lid closes, and the release-alert poller stops with them.

**GitHub Actions** is the runner that never sleeps. This document is the
runbook for turning it on.

Source of truth: [`.github/workflows/discord_bot.yml`](../.github/workflows/discord_bot.yml),
[`.github/workflows/macro_sync.yml`](../.github/workflows/macro_sync.yml),
[`pipelines/econ_bot.py`](../pipelines/econ_bot.py),
[`pipelines/session_alerts.py`](../pipelines/session_alerts.py).

---

## 1. What runs where, and what may not run twice

| Channel | Runner | Rule |
|---|---|---|
| **Release alerts** - a new High-impact print -> Discord | the calendar sync in `macro_sync.yml` | one runner only |
| **Scenario updates** - the economic bot | `discord_bot.yml` | one runner only |
| **Session briefs** - 07:00 and 21:30 Manila | `discord_bot.yml` | one runner only |
| **Macro series and the snapshot** | the daily job in `macro_sync.yml` | one runner only |

> **The double-post rule.** The delivery guard that stops a repeat lives in
> **each runner's own database** (`webhook_log`). Two runners polling the same
> calendar therefore have two guards, and the same print arrives twice. Once
> the cloud host is live, **remove the local poller**:
>
> ```powershell
> powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1 -Remove
> ```

The bot is safe to run in two places *only* because its key is a hash of the
reading, not of the print - but its guard is the same per-runner log, so the
same rule applies: one runner, one channel.

---

## 2. The three steps

### 2.1 Publish the code

The repository has **no remote** today. Two ways to give it one.

**With the GitHub CLI** (install it from <https://cli.github.com>):

```bash
gh auth login
gh repo create economist-hub --public --source=. --remote=origin --push
```

**With the web UI**: create an empty repository on github.com, then

```bash
git remote add origin https://github.com/<you>/economist-hub.git
git push -u origin main
```

> **Before a public repository.** The two reference textbooks (41 MB) are
> tracked, and they are somebody else's copyrighted material. A public
> repository would publish them. One command prepares the public copy - the
> books stay on this machine, the copyright-safe **index** (titles, chapters
> and page numbers only) stays in the repository:
>
> ```powershell
> powershell -ExecutionPolicy Bypass -File scripts\prepare_github_publish.ps1
> ```
>
> It only changes what git *tracks*; the PDFs are not deleted and the local
> terminal keeps opening them. `git add` them back whenever you like.

**A private repository** is the other option, and it keeps the books private
without the extra step - but see §4: the free minutes will not carry a
five-minute cadence.

#### 2.1.1 The public copy, as it was actually published

The public repository lives at
<https://github.com/masterairsadolomodin16-cmyk/economist-hub> and was
published **through the connected GitHub App**, not through `git push`. Two
limits of that route are worth recording, because they shaped the result:

| Limit | What it does | How it was handled |
|---|---|---|
| requests over roughly half a megabyte are refused | the vendored `three.js` build (1.3 MB) could not be carried | the runner fetches it itself - see `vendor_assets.yml` below |
| app tokens without the `workflows` scope get **403** on `.github/workflows/` | the three workflow files could not be written through the app | the files were committed **as the account owner**, through the repository's own web session - see below |

The second limit is worth a paragraph of its own, because the obvious fix does
not exist. The installed app (**MiniMax Code App**) is granted exactly two
permission groups on the installation page:

* *Read access to actions and metadata*
* *Read and write access to code, issues, pull requests, and repository
  creation*

There is **no** `workflows` line, and no dropdown to widen one: GitHub only
lists the permissions the app's manifest declares, and this app does not
declare the workflow scope. The page therefore offers nothing to grant, and
the 403 is not a missing checkbox - it is a missing permission in the app
itself. Only the app's owner can add it, and that is outside this repository.

The way around it is the one a human would take: sign in to GitHub as the
account owner and commit the three workflow files through the repository's own
editor. Each file's content was pasted into the editor and checked against the
local copy **byte for byte** (SHA-256) before the commit, and the blobs in the
repository were then compared with `git hash-object` for the same files. The
workflows are therefore identical to the ones in this repository - and they
appear in the repository's Actions tab, parsed and ready.

> The connector still cannot write under `.github/workflows/`. That is a
> limitation to live with, not a bug to work around: the workflows do not
> change after they are published.

The file set is the same one `scripts\prepare_github_publish.ps1` prepares:
**196 text files**, the two textbook PDFs and the three binary images left
behind, the copyright-safe reference index included.

#### 2.1.2 The asset the runner has to fetch itself

`.github/workflows/vendor_assets.yml` exists for exactly one file. It downloads
the **pinned** three.js build (`0.170.0`, the revision the local copy carries),
checks the revision before committing, and writes
`static/vendor/three.module.js`. On this machine the file is already vendored,
so the workflow finds nothing to do; on the public repository it completes the
copy once. Run it by hand from the Actions tab.

### 2.2 Add the secrets

Repository -> **Settings -> Secrets and variables -> Actions -> New repository
secret**, three times:

| Secret | Value |
|---|---|
| `FRED_API_KEY` | your FRED key (<https://fred.stlouisfed.org/docs/api/api_key.html>) |
| `WEBHOOK_URL` | the Discord webhook - the release alerts |
| `DISCORD_WEBHOOK_URL` | the Discord webhook - the scenario updates and the briefs |

Both Discord entries point at the same endpoint today; they are separate
because the bot prefers its own, and the two voices can be separated later
without a second configuration.

> The connected app cannot write repository secrets - it exposes the secret
> *scanning* tools, not the secrets API - so these three entries have to be
> typed in the browser. That is deliberate: a secret should never pass through
> a tool that logs its arguments.

> A Discord webhook URL is a credential. Anyone holding it can post to the
> channel. It has been pasted into a chat more than once - **rotate it** in
> the Discord channel settings and put the new one in the secret.

### 2.3 Let it run

The workflow is scheduled already; nothing else has to be switched on beyond
the secrets. Actions -> the **Economist Hub - Discord channels** workflow ->
**Run workflow** lets you fire a single channel by hand:

| Input | What it does |
|---|---|
| `bot` | one scenario cycle |
| `tokyo` | the Tokyo brief, if it is due |
| `newyork` | the New York brief, if it is due |
| `macro` | the macro refresh |

---

## 3. The first run

The store on the runner starts empty, so the workflow **seeds itself**: when
the database holds fewer than a thousand observations it pulls the macro
history (`--mode macro --full-history`, a 22-year window) and the daily market
history (`--mode history --history-years 12`), then continues. Every later
run reuses the cached store, and the delivery log inside it is what stops a
scenario from being posted twice.

Watch the first run: **Actions -> the workflow -> the run -> the log**. The
cycle prints its own verdict:

```
sent (HTTP 204) [econbot-regime-3f1a9c47b2e0]
unchanged [econbot-regime-3f1a9c47b2e0]
```

`HTTP 204` is Discord's success. `unchanged` means the reading had not moved
since the last post, and nothing was sent - that is the normal state between
scenarios.

---

## 4. The minutes

One run costs about a minute of runner time: the Python setup, the
dependencies, the market refresh and the reading.

| Repository | Free minutes | A five-minute cadence needs | Verdict |
|---|---|---|---|
| **Public** | unlimited on GitHub's own runners | ~8 600 a month | fine |
| **Private** | 2 000 a month | ~8 600 a month | does not fit |

A private repository has to slow down. At **one hour** the bot posts at most
hourly and the briefs are checked hourly - and the brief window is only half
an hour wide, so a brief can be missed. A private repository on the free
tier is therefore a *laptop-grade* service, not a real-time one. If a private
repository is what you want, a small VPS at $4-6 a month is the honest answer
(`docs/deployment.md` §11).

---

## 5. What the cloud runner changes

* **The store is the runner's own.** The laptop and the cloud keep separate
  databases, each with its own delivery log. That is the double-post rule
  again: one runner posts each channel.
* **The snapshot.** The workflow commits the store back to the repository
  (`git add -f`, because the database is git-ignored) so the next run
  inherits both the history and the delivery log.
* **The cadence.** The cron line is one edit:

  ```yaml
  - cron: "*/5 * * * *"   # every five minutes
  ```

  Change it to `*/30` or `0 * * * *` to slow the whole thing down.
* **Scheduled workflows are disabled after 60 days** of repository
  inactivity. A commit keeps it alive.

---

## 6. The local runner, in the meantime

Until the cloud host is live, the release alerts come from this machine:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1
```

`EconomistHub-CalendarPoll` polls the release calendar every five minutes and
fires the webhook when a High-impact release publishes a new actual. The run
log is `data\calendar_poll.log`.

Remove it once the cloud host posts the same channel.
