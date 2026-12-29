# The Decision Terminal

The terminal answers questions in a browser.  A decision has to be able to leave
the building: it has to be printable, it has to carry its charts, and it has to
carry the evidence and the sources that justify every number in it.

The **Decision Terminal** is that document.  It is the whole output of the
Economist Hub for the United States economy - the assessment, the evidence it
rests on, the charts, the USD regime and the scarcity effect in the dollar, the
release calendar, the data health and the analytical basis the readings are
judged against - in one printable, downloadable A4 PDF.

Source of truth: [`analytics/decision_report.py`](../analytics/decision_report.py)
and [`analytics/usd_scarcity.py`](../analytics/usd_scarcity.py).

---

## 1. Where it is

The Decision Terminal is the **first view**, before the economic
condition, the USD regime and the research pages.  It answers, on one screen:

* what is true now - the health score, the condition, the cycle position, the
  recession risk;
* what it rests on - the eight dimensions with their evidence and their
  citations;
* what the dollar is doing, and **what is carrying it**;
* and how to take all of it away: the **Build the printable decision terminal**
  button produces the PDF and offers it for download.

The same document can be built without the app:

```bash
.venv\Scripts\python.exe scripts\build_decision_report.py
```

which writes `data/decision_terminal.pdf`.

In the web terminal the document is **built on demand** and downloaded through
the browser: the *Build the printable terminal* button asks the server for
`/api/decision/pdf`, which builds the payload, renders the PDF and hands it
over as a download named `decision_terminal.pdf`.  The document is the same
one the command above writes, because both go through
`analytics/decision_report.py`.

### 1.1 Two ways out of the terminal

A document that cannot be taken away is not a document.  The terminal therefore
offers the built PDF on **two paths**, because the desktop window and a browser
do not behave the same way:

| Path | What it does | When to use it |
|---|---|---|
| **Save to Downloads and open (PDF)** | Copies the built document to the shell's real Downloads folder and opens it in the default PDF viewer. | The default, and the only path that is guaranteed inside the desktop window. |
| **Download in this browser (PDF)** | Hands the bytes to the browser's own downloader. | When the terminal is served in a browser rather than the native window. |

The web terminal uses the **browser** path: the server returns the PDF with a
`Content-Disposition` attachment header and the browser writes it to its own
downloads folder.  The **save-to-Downloads** path belongs to the Streamlit
dashboard, which is still reachable with `desktop_app.py --streamlit`.

The Downloads folder is read from the shell's *known folder* GUID
(`{374DE290-123F-4565-9164-39C4925E467B}`) rather than assumed to be
`%USERPROFILE%\Downloads`, because Windows lets the user redirect it - on this
machine it is `D:\Downloads`.  A save that fails reports the failure; it never
claims a file was written.

Inside the native window the browser path needs one extra step: pywebview's
`edgechromium` backend cancels every download unless
`webview.settings["ALLOW_DOWNLOADS"]` is `True`, and the default is `False`.
`desktop_app.py` sets it in `enable_downloads()` before the window is created.

---

## 2. How the document is built

Three steps, in `analytics/decision_report.py`:

| Step | Function | What it does |
|---|---|---|
| **Assemble** | `build_decision_terminal()` | Reads the stored database and collects the assessment, the USD regime, the scarcity read, the calendar, the data health, the framework catalogue and the charts into one payload. |
| **Lay out** | `render_decision_html()` | Turns the payload into one self-contained HTML page: print stylesheet, running header and footer, a table of contents with working internal links, the charts as embedded images. |
| **Print** | `render_decision_pdf()` | Runs the local browser in headless mode over that page and returns the PDF bytes. |

### 2.1 Why HTML and a headless browser

The document is rendered by **Chrome or Edge in `--headless=new` mode** with
`--print-to-pdf`.  The reasons are practical and were verified before the
pipeline was built (`scripts/probe_pdf_pipeline.py`):

* it honours CSS `@page { size: A4 }`, so the page really is A4 (209.9 × 297.0 mm
  measured on the output) rather than a US-Letter guess;
