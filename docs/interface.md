# The Economist Hub interface

This document describes how the terminal is put together: the web application
itself, the eight views it carries, the instrument dock, the chart layout bands and
the shared formatting vocabulary.  It is a reference for anyone changing the
interface.

---

## 1. The web terminal

The terminal is a **web application**.  It is served by the hub's own
dependency-free HTTP server (`server/app.py`), it talks to the analytics engine
through a small JSON API (`server/api.py`), and its front end lives under
`web/` as plain ES modules with **no build step and no npm**.  The Streamlit
dashboard is kept, but it is no longer the primary surface - see §1.10.

The frame is a four-part grid: a header across the top, a left rail, a
scrolling evidence column and the instrument dock on the right.

```
┌──────────────────────────────────────────────────────────────────────────┐
│  header: brand · title · observations · series · alerts · last sync ·     │
│          [ Build the printable terminal ]                                │
├────────────┬──────────────────────────────────────────┬──────────────────┤
│  left rail │  the evidence column (scrolls)            │  the instrument  │
│            │                                           │  dock            │
│  Decision  │  the decision strip                       │                  │
│  Economic  │  the dimension landscape                  │  the 3D         │
│  USD       │  the narrative, the risks, the charts     │  instrument     │
│  Calendar  │                                           │  in its own     │
│  Research  │                                           │  stage           │
│  Research  │                                           │                  │
│  Health    │                                           │                  │
│  Library   │                                           │                  │
└────────────┴──────────────────────────────────────────┴──────────────────┘
```

### 1.1 The header

The header carries the brand mark, the words *United States · Macroeconomic
Intelligence*, four live statistics and the one button that matters.

| Element | What it shows |
|---|---|
| Observations | The number of stored macro observations. |
| Series | The number of tracked series. |
| Alerts | Which service the release alerts are bound to, or `off`. The secret itself is never shown. |
| Freshness | How old each source is: `FRED 4m · Market 2m · Calendar 1m`. Hover for the full timestamps and the data each source is as of. |
| Live | Whether the page is still checking. It reads `offline` when the last check failed. |
| **Build the printable terminal** | The primary button. It builds the PDF on demand and hands it to the browser as a download. |

The statistics come from `/api/summary`, so they are the stored counts and not
anything the interface invents.

**The terminal keeps itself current.** It looks again every minute, compares
the fingerprint of the stored evidence with the one it last saw, and repaints
the current view only when the evidence actually moved - a new print, a
revision, a new close, a new calendar event. A refresh that merely re-read
what was already stored leaves the screen alone.

### 1.2 The left rail

The rail lists the eight views in the order the terminal has always used them.
Below them are two blocks: the **Alerts** block, which names the alert target
(`discord`, `telegram`, `pushover`, `webhook` or `off`) and says only whether
`WEBHOOK_URL` is set, and the observation count.

The rail is the only navigation.  A view is also addressable by its fragment,
so `#/research` opens the Historical Research view directly.

### 1.3 The evidence column

The middle column is the evidence: it scrolls, and it is where every reading
is shown with the numbers it rests on.  Its units are panels - a head with a
title and a note, then the content - and the content is a tile strip, a
table, a chart, a narrative or the three-dimensional scene.

A panel never invents a value.  A missing number renders as an em dash, never
as a zero, and a view that fails to load says so in place of its content
rather than showing an empty panel.

### 1.4 The instrument dock

The right-hand column is the instrument dock: a three.js **instrument** embedded
from `/static/instrument.html` in an iframe, with a caption that reports the
live condition and score.  The instrument is the terminal's own reading drawn
as an object - a glass orb with an emissive core, a dial, a travelling bead and
a wave - and it keeps its own motion state, its own play/pause control, its
motion-intensity switch and its compact mode, all of them inside the stage - so
the dock can never overlap a chart or a table.  See §2.

The scene is fed by `static/state.json`, which the server rewrites when it
starts and which the instrument polls.  The dock therefore reacts to the
assessment without a page reload.

### 1.5 The nine views

