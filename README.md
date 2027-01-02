# Economist Hub

<img src="static/icon.png" alt="Economist Hub" width="72" align="right" />

A **US Economic & USD Intelligence Terminal** — not a chart viewer. The first
screen is the **Decision Terminal**: it answers the question that matters in
under ten seconds — *what is the condition of the United States economy, and
what does it mean for the dollar?* — and it prints.

It is a **web application** — a JSON API over the analytics engine and a static
front end — served by the hub's own dependency-free HTTP server. It runs as a
**native desktop window** (no console, no browser tab), reads official FRED
macro history with revision tracking, watches the live release calendar with a
normalised surprise engine, and synthesises everything into an economic health
score, a condition classification, a cycle position, a ranked risk list, an
economic executive assessment and a four-pillar USD regime.

---

## The web terminal

```bash
python -m server.app --port 8610
```

Open <http://127.0.0.1:8610>. The server binds to the **loopback interface
only** — the terminal is a local application and nothing about it needs to be
reachable from the network. It has **no build step and no npm**: the front end
under `web/` is plain ES modules, and the charts in the browser are the
terminal's own Plotly figures, served from the installed `plotly` package.

The frame is a header with the live statistics and the build button, a left
rail, a scrolling evidence column and the instrument dock on the right.

### The nine views

| View | What it carries |
|---|---|
| **Decision Terminal** | The call and its basis: the decision strip, the dimension landscape, the executive assessment, the ranked risks and the printable document. |
| **Economic Condition** | The eight dimensions with their evidence, their citations and the framework each was judged against. |
| **USD Regime & Cross-Asset** | The four pillars, the scarcity effect, the attribution and the stored regime timeline. |
| **Annual Regime 2018–2026** | The year-by-year panel: the growth decomposition, the output gap, the regime of each year, what the fundamentals explained against what the market did, and the fitted transmission to the dollar and to gold with its sub-period divergence. |
| **XM Top 10 Scanner** | The broker's ten lowest-spread instruments, held live inside the terminal: the Manila clock, the session, the ranked setups, the filter tabs and the full scanner table. |
| **Release Calendar** | The releases that have landed against expectations, and the ones that are due. |
| **Historical Research** | The stored series and their history, over six horizons. |
| **Data Health** | The state of the stored evidence: per-series status, staleness and revisions, and the continuity record - what the hub delivered, what it missed and where the refreshes stopped. |
| **Reference Library** | The textbooks, the observe-compare-conclude discipline and every framework with its citations. |

The Decision Terminal is the first view, and the application opens on it.

### The dimension landscape

The Decision Terminal opens with the economy's own shape in three dimensions:
the eight dimensions across the depth of the scene, time along its width, and
the score as its height. The surface that joins them is the economy's profile,
each dimension carries a tube along its path, the newest reading stands in a
translucent "now" plane, and the scene orbits with the pointer. It is built
from the **recomputed history** — the same engine, applied to the data as it
stood on each date — so it carries the same series as the charts and the
printed document.

> A recomputed point is a **model estimate over stored observations**: the
> hub's own analytical framework applied to the data as it stood on that date.
> It is not an official history, it is not a revision of the data, and it is
> never written back over the stored observations. Every chart that carries it
> says so in its own subtitle. See
> [`docs/methodology.md`](docs/methodology.md) §9.

### The API

Every payload is assembled by the same analytics modules that build the
printed decision terminal, so the screen and the document cannot disagree.

| Route | What it answers |
|---|---|
| `/api/health` | Is the service alive. |
| `/api/summary` | The decision strip, the USD regime, the scarcity read, the narrative and the ranked risks - with the freshness of every source. |
| `/api/dimensions` | The eight dimensions with their evidence and their citations. |
| `/api/history?horizon=` | The recomputed health score and dimension series. |
| `/api/charts`, `/api/chart/<key>` | The research charts, as the terminal's own Plotly figures. |
| `/api/calendar` | The released and the upcoming releases. |
| `/api/data-health` | The state of the stored evidence. |
| `/api/continuity` | The continuity record: what the hub delivered, what it missed, and where the refreshes stopped. |
| `/api/annual-regime` | The 2018-2026 annual panel: every year classified, and the fitted transmission to the dollar and to gold. |
| `/api/reference` | The textbooks, the frameworks and the discipline. |
| `/api/decision/pdf` | The printable decision terminal, as a PDF download. |

Full description: [`docs/interface.md`](docs/interface.md).

### The Streamlit dashboard is kept

`app.py` is unchanged and is still a complete dashboard over the same engine.
It is no longer the primary surface; it is reached on purpose, for maintenance
and for comparison:

```bash
python desktop_app.py --streamlit
```

---

## The Decision Terminal

The whole output of the hub — the assessment, the evidence it rests on, the
charts, the USD regime, the **scarcity effect in the dollar**, the release
calendar, the data health and the analytical basis — in one **printable,
downloadable A4 PDF**.

* The **table of contents is clickable** in the printed document.
* The charts in the PDF are the terminal's **own Plotly figures**, re-inked for
  paper — never a redrawn version of them. The two history charts carry the
  **recomputed series**, so the document and the screen show the same history.
* A strong dollar is not, by itself, a vote on the US economy. The scarcity
  read says **what is carrying it**: scarcity or fundamentals, and the
  attribution travels with the regime call so the two can never be quoted
  apart.

In the web terminal the document is built on demand and downloaded through the
browser. It can also be built without the app:

```bash
.venv\Scripts\python.exe scripts\build_decision_report.py    # -> data/decision_terminal.pdf
```

Full description: [`docs/decision-terminal.md`](docs/decision-terminal.md).

---

## The first screen

```
┌──────────────────────────────────────────────────────────────────────┐
│  UNITED STATES · MACROECONOMIC INTELLIGENCE TERMINAL                │
│  ┌────────────────────┐  ┌─────────────────────┐  ┌──────────────┐  │
│  │ ECONOMIC HEALTH    │  │ Overall condition    │  │ INSTRUMENT   │  │
│  │      67 /100       │  │ Economic direction  │  │    DOCK      │  │
│  │ ████████░░ Healthy │  │ Economic cycle      │  │              │  │
│  │ confidence 90 %    │  │ Inflation           │  │   (3D)       │  │
│  └────────────────────┘  │ Labor market        │  │              │  │
│  ┌────────────────────┐  │ Consumer conditions │  │  ▮ pause     │  │
│  │ USD REGIME SCORE   │  │ Business conditions │  │  calm normal │  │
│  │     +36 /100      │  │ Monetary policy     │  │  energetic   │  │
│  │ Moderately Bullish │  │ Recession risk      │  └──────────────┘  │
│  └────────────────────┘  │ USD fundamental bias│                    │
│                          └─────────────────────┘                    │
└──────────────────────────────────────────────────────────────────────┘
```