* it **preserves internal anchor links** as real `/Link` + `/Dest` objects, so
  the table of contents is clickable in the printed document;
* it renders text, tables and base64 images in one pass, with no extra runtime;
* it is the same engine the terminal already runs in, so the document and the
  screen agree.

The document therefore carries a **clickable contents page** - a printed PDF
that can be navigated, not just read.

### 2.2 The charts are the terminal's own figures

The charts in the PDF are **not redrawn**.  `_print_figure()` re-inks the
terminal's own Plotly figures (`analytics/charts.py`) for paper - light
background, dark ink - and `_figure_image()` exports them to PNG with
`kaleido`, which is embedded as a base64 image.  The printed document therefore
carries exactly the series that are on the screen.

### 2.3 One rounding rule

The document quotes the **same reported score** as the screen: the payload
carries `report_score(assessment.health_score)` and the document prints that
value.  A score can never read two ways, in the app or on paper.

---

## 3. The recomputed history

The document's second section carries two history charts: the **Economic Health
Score History** and the **Eight Economic Dimensions Over Time**.  Both are
drawn from a series that is **recomputed over the stored observations**.

### 3.1 Why it is recomputed

The stored economic assessment log holds **one row per run**.  On a fresh
database that is a single point, so the health-score chart had one dot and the
dimension chart had nothing to draw at all - and the x axis showed the time of
day the row was written, because the log stores a timestamp rather than an
observation date.

The *readings*, however, are computable from the observations the database
already holds.  The engine can be asked for the economy **as it stood on a
given date**: `EconomyConditionEngine` takes an `as_of` date and
`analyze_economy()` takes the same keyword argument.  With it set, the engine

* reads only the observations that had been published by that day - the series
  are cut at the as-of date with a binary search, so nothing from the future
  can leak into a past reading;
* treats that day as its "now", so the calendar evidence is filtered the same
  way.

The same engine, fed only the data that existed on a given date, therefore
produces the reading as of that date.  `analytics/history.py` runs it over a
series of dates and returns one dated point each: the health score, its band,
the condition, the direction, the cycle position, the recession risk, the
confidence and the eight dimension scores.

### 3.2 What the series is, and what it is not

A recomputed point is a **model estimate over stored observations**: the hub's
own analytical framework, applied to the data as it stood on that date.  The
honesty rules that follow from that are absolute.

* It is **not an official history**.  Nothing here is a published statistic or
  an official determination, and the chart says so in its own subtitle.
* It is **not a revision of the data**.  The stored observations are not
  rewritten, re-dated or replaced by the recomputed readings.
* It is **never written back** over the stored observations.  The recomputed
  series is a derived view, and the database keeps only the evidence.

Every chart that draws the series carries the same statement in its subtitle:
*recomputed over the stored observations (model estimate, not an official
history)*.  The API carries it too, in `method_note`, and the series itself
carries a `describe()` label that names the method, the number of points, the
first and the last date.

### 3.3 The windows and the sampling

| Horizon | Window | Sampling |
|---|---|---|
| `3M`, `6M`, `1Y`, `3Y`, `5Y` | The horizon's own span, back from today | Monthly, at the month end |
| `MAX` | From `HISTORY_FLOOR`, 1995-01-01 | Quarterly, at the month end |

The **month end** is the sampling date and not the first of the month, because
the month end is the point at which that month's evidence is complete.

The full window starts in **1995** because that is where the stored evidence is
deep enough to normalise a reading: by then every monthly core series carries
at least a decade of history, so the trailing windows the engine reads are
full.  The series that begin later - the TIPS yield from 2003, the high-yield
credit spread from 2023 - are **reported as missing for the years before they
exist**, which lowers the coverage of those points rather than being papered
over with a proxy.

### 3.4 The document carries the same series

The charts in the printed document are the terminal's own figures, so the
document carries the recomputed series and the screen carries the recomputed
series, point for point.  There is one history, and both show it.

The recomputation is **not** eager: it is memoised by (database, start date,
sampling step, end date, newest observation date), so a new observation changes
the last point and the series is never served stale, while an unchanged
database is recomputed only once.