| # | View | What it carries |
|---:|---|---|
| 1 | **Decision Terminal** | The call and its basis: the decision strip, the dimension landscape, the executive assessment, the ranked risks and the printable document. |
| 2 | **Economic Condition** | The eight dimensions with their evidence, their citations and the framework each was judged against, plus the health-score and dimension charts. |
| 3 | **USD Regime & Cross-Asset** | The four pillars, the scarcity effect, the attribution and the stored regime timeline. |
| 4 | **Annual Regime 2018–2026** | The year-by-year panel: the growth decomposition, the output gap, the regime of each year, what the fundamentals explained against what the market did, and the fitted transmission to the dollar and to gold with its sub-period divergence. |
| 5 | **XM Top 10 Scanner** | The broker's ten lowest-spread instruments, held live inside the terminal: the Manila clock, the session, the ranked setups, the filter tabs and the full scanner table. |
| 6 | **Release Calendar** | The releases that have landed against expectations, and the ones that are due. |
| 7 | **Historical Research** | The stored series and their history: a chart picker and the six horizons. |
| 8 | **Data Health** | The state of the stored evidence: how fresh each source is, the system status, the stale, missing and revised series, every stored series in one table, and the continuity record - what the hub delivered, what it missed and where the refreshes stopped. |
| 9 | **Reference Library** | The textbooks, the observe-compare-conclude discipline and the frameworks with their citations. |

The Decision Terminal is the **first** view, and the application opens on it.

### 1.6 The decision strip

The first thing on the Decision Terminal is a strip of eight tiles: the
economic health score with its band and confidence, the overall condition, the
economic direction with its momentum, the economic cycle, the recession risk,
the USD regime score with its label, the USD fundamental bias, and the USD
scarcity verdict with the two legs it compares.

Each tile is a label, a value and a secondary line.  The value is coloured by
its band, and the text label is always shown beside the colour, so colour is
never the only signal.

Two other views carry a shorter strip of the same kind: the USD regime view
shows the regime, the fundamental bias, the scarcity verdict and the coverage;
the Data Health view shows the system status and the counts of stale, missing
and revised series.

### 1.7 The dimension landscape

The Decision Terminal opens with a three-dimensional scene: the economy's own
shape.  The eight dimensions run across the **depth** of the scene, time runs
along its **width**, and the height is the score.

* The **surface** that joins the eight paths is the economy's shape.  Where it
  bulges the economy is broad; where it pinches, one dimension is carrying the
  reading and the rest are not.
* Each dimension carries a **tube** along its own path, so a single dimension
  can be followed through time.
* The **newest reading** stands in a translucent "now" plane at the right-hand
  edge of the scene.
* The scene is built from the **recomputed history**, so it carries the same
  series as the charts and the printed document.

The scene orbits with the pointer: **drag to orbit**, **scroll to zoom**, and
moving the pointer over the surface reads out the date, the health score and
the eight dimension scores at that point.  It is plain three.js - the same
renderer the instrument uses, from the already-vendored
`static/vendor/three.module.js`.

Four rules keep the landscape honest and legible, and each one was a defect
before it:

* The path through a dimension's readings is a **centripetal** spline.  A
  uniform Catmull-Rom spline overshoots a sharp corner, so the scene used to
  draw readings the engine never produced - the spikes it showed were the
  renderer, not the economy.
* The **surface is sampled from the same curves** the tubes follow, so the
  skin and the paths can never disagree about where a dimension stood, and the
  landscape is smooth rather than a creased sheet of triangles.
* Each tube **rides just above** the skin it belongs to, and the skin does not
  write to the depth buffer.  A tube that sat in the surface fought it for
  depth and broke into a dashed line.
* The camera **sways around its reading angle** rather than turning through a
  full circle.  A camera that rotates carries the axis labels with it, and
  they sweep across the middle of the plot and over the data.

### 1.8 The XM scanner view

The scanner is a **separate application** with its own engine, its own cache
and its own price feed.  The terminal never reads its store and never proxies
its readings.  What it does is tell the view where the scanner is listening,
and hold it.

* On start-up the terminal looks for a scanner: `XM_SCANNER_URL` first, then
  the default port, and only then starts one of its own on a free port.  A
  scanner that is already running is used as it is - one engine, one cache,
  one price feed.
* `GET /api/scanner` answers with that address, and it **checks** it.  A
  scanner that has stopped is reported as stopped, so the view explains itself
  rather than showing a broken frame.
* The scanner reports its own height to the host, and the frame is sized to
  fit it.  The reader scrolls one column instead of two.
* If the scanner cannot start - no FastAPI, no uvicorn, no network - the
  terminal carries on without it and the view says how to start it by hand.
  Nothing about the scanner is allowed to take the terminal down.

### 1.9 The API