Beside the numbers stands the **instrument**: the terminal's own reading drawn
as an object rather than a portrait.  A dark glass orb with an emissive core
carries the condition, a sixty-tick dial below it carries the health score, a
bead travelling a ring carries the momentum, and a wave leaves the orb whenever
the assessment changes.  Nothing in it invents a number - every moving part is
a reading already on the screen - and its stage carries its own play/pause,
motion-intensity and compact-dock controls.  See
[docs/interface.md](docs/interface.md).

Below it: the ten-section executive assessment, eight scorecards, *what is
improving* / *what is deteriorating*, the ranked risk table, the USD
implication with its supporting and contradictory evidence, and interactive
Plotly research charts.

> The values above are an illustration of the layout. The real numbers are
> always computed from stored observations and always carry their observation
> date.

---

## Quick start

### One click (Windows)

The **Economist Hub** desktop shortcut runs `launch_dashboard.cmd`, which
launches `desktop_app.py`. It starts the terminal's web server headless on a
free port and opens a **native WebView2 window** titled *Economist Hub*. There
is no console window and no browser tab. Closing the window stops the server.

The app is **single-instance**: launching it twice focuses the existing window
rather than starting a second server.

### Manual

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# Seed the database from the bundled fixtures and start the terminal
python pipelines/sync_hub.py --mode all --offline
python -m server.app --port 8610
```

Open <http://127.0.0.1:8610>.

The older Streamlit dashboard is still there and is opened with
`python desktop_app.py --streamlit`.

### Opening it from anywhere

The terminal is a live application: it reads its store on every request and
refreshes itself through the day.  A **snapshot** is the same terminal frozen
at one hour and served by nothing but a folder of files, so it can be opened
from any machine, any browser, any time:

```bash
python scripts/export_static.py      # bakes site/ from the store
```

The exporter assembles every payload with `server/api.py` — the same modules
the live server calls — so the snapshot cannot tell a different story.  The
front end reads the live API when it is there and falls back to the baked
copy when it is not, and the moment it does it **says so**: the `LIVE`
indicator reads `snapshot` and a notice along the foot of the frame names the
hour the snapshot was taken.  See
[docs/static-snapshot.md](docs/static-snapshot.md).

**No API key is needed to start** the platform: every layer ships with JSON
fixtures. The bundled fixtures cover **43 of the 48 tracked FRED series** - the
five without one (`GDP`, `FYFSGDA188S`, `GPDIC1`, `PAYEMS`,
`RKNANPUSA666NRUG`) need a key. Without a key the hub runs on the fixture
subset and says so: every fixture-sourced row carries the `fred-fixture`
label and is tiered `simulated`, never `official`, and the freshness panel
reports how many rows of each source are observed and how many are fallback.
The market layer (`yahoo-fixture`) and the calendar layer
(`forexfactory-fixture`, `investing-fixture`) label their fallbacks the same
way.

---

## Connecting the live sources

```bash
cp .env.example .env      # Windows: Copy-Item .env.example .env
# put your FRED key in .env -> FRED_API_KEY=...
python pipelines/sync_hub.py --mode all
```

> **Rotate the FRED key before publishing this repository.** A key that was
> committed in an earlier revision has been treated as compromised: it has been
> removed from the source, from the documentation, from the git history and
> from the backup snapshot. `.env` is git-ignored and `.env.example` contains
> placeholders only.

---

## What the platform does

### 1. The Economic Condition Command Center

`analytics/economic_condition.py` is the centre of the terminal. It evaluates
**eight dimensions** — growth, labour, inflation, consumer, business,
monetary & financial, fiscal & external trade, financial stability — and
produces:

* an **Economic Health Score** (0–100) with seven bands;
* an **eight-level condition classification** (VERY STRONG … RECOVERY);
* a **four-level direction** (IMPROVING / STABLE / DETERIORATING / MIXED);
* a **seven-level cycle position** (Early Expansion … Recovery);
* a **multi-indicator recession risk** (LOW / MODERATE / ELEVATED / HIGH, or
  `DATA LIMITED` when there is not enough evidence);
* the dimensions that are **improving** and **deteriorating**, with the
  supporting numbers;
* a **ranked risk list**, each risk traceable to its indicators;
* the **USD fundamental implication** with per-dimension contributions;
* a ten-section **Economic Executive Assessment** generated by a deterministic
  local engine from the computed objects.

**Level and direction are separate.** A strong economy that is slowing is
reported as `STRONG` with the direction `DETERIORATING`, not as weakness.

Full methodology: [`docs/methodology.md`](docs/methodology.md).

### 2. The USD regime engine

`analytics/usd_regime.py` scores four pillars — growth, inflation, labour,
liquidity & FX — on a −100…+100 regime scale (with the legacy 0–100 scale
retained for compatibility, `regime_score = 2 × (score − 50)` exactly).

It publishes the composite score, the four pillar scores, the confidence, the
data coverage, an **insufficient-data warning** when coverage falls below
50 %, the **historical regime** and any **regime transitions**.

Full methodology: [`docs/regime-scoring.md`](docs/regime-scoring.md).

### 3. The advanced surprise engine

`connectors/calendar/surprise.py` computes the raw surprise, the
**z-normalised surprise** against the indicator's own history, the absolute
and percentage surprise, the **historical percentile**, the **magnitude**, the
**direction**, the **confidence** and a plain-language **reasoning** sentence.

Indicator polarity is configurable at runtime (`set_polarity_overrides`), so a
higher CPI can be re-mapped from hawkish to dovish without touching the code.
A higher number is never assumed to be good for the dollar.

### 4. Cross-asset intelligence

`analytics/cross_asset.py` tracks DXY, EUR/USD, USD/JPY, GBP/USD, gold and the
2Y/10Y yields, and reports eight relationships including
**macro-fundamental-versus-price divergence** — the case where the
fundamentals and the market are telling opposite stories. Missing feeds are
named with their last available observation rather than silently substituted.

### 5. Real-time event intelligence and alerting

When a High-impact USD release publishes a new `actual`, the hub posts a JSON
payload to n8n, Telegram, Pushover, Discord or any custom endpoint:

```json
{
  "event": "Core CPI m/m",
  "currency": "USD",
  "impact": "High",
  "release_time_utc": "2026-12-10T13:30:00Z",
  "actual": 0.4, "forecast": 0.3, "previous": 0.2,
  "surprise": 0.1, "surprise_pct": 33.33,
  "bias": "bullish_usd",
  "title": "Core CPI m/m | Actual +0.40 | Forecast +0.30 | Previous +0.20 | Surprise +0.10 | USD bias: bullish_usd",
  "timestamp": "2026-12-10T13:30:05Z"
}
```

Duplicate alerts are prevented by a persistent event id plus a delivery log:
the same release can never notify twice.

**Discord** is detected by its host and path and is posted in the shape its
webhook API expects — one short `content` line and one embed carrying the
numbers. The embed colour follows the dollar bias: green for a USD-positive
surprise, red for a USD-negative one, amber when there is no directional
surprise. The generic, Telegram and Pushover channels are unchanged.

### 5a. Session briefs — the USD condition note before a session

Twice a day, an hour before the **Tokyo** session opens the Asia day and an
hour before the **New York** session opens the US day, the hub sends a short
note to the same webhook:

- **The condition of the dollar** — health score and band, condition,
  direction, cycle, recession risk, USD regime and score, USD bias, and the
  scarcity read.
- **Where the dollar stands** — the dollar index, the majors, gold and the
  two ends of the curve.
- **What could move it** — the day's releases, each with the direction the
  hub's own polarity rules give, and what has already landed.

The times come from the IANA timezones, so a daylight-saving change cannot
shift them. A release's direction is a *reaction function* — how the dollar
tends to react to that print — not a forecast of price, and the brief says so
every time. A brief is never sent twice for the same session.

```bash
python -m pipelines.session_alerts --times          # when the next briefs are due
python -m pipelines.session_alerts --session newyork --dry-run
python -m pipelines.session_alerts --watch           # stay running, send as they fall due
```

Full reference: [`docs/session-alerts.md`](docs/session-alerts.md).

### 5b. The annual regime panel, 2018–2026

`analytics/annual_regime.py` reads the stored history year by year and answers
the question the live screen cannot: **when and why did US economic momentum
or the dollar's support weaken?** It builds a nine-year panel from the stored
FRED history and the stored daily market history (6,035 daily closes from 2015):

* a **growth decomposition** in the Solow / BGP form — output, capital,
  labour and the TFP residual, with the published Penn World Table capital
  stock to 2023 and the perpetual-inventory method (δ = 0.05) thereafter,
  validated against the published series;
* a **reference rate of expansion** — a 20-year log-linear trend of real GDP —
  against which the output gap is measured;
* an **eight-rule decision matrix** that classifies each year (expansion,
  overheating, price pressure, supply shock, weakening with rising prices,
  weakening with falling prices, weakening at trend, at trend) and appends the
  policy state;
* the **four-pillar USD fundamentals** and the **gold fundamentals**, scored
  from the same panel;
* a **fitted transmission model** — weekly OLS of the dollar and of gold on
  the real 10-year yield, the NFCI and the breakeven inflation rate, with
  four sub-periods fitted separately so the divergence between them is
  visible, and a per-year split of what the macro drivers explain and what
  is residual.

The headline finding: the **gold–dollar channel holds in every sub-period**
(t = −7.80, −3.75, −4.09, −3.97) while the **real-rate channel has died**
(t = −4.99, −5.84, −2.99, **−0.38** from 2018–19 to 2024–26) and gold's
explanatory power has collapsed (R² 0.53 → 0.54 → 0.30 → **0.10**). The
dollar's own real-rate channel has faded with it (t +3.74 → +1.38). Gold is
no longer primarily a real-rate asset; it is the other side of the dollar.

```bash
python scripts/annual_regime_report.py            # the tables
python scripts/annual_regime_report.py --markdown # the whole section
```

Full reference: [`docs/annual-regime-2018-2026.md`](docs/annual-regime-2018-2026.md).

### 5c. The economic bot — live scenario updates to Discord

`pipelines/econ_bot.py` is the platform's voice on Discord. Every cycle it
re-reads the economy with the platform's own engine and posts a short
scenario update — the current regime, the key driver, the USD and gold bias,
the risk caveats — **only when the reading actually changes**.

```bash
python -m pipelines.econ_bot --dry-run   # print the alert, send nothing
python -m pipelines.econ_bot --once      # one cycle
python -m pipelines.econ_bot --watch     # keep polling, every 300 s
```

The deduplication key is a hash of the reading's **discrete** parts — the
regime label, the health band, the direction, the year's class, the two
biases, and the two transmission estimates bucketed into five-point bands — so
a price tick cannot spam the channel while a reclassification always does.
The delivery is retried three times with a backoff, and the webhook is read
from `DISCORD_WEBHOOK_URL` in `.env` (falling back to `WEBHOOK_URL`), never
from a tracked file.

Full reference: [`docs/economic-bot.md`](docs/economic-bot.md).

### 5d. The catch-up digest — what the hub missed while it was away

A reader who gets a brief every session does not need to be told what happened
while the host was off. A reader who **missed** a brief does. The **catch-up
digest** is that message: when the bot's cycle finds session slots that came
due, were never delivered and have not been reported, it posts one short note
before the scenario update.

It names the briefs that were missed with their due times in each session's own
timezone, the longest refresh gap that overlaps the missed window, and the age
of every source. It is read from the delivery log and the refresh record — never
estimated — and the closing line is derived rather than asserted: the readings
are called current only when every source was refreshed within the hour.

The delivery key is `catchup-<newest missed slot due_at>`, so the same outage is
never reported twice and a later outage is reported on its own. It rides the
bot's existing cycle: no new scheduled task, no second dispatcher, and it goes
out even when the scenario has not changed — which is the case that matters
most.

```bash
python -m pipelines.econ_bot --dry-run   # prints the digest under the scenario
```

Full reference: [`docs/catch-up.md`](docs/catch-up.md).

### 6. Data health & observability

`analytics/data_quality.py` reports each series with its provenance tier
(`official`, `preliminary`, `revised`, `market`, `forecast`, `calculated`,
`simulated`), its staleness, its latest and previous observation and its
revision count. A **series** is `HEALTHY` when its staleness is at or below the
threshold for its frequency, `DELAYED` when it is above the threshold but at
or below twice it, and `STALE` beyond that; `MISSING` when it has no
observation at all. The **hub** is `HEALTHY`, `DEGRADED` (a missing, a
behind-schedule series or a duplicate calendar release) or `DISCONNECTED`
(nothing stored at all).

Full reference: [`docs/system-health.md`](docs/system-health.md).

### 6a. The continuity record

A hub that only knows what it knows because it was awake to learn it has to
say so. The **continuity record** says what the platform delivered and what it
could not, and it is **read from the delivery log and the refresh record
rather than estimated**:

* a session slot is **delivered** when the delivery log holds its key, and
  **missed** when the log does not and the slot's window has closed;
* a **refresh gap** is a period between two finished runs of the same mode that
  is longer than the cadence can explain - in practice, a host that was
  switched off;
* a run that **started and never finished** says the host died mid-pull, not
  that the data is stale;
* the **verdict** is `continuous` when nothing was missed and no gap opened,
  and `interrupted` otherwise.

It is served by `/api/continuity` and rides along in `/api/data-health`, and
it appears in the **Data Health** view - the coverage tile, the per-session
table and the *where the refreshes stopped* table.

The record has a voice: when the bot's cycle finds session slots that were
never delivered, the **catch-up digest** tells the reader which briefs were
missed and why. See §5d.

Full reference: [`docs/continuity.md`](docs/continuity.md).

### 7. The interface

The terminal is designed as an instrument, not as a page of widgets.

* **A web application** - a JSON API over the analytics engine and a static
  front end, with no build step.  Every payload is assembled by the same
  modules that build the printed document, so the screen and the paper cannot
  tell different stories.
* **The instrument dock** - the terminal's reading drawn as an object: a dark
  glass orb with an emissive core for the condition, a sixty-tick dial for the
  health score, a bead travelling a ring for the momentum, and a wave on every
  assessment change.  The stage carries its own play/pause, motion-intensity and
  compact-dock controls, so it never covers a chart or a table.
* **The dimension landscape** - the eight dimensions across the depth of a
  three.js scene, time along its width, the score as its height.  The surface
  is the economy's own shape, and the scene orbits with the pointer.
* **Chart bands** - every figure puts the title, the subtitle, the legend and
  the axis labels in their own band, so nothing ever overlaps.  A time horizon
  is applied to the *data*, so the axes, the annotations and the tooltips
  always describe exactly what is on screen.
* **One formatting vocabulary** - numbers, dates, deltas, status badges and
  tables are written the same way in the KPI cards, the release calendar, the
  research views and the data-health view.  A missing value renders as an em
  dash, never as a zero.
* **No raw Markdown** - the executive assessment is rendered as structured
  sections with real headings and real emphasis.

Full reference: [`docs/interface.md`](docs/interface.md).

### 7a. The XM Top 10 scanner

A **second application** in the same repository, under `xm_scanner/`.  Where
the hub reads the macro world, this one watches the instruments a retail
trader actually places trades on.

XM lists **1,666 symbols**.  The scanner keeps the **ten** where the spread
is tight enough to trade and the liquidity is deep enough to get out of -
gold, US Tech 100, S&P 500, EUR/USD, USD/JPY, Nvidia, Apple, Microsoft,
Bitcoin and Ethereum - and scores each one for trend conviction:

* **The engine** - EMA 20/50/200, RSI(14), ATR(14) and the recent swing
  high and low, on the 1H and the Daily timeframe.
* **Five signals** - STRONG BULLISH, BULLISH, NEUTRAL / RANGING, BEARISH and
  STRONG BEARISH, with a fixed precedence that lives in one function.
* **A momentum score (0-100)** - four signed components, so *agreement*
  between the trend, the RSI and the move is what earns points.  A strong
  bear and a strong bull both score high: a strong bearish setup is a setup.
* **Manila time throughout** - the clock, the active session and the best
  trading window, computed from the real London and New York opens including
  each one's own daylight saving.
* **An optional MetaTrader 5 bridge** - on Windows, with XM's terminal open,
  the live bid, ask and real spread are read straight from the broker.  It is
  off by default and the scanner falls back to the public feed everywhere
  else.

It carries its own Tailwind stylesheet and its own fonts, so the page asks
nothing of a third party at run time, and it deploys free on Render or
Railway with the root directory set to `xm_scanner`.

**It is also a view in the terminal.**  The left rail carries *XM Top 10
Scanner* between the annual regime and the release calendar, and the scanner
is held live inside it: the Manila clock, the session, the ranked setups, the
filter tabs and the full table, with one scroll column rather than two.  The
terminal does not proxy the readings and does not touch the scanner's store -
it finds the scanner, checks that it is still answering, and points the view at
it.  Open the terminal on your own machine and the scanner is found there.

Full reference: [`xm_scanner/README.md`](xm_scanner/README.md) and
[`docs/xm-scanner.md`](docs/xm-scanner.md).

### 8. The reference library and the analytical basis

The terminal does not improvise its economics.  Two reference textbooks are
held in the repository as the cited source, and every reading is judged against
a framework distilled from them.

* **Acemoglu, *Introduction to Modern Economic Growth*** (2009) - growth
  accounting, the Solow model, institutions and the mechanics of long-run
  growth.
* **McConnell, Brue & Flynn, *Economics*** (21st edition) - the AD-AS model, the
  monetary transmission mechanism, fiscal policy and the financial system.

`reference/index/` holds a machine-readable table of contents for each book -
parts, chapters, sections and page numbers, in both the printed and the PDF
page system - so every citation opens the book at the right place.
`reference/frameworks/frameworks.json` holds the **29 frameworks** the terminal
judges with: the question each asks, the mechanism behind it, the rules it
applies, the series it needs, its reading across the past, present and future,
and the pages it comes from.

The discipline is **observe, compare, conclude**, and it is enforced in code:
a dimension with no stored observations is reported as *could not be assessed*
rather than given a neutral score, and every classification states the data it
rests on before the judgement that follows from it.

Full reference: [`docs/reference-library.md`](docs/reference-library.md).

### 9. The Decision Terminal and the scarcity read

`analytics/decision_report.py` builds the printable document and
`analytics/usd_scarcity.py` reads the scarcity leg of the dollar.

The dollar's price is set by two forces: what the United States economy is
doing, and how much dollar liquidity the world has to work with.  The scarcity
read measures the second and compares it with the first, so the terminal never
publishes "the dollar is strong" without saying **why**.

* Five drivers, each read against the right reference - the two standardised
  indices against their **published zero** (loose conditions are *not*
  scarcity), the real yield and the credit spread against their own trailing
  history, and M2 growth the other way round.
* The **price is confirmation, not cause**: the dollar index, the broad dollar,
  gold and the curve are kept out of the index, because the index explains the
  price.
* The verdict is *Scarcity-led*, *Fundamentals-led* or *Two-way*, and it is
  attached to the regime as an **attribution** rather than as an input to the
  score - the regime's liquidity pillar already carries the same four drivers.

Full reference: [`docs/decision-terminal.md`](docs/decision-terminal.md).

---

## Folder structure

```
Economist Hub/
├── app.py                      # The Streamlit dashboard (kept as a maintenance surface)
├── desktop_app.py              # Native desktop shell (WebView2 / Edge --app / browser)
├── launch_dashboard.cmd        # What the desktop shortcut runs
├── config.py                   # Central settings, loaded from .env
├── requirements.txt
├── pytest.ini                  # Test configuration
├── .env.example                # Documented configuration template (placeholders only)
├── crontab.example             # VPS scheduling examples
├── .github/workflows/
│   ├── macro_sync.yml          # Scheduled FRED + calendar sync + tests
│   ├── discord_bot.yml         # ★ The always-on runner: the bot and the briefs, every 5 minutes
│   └── vendor_assets.yml       # Keeps the vendored three.js / GSAP assets current
├── server/
│   ├── api.py                  # ★ The terminal's JSON API, assembled by the analytics engine
│   └── app.py                  # ★ The HTTP server: the front end and the API, on 127.0.0.1
├── xm_scanner/                 # ★ A second application: the XM Top 10 live scanner
│   ├── app.py                  # The FastAPI server and its endpoints
│   ├── scanner.py              # The engine: indicators, signals, momentum score, sessions
│   ├── mt5_bridge.py           # The optional MetaTrader 5 bridge (live bid/ask/spread)
│   ├── templates/index.html    # The terminal
│   ├── assets/tailwind.css     # The stylesheet source (compiled into static/)
│   ├── static/                 # The compiled stylesheet and the two web fonts
│   ├── data/xm_symbols.set     # XM's own symbol export, 1,666 names
│   ├── requirements.txt        # The cloud dependencies
│   ├── render.yaml             # The Render blueprint
│   └── Procfile                # The Railway/Render start command
├── web/                        # ★ The front end - no build step, ES modules, no npm
│   ├── index.html              # The shell: header, left rail, evidence column, dock
│   ├── css/terminal.css        # The frame and the shared vocabulary
│   └── js/
│       ├── api.js              # The API client and the toast
│       ├── app.js              # The nine views and the routing
│       ├── charts.js           # The terminal's Plotly figures, rendered in the browser
│       └── scene3d.js          # ★ The dimension landscape (three.js)
├── analytics/
│   ├── economic_condition.py   # ★ Economic Condition Command Center
│   ├── annual_regime.py        # ★ The 2018–2026 annual panel, the growth decomposition, the transmission model
│   ├── history.py              # ★ The recomputed history: the readings as of a past date
│   ├── session_brief.py        # ★ The session brief: the USD condition before a session
│   ├── frameworks.py           # ★ The reference library: observe, compare, conclude
│   ├── usd_regime.py           # ★ Four-pillar USD regime engine (−100…+100)
│   ├── usd_scarcity.py         # ★ The scarcity effect in the USD economy
│   ├── decision_report.py      # ★ The Decision Terminal: payload → HTML → PDF
│   ├── cross_asset.py          # ★ Cross-asset intelligence & divergence detection
│   ├── data_quality.py         # ★ Provenance tiers, staleness, series health
│   ├── continuity.py           # ★ The continuity record: delivered, missed, and the refresh gaps
│   ├── catchup.py              # ★ The catch-up digest: the briefs that were missed, and why
│   └── charts.py               # Interactive Plotly research charts
├── connectors/
│   ├── base.py                 # Retrying HTTP client + fixture loading
│   ├── fred_client.py          # Official macro series + vintages
│   ├── market_client.py        # DXY / UUP / EURUSD / USDJPY / GBPUSD / gold / 2Y / 10Y
│   ├── market_history.py       # ★ Daily market history (DXY / gold), for the annual panel
│   └── calendar/
│       ├── base.py             # Provider base class + fixture fallback
│       ├── forexfactory_client.py
│       ├── investing_client.py # JSON endpoint / Apify / HTML scrape
│       ├── models.py           # CalendarEvent, value parsing, UTC normalisation
│       ├── surprise.py         # Surprise metric, advanced layer, polarity registry
│       └── merge.py            # Cross-source de-duplication
├── db/
│   ├── schema.sql              # Tables + indexes
│   ├── database.py             # Upserts, revision detection, queries
│   ├── migrations.py           # Idempotent migration runner
│   └── migrations/             # 001_baseline.sql, 002_economic_intelligence.sql, 003_market_history.sql, 004_macro_revision_seq.sql
├── data/
│   ├── economist_hub.db        # SQLite database (git-ignored)
│   ├── curated/                # Parquet snapshots (git-ignored)
│   └── fixtures/               # Sample JSON for offline runs (committed)
├── static/
│   ├── instrument.html/.css/.js # ★ The instrument dock: the 3D instrument
│   ├── icon.png / icon.ico     # The application mark and the window icon
│   ├── state.json              # The assessment the instrument reacts to (git-ignored)
│   └── vendor/                 # three.js + GSAP, vendored for offline use
├── ui/
│   └── formatting.py           # ★ One vocabulary for numbers, dates and badges
├── reference/
│   ├── textbooks/               # ★ The two reference textbooks (the cited source)
│   │   ├── Acemoglu - Introduction to Modern Economic Growth (2009).pdf
│   │   └── McConnell Brue Flynn - Economics 21st Edition.pdf
│   ├── index/                   # ★ Machine-readable table of contents, per book
│   │   ├── acemoglu-imeg-2009.json
│   │   └── mcconnell-econ-21e.json
│   └── frameworks/
│       └── frameworks.json      # ★ The 29 frameworks the terminal judges with
├── docs/
│   ├── methodology.md          # Health score, cycle, executive assessment
│   ├── decision-terminal.md    # ★ The printable decision terminal and the scarcity read
│   ├── session-alerts.md       # ★ The session briefs: what, when, and how they are sent
│   ├── annual-regime-2018-2026.md # ★ The annual panel, the equations, the decision matrix
│   ├── economic-bot.md         # ★ The economic bot: the live scenario updates to Discord
│   ├── reference-library.md    # ★ The textbooks, the index and the framework catalogue
│   ├── regime-scoring.md       # USD regime + surprise + cross-asset methodology
│   ├── data-sources.md         # Every series, its cadence, its tier
│   ├── data-freshness.md       # ★ What is refreshed, how often, and how you check it
│   ├── system-health.md        # Statuses, logging, health checks, recovery
│   ├── continuity.md           # ★ The continuity record: delivered, missed, and the refresh gaps
│   ├── catch-up.md             # ★ The catch-up digest: what the hub missed while it was away
│   ├── interface.md            # ★ The web terminal, the instrument dock, the chart bands
│   ├── static-snapshot.md      # ★ The snapshot: the terminal baked so it opens anywhere
│   ├── xm-scanner.md           # ★ The XM Top 10 scanner and how it sits in the repository
│   ├── github-actions-24x7.md  # ★ The always-on cloud runner
│   ├── acceptance-report.md    # ★ The acceptance verification and its evidence
│   └── deployment.md           # Windows / Linux / VPS deployment
├── pipelines/
│   ├── sync_hub.py             # CLI: --mode macro | calendar | market | history | all
│   ├── session_alerts.py       # ★ The session briefs: --session / --watch / --times
│   ├── econ_bot.py             # ★ The economic bot: live scenario updates to Discord
│   └── notify.py               # Webhook dispatch (n8n / Telegram / Pushover / Discord)
├── scripts/
│   ├── verify_series.py        # Validate every FRED id against the live catalog
│   ├── discover_series.py      # Search the FRED catalog for new series
│   ├── inspect_state.py        # Inspect the live database
│   ├── backup_project.py       # Timestamped, verified project backup
│   ├── scrub_secrets.py        # Redact credentials from files and backups
│   ├── build_brand_assets.py   # Derive the icon PNG + ICO from the artwork
│   ├── create_shortcut.py      # Write the desktop shortcut with the app icon
│   ├── capture_fixtures.py     # Refresh the bundled fixtures from live sources
│   ├── build_reference_index.py # ★ Rebuild the textbook index from the PDFs
│   ├── verify_index_pages.py    # ★ Check the index against the real pages
│   ├── build_decision_report.py # ★ Build the printable decision terminal
│   ├── export_static.py        # ★ Bake the terminal into a snapshot (site/)
│   ├── backfill_series.py       # Pull a newly tracked series' full history
│   ├── probe_pdf_pipeline.py    # Prove the A4 / anchors / images print pipeline
│   ├── install_session_alerts_task.ps1 # ★ Register the session-brief tasks (Windows)
│   ├── run_session_brief.cmd   # ★ What one scheduled session brief runs
│   ├── install_econ_bot_task.ps1 # ★ Register the economic bot task (Windows)
│   ├── run_econ_bot.cmd       # ★ What one scheduled bot cycle runs
│   ├── install_calendar_poll_task.ps1 # ★ Register the release-alert poller (Windows)
│   ├── run_calendar_poll.cmd  # ★ What one scheduled calendar poll runs
│   ├── install_macro_sync_task.ps1 # ★ Register the FRED refresher (Windows)
│   ├── run_macro_sync.cmd      # ★ What one scheduled FRED refresh runs
│   ├── prepare_github_publish.ps1 # ★ Prepare a public copy without the textbooks
│   ├── annual_regime_report.py # ★ Print the annual regime panel
│   ├── verify_acceptance.py    # ★ Run the 32 acceptance criteria against the live store
│   ├── normalise_line_endings.py # ★ Normalise a file to CRLF, UTF-8 without BOM
│   └── ...                      # and further maintenance and textbook-index scripts
└── tests/                      # 605 pytest tests, fully offline
```

---

## Data architecture

### Official macro layer (FRED)

**48 series** are tracked: the 14 core series plus 34 validated economic
indicators covering growth, labour, inflation, consumer, business, monetary
policy, fiscal and financial-stability evidence.

`macro_series` is keyed by `(series_id, obs_date, vintage_date, revision_seq)`:

* a **new print** creates a row with the vintage of the day it was first seen;
* a **revision on a later day** creates a *second* row for the same observation
  date with the new vintage;
* a **same-day revision** - FRED republishes an observation on the day it first
  published it - creates a *second* row under the **same** vintage, numbered by
  the next `revision_seq`;
* the original print is **never overwritten** in any of the three cases, so the
  revision trail is a trail and not a rewrite;
* an **unchanged** value is not re-written, so history is never duplicated.

Every series id is validated against the official FRED catalog before use
(`scripts/verify_series.py`).

### Fallbacks and fixtures are labelled

A number the hub could not observe is never presented as an observation. Every
connector labels the source of a row, and a label that carries the `fixture`
token is tiered `simulated` - **never** `official`:

| Label | Carried by |
|---|---|
| `fred-fixture` | a FRED series served from the bundled fixture (no key, or `--offline`) |
| `yahoo-fixture` | a market quote served from the bundled fixture |
| `forexfactory-fixture` | a calendar event served from the Forex Factory fixture |
| `investing-fixture` | a calendar event served from the Investing.com fixture |

`classify_tier` reads the label, so a fallback row is `simulated` by
construction. The freshness panel counts the observed and the fallback rows of
each source separately, so the reader can see how much of a screen is real.

> **ISM PMI is not taken from FRED.** No valid FRED id exists for the ISM
> Manufacturing or Services PMI — `NAPMN`, `NAPM`, `NAPMNO` and `ISRATIO` were
> checked against the catalog and rejected (`ISRATIO` is inventories-to-sales,
> not the ISM index). The PMI is consumed through the release calendar, and
> manufacturing proxies (`MANEMP`, `INDPRO`, `AMTMNO`, `TCU`) are used where a
> manufacturing indicator is needed. No series is ever silently substituted
> for a named one.

### Daily market history

The macro layer holds official observations; the annual panel also needs the
**daily market path**, so `market_history` stores the daily closes for the
dollar index and for gold:

| Column | Meaning |
|---|---|
| `symbol` | the provider's symbol (`DX-Y.NYB`, `GC=F`) |
| `proxy_for` | the hub's own proxy name (`DXY`, `XAUUSD`) |
| `obs_date` | the trading day |
| `value` | the close |
| `source` | where the point came from |

```bash
python pipelines/sync_hub.py --mode history --history-years 12    # a deep backfill
python pipelines/sync_hub.py --mode history --history-since 2026-01-01
```

`--mode history` is **not** part of `--mode all`: a routine run must not pull
twelve years of history every time. The economic bot refreshes a trailing
30-day window on each cycle instead.

### Live release calendar

| Provider | Transport | Fallback |
|---|---|---|
| Forex Factory | public weekly JSON feed (`ff_calendar_thisweek.json`) | bundled fixture |
| Investing.com | `INVESTING_API_URL` JSON → Apify actor → best-effort HTML scrape | bundled fixture |

Every provider failure is logged and swallowed — a rate limit, a captcha or a
markup change can never take the hub down.

**De-duplication.** `connectors/calendar/merge.py` canonicalises event names,
clusters same-currency events released within `DEDUPE_TOLERANCE_MINUTES`
(default 90), and stores one row per real-world release, keeping the union of
contributing sources in `merged_sources`.

---

## Sync pipeline

```bash
python pipelines/sync_hub.py --mode macro              # FRED refresh (new prints + revisions)
python pipelines/sync_hub.py --mode macro --fast       # the fast refresh: a 30-day window
python pipelines/sync_hub.py --mode macro --full-history   # complete history audit
python pipelines/sync_hub.py --mode calendar --interval 60 --iterations 0
python pipelines/sync_hub.py --mode market
python pipelines/sync_hub.py --mode history --history-years 12   # daily DXY / gold history
python pipelines/sync_hub.py --mode all --offline       # everything, from fixtures
```

Useful flags: `--db PATH`, `--webhook-url URL`, `--dry-run`,
`--alert-window-hours 24`, `--interval/--iterations`, `--no-export-parquet`,
`--log-file FILE`, `--verbose`, `--fast`, `--fred-lookback-days N`.

---

## Freshness - the hub keeps itself current

The store is the truth; the terminal reads it fresh on every request and
recomputes every reading from it. What keeps the store current is the sync
cadence, and what lets you *check* it is the stamp every reading carries.

| Source | Cadence | How it is refreshed |
|---|---|---|
| FRED macro series | every 15 min locally, every 5 min on the cloud | a short incremental pull (`--fast`) |
| Market proxies (DXY, gold) | every 5 min | the bot's refresh, on the same engine |
| Release calendar | every 5 min | the calendar sync |
| Assessment, regime, annual panel | recomputed on every request | model estimates over the stored observations |

The page looks again every minute and repaints itself **only when the
evidence actually moved** - a new print, a revision, a new close, a new
calendar event. The header carries the age of each source and a live marker;
the Data Health view opens with the same evidence as a table.

Full reference: [`docs/data-freshness.md`](docs/data-freshness.md).

---

## Scheduling

### GitHub Actions

`.github/workflows/macro_sync.yml` runs the **fast refresh** every five
minutes (calendar, market and a short FRED pull) and the **full refresh**
daily at 06:10 UTC - the wider window, the curated parquet snapshot and the
SQLite snapshot committed back to the repository. Add the secrets
`FRED_API_KEY` and, optionally, `WEBHOOK_URL`.

`.github/workflows/discord_bot.yml` is the **always-on runner**: every five
minutes it polls the markets, reads the economy with the platform's own
engine and posts the scenario updates and the session briefs to Discord -
whether or not this laptop is awake. It needs three secrets (`FRED_API_KEY`,
`WEBHOOK_URL`, `DISCORD_WEBHOOK_URL`) and seeds its own store on a cold
runner. Both workflows share one concurrency group, because they write the
same store.

Full reference: [`docs/github-actions-24x7.md`](docs/github-actions-24x7.md).

### VPS / cron

`crontab.example` contains cron and systemd variants. See
[`docs/deployment.md`](docs/deployment.md) for the full Windows, Linux and VPS
runbook, including migration, backup, health-check and recovery procedures.

### Windows Task Scheduler

`scripts\install_session_alerts_task.ps1` registers the two tasks that send
the session briefs - the USD condition note an hour before the Tokyo and the
New York session opens:

| Task | Session |
|---|---|
| `EconomistHub-SessionBrief-Tokyo` | `scripts\run_session_brief.cmd tokyo` |
| `EconomistHub-SessionBrief-Newyork` | `scripts\run_session_brief.cmd newyork` |

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_session_alerts_task.ps1
```