Full description of the method:
[`methodology.md`](methodology.md) §9.

---

## 4. What is in the document

| Section | Contents |
|---|---|
| Cover | The verdict cells, the generation stamp, the series and observation counts, the database, and the notice that every reading is an analytical construct of this platform. |
| Contents | Seven sections with working internal links. |
| **1. The decision** | What is true now, what it rests on, what to watch, the ranked risk table, the executive assessment. |
| **2. Economic performance: past and present** | The recomputed health-score history chart, the recomputed dimension-trends chart, and the eight dimension cards with their evidence, their framework and their citations. |
| **3. The USD economy and the scarcity effect** | What is carrying the dollar, the scarcity drivers as observed, the confirmation from the price, the four pillars of the regime, and the four USD charts. |
| **4. Prices, surprises and the release calendar** | The surprise history, the releases that have landed, what is scheduled. |
| **5. Data health and what cannot be assessed** | The framework coverage table - which framework needs which series, and which of them the terminal holds - and the engine's own data notes. |
| **6. The analytical basis** | The two textbooks, the observe-compare-conclude discipline, and every framework with the pages it comes from. |
| **7. Method, sources and how to reproduce this document** | The sources, the modules, the command, and the notice that the readings are not official determinations. |

---

## 5. The scarcity effect in the USD economy

### 5.1 The question

The dollar's price is set by two forces.  The first is **fundamentals**: what the
United States economy is doing - growth, inflation, employment - which is what
the regime engine already scores.  The second is **scarcity**: how much dollar
liquidity the world has to work with.  When dollars are scarce - funding
stress, real yields that make holding dollars attractive, a thin supply of
dollar money - the dollar appreciates *regardless* of what the US economy is
doing, and that premium is a liquidity phenomenon which tends to reverse once
conditions ease.

A strong dollar is therefore **not, by itself, a vote on the US economy**, and
the scarcity read says which of the two forces is carrying it.

### 5.2 The drivers

| Driver | Series | How it is read |
|---|---|---|
| National financial conditions | `NFCI` | Standardised: **zero is average conditions**, so the level itself is the reading. |
| St. Louis Fed financial stress | `STLFSI4` | Standardised the same way: zero is no stress. |
| 10Y real yield | `DFII10` | A higher real return is the carry demand for dollars; read against its own trailing history. |
| M2 growth | `M2SL` | **Inverted**: faster dollar money growth is abundant liquidity, not scarcity. |
| US high-yield credit spread | `BAMLH0A0HYM2` | A wide credit spread is stress, and stress makes holders hoard the safe currency. |

Each driver produces a **pressure** reading on 0–100, where 50 is that series'
own average over the reference window, and each is labelled *scarce*,
*tightening*, *neutral*, *easing* or *ample*.  The index is the weighted mean of
the drivers that are actually stored, and its coverage is reported.

Two corrections were made to this reading while it was built, and both matter:

* **Loose conditions are not scarcity.**  `NFCI` and `STLFSI4` are standardised
  around zero, so they are read against their **published zero**.  Reading them
  against their own trailing history instead would have turned a negative
  reading - conditions *looser* than average - into a scarcity signal.
* **The curve is not a scarcity driver.**  The 10Y-2Y spread was originally
  carried as one; it is not a stress marker in the way the credit spread is, so
  it was moved to the confirmation set, where it is reported as *inverted* or
  *not inverted*.

### 5.3 The price is confirmation, not cause

The dollar index, the broad dollar, gold and the curve are **kept out of the
index** and used as confirmation.  The index explains the price, so the price
cannot also be its own explanation.  Gold is the classic tell: a dollar and
gold rising together is a liquidity episode, not a growth episode.

### 5.4 The verdict

The scarcity leg is compared with the **fundamentals leg**, which is built from
the regime's growth, inflation and labour pillars.  The **liquidity pillar is
excluded**: it is the scarcity side, and counting it twice would let the
scarcity premium explain itself.

| Gap (scarcity − fundamentals) | Verdict |
|---|---|
| ≥ +10 | **Scarcity-led** |
| ≤ −10 | **Fundamentals-led** |
| in between | **Two-way** |