Every payload is assembled by the same analytics modules that build the printed
decision terminal, so the screen and the document cannot disagree.  The API
computes no reading of its own.

| Route | What it answers |
|---|---|
| `GET /` | The shell: the front-end page. |
| `GET /assets/*` | The front end's own files - the stylesheet and the ES modules. |
| `GET /static/*` | The instrument scene and the vendored three.js. |
| `GET /vendor/plotly.min.js` | The Plotly bundle, taken from the installed `plotly` package. |
| `GET /api/health` | Is the service alive. |
| `GET /api/scanner` | Where the XM scanner is listening, and whether it is up.  The terminal does not proxy the scanner's readings; it points the view at the scanner's own address. |
| `GET /api/summary` | The decision strip: the health reading, the USD regime and its four pillars, the scarcity read, the narrative, the ranked risks, the improving and deteriorating dimensions, the data counts and the alert target. |
| `GET /api/dimensions` | The eight dimensions with their evidence, their signals, their citations and the framework each was judged against. |
| `GET /api/history?horizon=` | The recomputed history: the health score and the eight dimension scores over the selected window, with the label that says how the series was built. |
| `GET /api/charts` | The catalogue of research charts. |
| `GET /api/chart/<key>?horizon=` | One chart, as the terminal's own Plotly figure - the same figure the printed document carries. |
| `GET /api/calendar` | The releases that have landed and the ones that are due. |
| `GET /api/data-health` | The state of the stored evidence: the system status, the series, the stale, missing and revised counts, the freshness evidence, the continuity record and the notes. |
| `GET /api/continuity` | The continuity record: what the hub delivered, what it missed, and where the refreshes stopped. |
| `GET /api/annual-regime` | The 2018-2026 annual panel: every year classified, the metrics it was classified on, what the fitted transmission explains against what the market did, and the models with their sub-periods. |
| `GET /api/reference` | The reference library: the textbooks, the discipline and every framework with its citations. |
| `GET /api/decision/pdf` | The printable decision terminal, as a PDF attachment. |

The server binds to the **loopback interface only**: the terminal is a local
application and nothing about it needs to be reachable from the network.  A
request that climbs out of the asset roots is refused with a 404.

The front end memoises a payload for the life of the session
(`web/js/api.js`), and the research chart asks for a fresh one so that
changing the window really redraws the figure.

#### The continuity payload

`GET /api/continuity` answers with what the hub delivered and what it could
not.  It is read from the delivery log and the refresh record, never
estimated:

| Field | Meaning |
|---|---|
| `checked_at` | when the record was taken (UTC) |
| `window_days` | how many days of session slots the record covers (14 by default) |
| `service_start` | when the platform first recorded anything |
| `channel_start` | when the platform first tried to reach the reader |
| `verdict` | `continuous` when nothing was missed and no gap opened, `interrupted` otherwise |
| `delivered` / `missed` / `pending` | the session slots, in total |
| `coverage` | delivered ÷ (delivered + missed), as a fraction |
| `unfinished_runs` | refresh runs that started and never finished |
| `sessions` | one entry per session: `session`, `label`, `timezone`, the `slots` (`due_at`, `status`, `event_id`) and the per-session `delivered` / `missed` / `pending` / `coverage` |
| `gaps` | up to ten refresh gaps: `mode`, `minutes`, `from`, `to` |
| `notes` | the plain-language reading of the record |

The same record rides along in the `GET /api/data-health` payload, under
`continuity`, and it is rendered in the **Data Health** view.

Full reference: [`continuity.md`](continuity.md).

### 1.10 The charts are the terminal's own

The charts in the browser are **not** a second implementation.  The server
hands over the terminal's own Plotly figure - the one built by
`analytics/charts.py` - and the browser renders it with the Plotly bundle the
server serves from the installed package.  The screen and the printed document
therefore carry the same series by construction, and the chart bands, the
horizons and the formatting rules of §3 and §4 apply on both.

### 1.11 The Streamlit dashboard is kept as a maintenance surface

`app.py` is unchanged and is still a complete dashboard over the same engine.
It is no longer the primary surface, and it is reached on purpose:

```powershell
python desktop_app.py --streamlit
```

It is kept because it is a convenient second view of the same readings when
the web terminal has to be compared against it, and because it is where the
maintenance of the older surface happens.  The web terminal is what the
desktop shortcut opens.

---

## 2. The instrument dock