Each task runs every five minutes and stays quiet unless the session is an
hour away, so the brief goes out exactly once per session. The run log is
`data\session_alerts.log`. Remove the tasks again with `-Remove`.

`scripts\install_macro_sync_task.ps1` registers the **macro refresher** -
the FRED pull that keeps the readings on current data, every fifteen minutes,
as the task `EconomistHub-MacroSync`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_macro_sync_task.ps1
```

The run log is `data\macro_sync.log`. Remove it again with `-Remove` once
the cloud host refreshes the same store.

The **economic bot** is scheduled the same way, as the task
`EconomistHub-EconBot`, and it is safe on a timer because the deduplication
decides whether an alert is warranted, not the schedule:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_econ_bot_task.ps1
```

```bash
python -m pipelines.econ_bot --once      # one cycle - safe to run every five minutes
python -m pipelines.econ_bot --watch     # one long-lived process, polling every 300 s
```

The **release-alert poller** - the calendar sync that fires the webhook when
a High-impact release publishes a new actual - is a third task,
`EconomistHub-CalendarPoll`:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_calendar_poll_task.ps1
```

It polls every five minutes and its run log is `data\calendar_poll.log`.
Remove it with `-Remove` once the GitHub Actions host is live, or the same
print would arrive twice.

Full reference: [`docs/economic-bot.md`](docs/economic-bot.md).

---

## Tests

```bash
python -m pytest tests -q
```

**605 tests, no network access required.** They cover value parsing, the
polarity registry, the surprise engine and its advanced layer, both calendar
connectors, cross-source de-duplication, revision detection, the USD regime
scoring, the cross-asset module, the data-quality tiers, the migration runner,
the economic condition engine, the **recomputed history** (an as-of reading
cannot see the future, the series carries a line rather than a single point,
the chart axis carries dates rather than timestamps, and the chart says how it
was built), the **web terminal** (every route answers, the front end and its
assets are served, a path that climbs out of the asset roots is refused, and
the printable document is downloaded as a PDF), the **session briefs** (the
times survive a daylight-saving change, a brief is due an hour before the
session and stays due for half an hour after it, a brief is never sent twice,
one that is not due is not sent, and the Discord embed is shaped the way
Discord accepts), the **annual regime panel** (the growth decomposition
balances, the reference rate is a trend rather than an average, each year
receives exactly one classification, the decision matrix is ordered, and the
transmission model separates the macro part from the residual), the
**economic bot** (the signature is stable under a price move and changes
under a regime change, the Discord body is shaped the way Discord accepts, the
delivery is retried, the deduplication holds, and `DISCORD_WEBHOOK_URL` wins
over `WEBHOOK_URL`), the **catch-up digest** (the window never reaches back
before the channel existed, a missed brief is named with its due time, the same
outage is never reported twice, the digest goes out *before* the scenario
update and is still sent when the scenario has not changed, and the closing
line is derived from the source ages rather than asserted), the **annual panel
on the screen** (the new route
answers, it carries every classified year, and it carries the fitted
transmission when the daily history is stored), the **always-on host** (the
workflow is scheduled, it carries the three secrets, it runs the bot and both
briefs, it does not poll the calendar - one runner, one channel - and it
seeds an empty store itself), the **freshness evidence** (the stamp of every
source, the fingerprint that moves when the evidence moves and not when a
sync merely re-reads it, and the fast refresh's window), the sync pipeline
(including
"new actual → webhook"), the webhook dispatcher, the **interface vocabulary**
(number precision, dates, badges, table alignment and the absence of raw
Markdown), the **chart horizons** (a window must really rescale the plotted
data), the **Decision Terminal and the scarcity read** (observe before
concluding, loose conditions must not read as scarcity, the printed document
must carry the evidence, the citations and the same score as the screen) and
the **XM Top 10 scanner** (the indicators, the signal precedence, the momentum score, the Manila sessions, the XM universe and the API), the **thirteen-step end-to-end scenario** that walks a release from the
calendar all the way to the stored history, and the **static snapshot** (every
route the front end can ask for is baked, the baked payloads are the payloads
the live API serves, the snapshot carries the whole terminal, and it can never
pass itself off as the live one).

The count above is the current one; the suite grows as the platform does.

---

## Configuration reference

| Variable | Default | Meaning |
|---|---|---|
| `FRED_API_KEY` | – | FRED API key (required for live macro data) |
| `FRED_BASE_URL` | `https://api.stlouisfed.org/fred` | the FRED endpoint the client reads |
| `FRED_SERIES` | the 14 core series | comma separated series list |
| `FRED_MACRO_SERIES` | the 14 core series | the macro layer, pulled first by `--mode macro` |
| `FRED_ECONOMIC_SERIES` | 34 economic series | comma separated series list |
| `FRED_FULL_HISTORY` | `false` | pull the complete history instead of the trailing window |
| `FRED_HISTORY_LOOKBACK_DAYS` | `120` | incremental window in days |
| `FRED_FAST_LOOKBACK_DAYS` | `30` | the window the fast refresh (`--fast`) re-requests |
| `DB_PATH` | `data/economist_hub.db` | SQLite location |
| `CURATED_DIR` | `data/curated` | parquet snapshots |
| `FIXTURES_DIR` | `data/fixtures` | offline fixtures |
| `FF_FEED_URLS` | FF weekly feeds | Forex Factory feed URLs |
| `INVESTING_API_URL` | – | generic Investing JSON endpoint |
| `APIFY_TOKEN` / `INVESTING_APIFY_ACTOR` | – | Apify based scraper |
| `INVESTING_SCRAPE_ENABLED` | `true` | best-effort HTML scrape |
| `MARKET_PROVIDER` | `yahoo` | market data provider |
| `DXY_SYMBOL` … `UST10Y_SYMBOL` | see `.env.example` | market quote symbols |
| `WEBHOOK_URL` | – | alert endpoint: n8n, Telegram, Pushover, Discord or any custom JSON endpoint (empty disables alerts) |
| `DISCORD_WEBHOOK_URL` | – | the economic bot's own endpoint; falls back to `WEBHOOK_URL` when empty |
| `WEBHOOK_TIMEOUT` | `10` | seconds a webhook delivery may take |
| `WEBHOOK_ALLOWED_SCHEMES` | `https,http` | permitted webhook URL schemes |
| `TELEGRAM_CHAT_ID` / `PUSHOVER_TOKEN` / `PUSHOVER_USER` | – | channel credentials |
| `TARGET_CURRENCY` | `USD` | currency tracked by the hub |
| `DEDUPE_TOLERANCE_MINUTES` | `90` | cross-source match window |
| `HIGH_IMPACT_KEYWORDS` | CPI, NFP, FOMC, … | always-alert keywords |
| `DATA_STALENESS_DAYS` | per **frequency** | staleness window per observation frequency - `daily=5, weekly=10, monthly=100, quarterly=235, annual=400`; the environment value is **merged over** the defaults, so naming one frequency never drops the others |
| `HTTP_TIMEOUT` | `30` | seconds an HTTP request may take |
| `HTTP_RETRIES` | `3` | retries per request, with exponential backoff |
| `CALENDAR_POLL_SECONDS` | `60` | polling cadence |
| `SYNC_LOOKBACK_DAYS` | `14` | how far back the calendar sync looks for events |
| `EXPORT_PARQUET` | `true` | write the curated parquet snapshot to `CURATED_DIR` |
| `REGIME_LOOKBACK` | `60` | observations used for z-scores |
| `HAWKISH_THRESHOLD` / `DOVISH_THRESHOLD` | `60` / `40` | regime bias thresholds |
| `OFFLINE_MODE` | `false` | force fixture-only operation |

---

## Operational notes & limitations

* **The health score, the condition labels, the cycle position and the
  recession risk are analytical constructs, not official statistics.** They
  are not NBER recession dating and must not be quoted as such. See
  [`docs/methodology.md`](docs/methodology.md).
* **Investing.com blocks plain HTTP clients** (HTTP 403 from a datacenter IP).
  The adapter supports a JSON endpoint or an Apify actor for production use;
  without one it degrades to the bundled fixture and logs a warning. Forex
  Factory remains live.
* **The Forex Factory "next week" feed returns 404** — the connector treats
  that as normal and keeps the current week feed.
* **The FRED API key previously committed to this repository has been
  treated as compromised and removed from the working tree, the documentation
  and the git history.** Rotate it and put the replacement in `.env` or the CI
  secret store.
* Surprises are *not* market reactions: they measure the print against
  consensus, and the regime engine combines them with the fundamental
  backdrop.
* Percent indicators are stored in percentage points (`0.4` = 0.4 %).

---

## License

MIT — add a `LICENSE` file if you intend to redistribute.