The read is judged against *Financial economics: present value, risk and
required return* (McConnell, ch. 37) - the price of an asset against the return
and the risk being priced - with *The dollar: fundamentals and the external
balance* (McConnell, ch. 41) as the contrast.

### 5.5 It travels with the regime

The scarcity read is computed **with** the regime and is attached to it as
`regime.scarcity`, so the dollar's call can never be quoted without saying what
is carrying it.  The attribution is deliberately **outside the score**: the
regime's liquidity pillar already carries `NFCI`, `STLFSI4`, `DFII10` and
`M2SL`, so adding the scarcity index to the score would count the same four
series twice.  A test asserts that the composite and the four pillar scores are
byte-for-byte unchanged by the attribution.

---

## 6. The honesty rules

* **No fabricated data.**  Every number in the document is one the engine
  already produced from the stored database.
* **No conclusion without evidence.**  A driver with no stored series is named
  in the notes and excluded from the index; the verdict falls back to a
  disclosed neutral midpoint rather than a manufactured one.
* **Thin series say so.**  A chart backed by fewer than five stored
  observations carries a caption stating how many observations it holds.
* **No raw Markdown.**  The narrative's emphasis markers become real
  typography.
* **The document is not an official determination.**  The health score, the
  condition labels, the cycle position, the recession risk, the regime score and
  the scarcity read are this platform's own analytical framework.
* **The history is a model estimate.**  The recomputed series is the hub's own
  framework applied to the data as it stood on each date.  It is not an
  official history, it is not a revision of the stored observations, and it is
  never written back over them.  Every chart that carries it says so in its
  own subtitle.

---

## 7. Verification

* `tests/test_decision_terminal.py` - 20 tests: the scarcity read observes
  before it concludes, is bounded and labelled, refuses to conclude without
  evidence, names the driver it did not find, does not read loose conditions as
  scarcity, excludes the liquidity pillar from the fundamentals leg, is judged
  against a framework, is serialisable; the terminal carries the whole output,
  every dimension carries its evidence and its citation, the document quotes the
  score the terminal shows, the contents is clickable, the document carries the
  scarcity read and its citations, the regime carries the attribution, the
  document states what is carrying the dollar, no raw Markdown reaches the page,
  and the terminal prints to PDF; the document can be saved to the Downloads
  folder and opened, a document that was never written is reported as missing
  rather than claimed, and the desktop window allows downloads.
* `tests/test_labour_payrolls.py` - 10 tests: payrolls are tracked, they reach
  both labour readings, the reading follows the change rather than the trending
  level, and the scarcity attribution never changes the regime score.
* `tests/test_history_recompute.py` - 13 tests: the as-of reading cannot see
  the future, the recomputed series carries a line rather than a single point,
  every point carries the eight dimensions, the chart axis carries dates
  rather than timestamps, the chart says how it was built, and the history never
  claims to be the stored assessments.
* `tests/test_web_terminal.py` - 17 tests: the web terminal answers on every
  route, the front end and its assets are served, the analyst scene is served,
  a path that climbs out of the asset roots is refused, and the printable
  document is downloaded as a PDF.
* `scripts/probe_pdf_pipeline.py` - proves the print pipeline: A4 geometry,
  internal links, embedded images.

### Known limitations

* The document is **built on demand**, not eagerly, so the app stays fast.  The
  first build takes a few seconds (chart export dominates).
* The PDF is rendered by the locally installed browser.  Without Chrome or Edge
  the document is unavailable, and the app says so rather than offering a
  broken download.
* The charts are rasterised at print resolution; they are photographs of the
  terminal's figures, not vector drawings.
* The recomputed history is only as good as the stored evidence.  A database
  that was seeded from fixtures, or a series that starts late, produces a
  series that is thin at the start; that is reported as missing coverage rather
  than as an extrapolated reading.
* The desktop shell starts the terminal's own web server, which reads the code
  once at start-up.  A running window does **not** pick up code changes.
  After changing the app, close the Economist Hub window and reopen it from the
  desktop shortcut.