The terminal's right-hand column carries a real 3D **instrument** - the
terminal's own reading drawn as an object rather than as a picture of one.

### How it is built

| Piece | File | Purpose |
|---|---|---|
| Scene | `static/instrument.js` | The three.js instrument: the orb, the core, the dial, the ring and the wave |
| Styling | `static/instrument.css` | The stage, the status readout, the control bar |
| Markup | `static/instrument.html` | The stage, the status row and the motion controls |
| Runtime | `static/vendor/three.module.js`, `static/vendor/gsap.min.js` | Vendored so the app runs fully offline |
| State | `static/state.json` | The assessment the instrument reacts to (rewritten on every pass) |

The instrument is built from four readings and nothing else:

* a **core** inside a dark glass orb - the condition of the economy, green when
  it is strong, amber when it is merely stable, red when it is weak;
* a **dial** of sixty ticks below the orb - the health score as a position, with
  the marker on the tick that carries it;
* a **ring** around the orb with a bead travelling it - the bead's speed is the
  momentum of the reading, so an improving economy moves visibly faster than a
  deteriorating one;
* a **wave** that leaves the orb whenever the assessment changes.

Nothing in the instrument hides a number or invents one: every moving part is a
number already on the screen.  The instrument is quiet when the reading is
quiet, and it answers a change with a movement rather than a caption.

The palette is the terminal's own - the ink of the page (`#070b14`), the
cage (`#2b3d57`), the ring (`#334155`), the accent (`#38bdf8`) and the four
condition colours (`#4ade80`, `#fbbf24`, `#f87171`).  There are no new assets
and no external dependency: three.js and GSAP are the ones already vendored.

### How it moves

GSAP owns every transition.  Nothing is animated by hand in the render loop.

| Timeline | What it does |
|---|---|
| The mood tween | The core's colour and the halo's intensity move to the new condition. |
| The wave | A wireframe shell expands outward from the orb on every assessment change. |
| The bead | The ring carries it round; its angular speed follows the direction of travel. |
| The dial | The marker eases to the tick that carries the health score. |

### The controls

The control bar lives inside the 3D container, so it can never overlap a chart
or a table:

* **Pause / Play** - pauses and resumes the whole scene.  The label always
  matches the state.
* **Motion intensity** - `Calm`, `Normal`, `Energetic`.  The intensity scales
  the drift of the motes, the speed of the bead and the amplitude of the wave.
* **Compact / Expand** - gives the instrument less height, turning the dock into
  a short stage.  The dock column has a fixed width, so compacting it means
  shortening it, not squeezing it into a strip; the camera re-frames itself so
  the instrument stays fully visible in the shorter frame.

### Reacting to the assessment

The terminal publishes `static/state.json`: the Streamlit dashboard writes it
on every rerun, and the web terminal's server writes it when it starts.

```json
{
  "condition": "STRONG",
  "direction": "IMPROVING",
  "score": 65.5,
  "cycle": "Early Expansion",
  "recession_risk": "LOW",
  "usd_bias": "NEUTRAL",
  "updated_at": "2026-12-28T05:13:19Z"
}
```

The scene polls that file every twenty seconds.  A change of condition,
direction or score changes the mood, moves the bead and sends out a wave.

Because the state travels through a file rather than through the browser
session, the instrument reacts **without a page rerun** and the animation is
never interrupted by a refresh.

The scene also exposes `window.economistHub` (`anim`, `playing`, `intensity`,
`docked`, `mood`, `score`, `setCamera`) so that the page can read and steer it.

### Serving the scene

In the web terminal the scene is served by the hub's own server, which maps
`/static/*` onto the `static/` folder, and the dock embeds it with an iframe
pointing at `./static/instrument.html`.  The scene therefore keeps its own
motion state and the dock column can be given a fixed width.

In the Streamlit dashboard the same scene is served by Streamlit's own static
file serving (`server.enableStaticServing = true` in `.streamlit/config.toml`,
which serves `static/` at `/app/static`) and the terminal embeds it with
`st.iframe("/app/static/instrument.html?v=<stamp>")`.

The stamp is a hash of `instrument.html`, `instrument.css` and `instrument.js`
(`app.instrument_asset_version()`), and the page forwards it to the stylesheet
and the module.  Without it the browser can serve a cached copy of an earlier
build and the terminal would show an out-of-date instrument.

`static/state.json` is runtime state and is git-ignored.

---

## 3. Chart layout bands

Every figure is built by `analytics/charts.py` through one shared layout, so
no two charts in the terminal can develop different conventions.

```
┌───────────────────────────────────────────┐  margin.t = 108
│  Title                            (band 1) │
│  Subtitle - the window                     │
├───────────────────────────────────────────┤
│  Legend  •  •  •  •  •           (band 2) │  legend.y = 0.90 (container)
├───────────────────────────────────────────┤
│                                           │
│              The plot                     │
│                                           │
│                                           │
└───────────────────────────────────────────┘  margin.b = 60
```

* The **title** and the **subtitle** are anchored to the container
  (`yref: "container"`), so a long title can never push the legend over the
  plot.
* The **legend** is a horizontal band of its own, anchored to the container at
  `y = 0.90`.  It is above the plot, below the title, and it never overlaps
  the axis labels.
* Both axes use `automargin`, so the y-axis title and the tick labels are
  always given room.
* A secondary axis (`yaxis2`) overlays the primary one without sharing its
  gridlines and carries its own title and units.
* `uirevision` is keyed on the horizon, so changing the window rescales the
  chart instead of keeping a stale range.

### The horizon is applied to the data

`charts.HORIZONS` defines `3M`, `6M`, `1Y`, `3Y`, `5Y` and `MAX`.  The window
is applied by `charts._slice()` and `charts._slice_rows()` **before** the
figure is built, so:

* the plotted points are only the ones inside the window;
* the axes are recomputed for those points;
* the tooltips only ever describe points that are on screen;
* the annotations and the reference lines follow the same window.

The window is anchored to the newest observation of the series, so a series
that stopped publishing is not silently emptied.

### Filters that really filter

`charts.series_figure()` takes a `series_filter`; the research page exposes it
as a multiselect together with a "rebase to 100" switch.  Both change the
plotted data, not the axis range.

---

## 4. The formatting vocabulary

`ui/formatting.py` is the single place that decides how a number, a date, a
badge or a table is written.  It formats; it never changes a value.

| Helper | Rule |
|---|---|
| `fmt_number` | A missing or unparseable value renders as an em dash, never as a zero. |
| `fmt_score` | A 0-100 score with no decimals. |
| `fmt_points` | A score difference, with an explicit sign. |
| `fmt_pct` | A rate, with the percent sign bound to the number. |
| `fmt_date` / `fmt_datetime` | `YYYY-MM-DD` and `YYYY-MM-DD HH:MM UTC`. |
| `fmt_age` | "just now", "30 min ago", "6 h ago", "2 d ago". |
| `badge` / `score_badge` | One badge vocabulary: `good`, `info`, `flat`, `warn`, `bad`. |
| `delta_html` | A signed change with an arrow, or "no prior assessment". |
| `rows_to_html` | A table with right-aligned, tabular, non-wrapping numbers. |
| `rich_text` | `**emphasis**` becomes `<strong>`; everything else is escaped. |
| `parse_sections` | The engine's `#### TITLE` headings become real headings. |

### Badge tones

A tone follows the score band:

| Score | Band | Tone |
|---|---|---|
| 75-100 | Very healthy | `good` |
| 60-74 | Healthy | `good` |
| 45-59 | Stable / mixed | `info` |
| 30-44 | Weakening | `warn` |
| 15-29 | Severely weak | `bad` |
| 0-14 | Critical | `bad` |

A named status is matched exactly first, then by keyword.  A label that
carries both a positive and a cautionary word - "Healthy but cooling" - is
reported as mixed rather than as either extreme, so colour is never the only
signal: the text label is always shown next to it.

---

## 5. The executive assessment is structured, never raw

The engine returns two forms of the same narrative:

* `executive_sections` - a list of `{title, body, kind}` dictionaries.  This
  is what the interface renders.
* `executive_summary` - the plain-text form, kept for the API, the stored
  assessments and the tests.  It is a faithful mirror of the sections.

The interface renders the structured form.  The headings become real headings,
the `**emphasis**` markers become `<strong>`, and the body is escaped - so a
raw `####` or `**` can never reach the screen.  `ui.formatting.parse_sections`
provides the fallback path for an engine that only produced the plain text.

---

## 6. The reference library is visible in the interface

The terminal shows the framework behind every reading, so a reader can see
which theory governs a number and open the page it came from.

**Reference Library view.** The last of the eight views lists the analytical
discipline (*observe, compare, conclude*), the two textbooks with their
bibliographic details, and every framework with its question, mechanism, rules,
citations and its reading across the past, present and future.  A citation
renders as `McConnell, Brue & Flynn, Economics 21e, ch. 32, Equilibrium in the
AD-AS Model, p. 647 (PDF 683)` - both page systems, so the book can be opened
either way.

**Framework note.** Every analytical page carries a collapsed panel naming the
frameworks that govern its readings:

| Page | Scope shown |
|---|---|
| Economic Condition | `composite`, `cycle` |
| USD Regime & Cross-Asset | `usd` |
| Release Calendar | `surprise` |
| Historical Research | `composite`, `cycle` |

**Dimension and pillar cards.** Each of the eight condition cards and each of
the four USD pillar cards shows *judged against:* the framework's name and its
first citation.

**Framework coverage (Data Health).** A table compares each framework's
required series with the series the terminal holds.  A framework marked
*partial* or *uncovered* names the readings it cannot support, so a data gap is
stated as a missing assessment rather than as a missing row.

The full description of the library is in
[`reference-library.md`](reference-library.md).

---

## 7. Brand assets

`scripts/build_brand_assets.py` derives the runtime assets from the supplied
artwork:

| Output | Use |
|---|---|
| `static/icon.png` | The page icon and the header mark. |
| `static/icon.ico` | The native window icon and the desktop shortcut. |

`scripts/create_shortcut.py` writes the desktop shortcut and points it at
`launch_dashboard.cmd` with the application icon.  The native window icon is
applied by `desktop_app.py` through the Win32 API, because pywebview does not
expose an icon option.

`desktop_app.py` also calls `enable_downloads()` before the window is created.
pywebview's `edgechromium` backend cancels every download unless
`webview.settings["ALLOW_DOWNLOADS"]` is set, and the default is `False` - so
without this the browser download button is silently dead inside the desktop
window.  The setting is a module-level dictionary imported by reference, so
writing to it before `create_window()` is enough.

---

## 8. The Decision Terminal view

The Decision Terminal is the **first view**. It is the whole output of the hub
on one screen, and it is the place the decision leaves the building.

| Element | Rule |
|---|---|
| Verdict cells | The health score, the overall condition, the economic direction, the cycle position, the recession risk, the USD regime, the USD fundamental bias and the USD scarcity, each with its secondary line. Missing values render as an em dash, never as a zero. |
| The instrument dock | The 3D instrument stands beside the decision, in the same column and the same width as on the economic condition view. The first screen is never without it. |
| The USD scarcity cell | Shows the verdict (*Scarcity-led*, *Fundamentals-led*, *Two-way*) and the two legs it compares. It never shows a verdict the scarcity read did not make. |
| The build button | `Build the printable terminal` renders the PDF on demand. It is a **primary** button, because the document is the point of the view. It appears in the header and again in the panel that explains what the document contains. |
| The download | In the web terminal the document is built on demand by `/api/decision/pdf` and handed to the browser as a download named `decision_terminal.pdf`. The Streamlit dashboard offers the same document by two paths - save it to the Downloads folder and open it, or download it in the browser. |
| The failure path | A build that fails shows the error and offers no download button. A broken document is never offered as if it were a good one. |

The build is **not** eager: the PDF is produced when the button is pressed, so
the app stays fast and the document always reflects the data at the moment it
was asked for.

The USD regime view carries the same scarcity read as a panel below the four
pillars, and the regime section itself carries the attribution line - *what is
carrying the dollar* - so the call and its basis are never separated.

Full description of the document: [`decision-terminal.md`](decision-terminal.md).

---

## 9. Checks

The interface is verified by:

* `tests/test_ui_formatting.py` - the formatting vocabulary.
* `tests/test_charts_horizon.py` - the horizon slicing and the chart bands.
* `tests/test_economic_condition.py` - the structured executive sections.
* `tests/test_frameworks.py` - the reference library, the catalogue and the
  observe-then-conclude discipline.
* `tests/test_decision_terminal.py` - the Decision Terminal view, the printed
  document and the scarcity read.
* `tests/test_end_to_end.py` - the first screen of the app, which is the
  Decision Terminal.
* `tests/test_web_terminal.py` - the web terminal itself: every route, the
  front end and its assets, the refusal of a path that climbs out of the
  asset roots, and the download of the document.
* `scripts/verify_acceptance.py` - the full acceptance report.
