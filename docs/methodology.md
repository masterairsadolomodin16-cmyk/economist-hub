# Economic Methodology

How the Economist Hub turns stored observations into an assessment of the
United States economy.

> **These are analytical constructs, not official statistics.** The health
> score, the condition labels, the cycle position and the recession risk are
> this platform's own framework. They are not government determinations, they
> are not NBER recession dating, and they must not be quoted as such.

Source of truth: [`analytics/economic_condition.py`](../analytics/economic_condition.py).
Every number the terminal shows is reproducible by running that module against
the same database.

---

## 1. The Economic Health Score

### 1.1 Eight dimensions

The score is the weighted average of eight dimension scores, each on a 0–100
scale where **50 is neutral** (neither supporting nor restraining activity).

| Dimension | Weight | Primary evidence |
|---|---:|---|
| Economic Growth | 20 % | GDPC1, A191RL1Q225SBEA, PCEC96, GCEC1, NETEXC, INDPRO, growth surprises |
| Labor Market | 20 % | UNRATE, PAYEMS, ICSA, MANEMP, DRCCLACBS, payroll/wage surprises |
| Inflation | 15 % | CPIAUCSL, PCEPILFE, CPILFESL, PCEPI, PPIACO, price surprises |
| Consumer Conditions | 15 % | PCEC96, RSXFS, DSPIC96, PSAVERT, UMCSENT, consumption surprises |
| Business Conditions | 10 % | INDPRO, TCU, AMTMNO, DGORDER, NEWORDER, MANEMP, ISM/PMI surprises |
| Monetary & Financial | 10 % | FEDFUNDS (real), DGS2, DGS10, M2SL, DFII10 |
| Fiscal & External Trade | 10 % | MTSDS133FMS, GFDEBTN, GCEC1, BOPGSTB, NETEXC |
| Financial Stability | 10 % | T10Y2Y, NFCI, STLFSI4, BAMLH0A0HYM2, UNRATE, ICSA |

The specification's own weight table sums to 110 %. The weights are therefore
**normalised to 100 %** (`DIMENSION_WEIGHT_SPEC` → `DIMENSION_WEIGHTS`),
preserving the relative importance of every dimension rather than silently
dropping one. The normalisation is asserted by a unit test.

### 1.2 Bands

| Score | Band |
|---:|---|
| 90–100 | Excellent |
| 75–89 | Very Healthy |
| 60–74 | Healthy |
| 45–59 | Stable / Mixed |
| 30–44 | Weakening |
| 15–29 | Severely Weak |
| 0–14 | Critical |

### 1.3 From an observation to a normalised reading

Each indicator passes through four steps.

**Step 1 — derive a rate.** The raw series is converted into the rate that
carries the economic meaning. The lag follows the series' **own publication
frequency**, read off the observation dates rather than assumed:

| `kind` | Derivation |
|---|---|
| `yoy` | change over one year — 12 monthly or 4 quarterly observations |
| `qoq` | change over one quarter — 1 observation for a quarterly series |
| `mom` | change over one month |
| `diff_yoy` | absolute change over one year (used where a percentage change on a negative base would be meaningless, e.g. net exports) |
| `diff3m` | absolute change over three months (used for payroll employment, where the level trends and only the change has content) |
| `avg_y` | trailing one-year average of the level (removes the tax-filing seasonality from the Treasury print) |
| `avg_y_diff` | year-on-year change of that annual average (the annual deficit widening or narrowing) |
| `level` | the level itself |
| `policy` | the policy rate, converted to a real rate |

Getting the frequency right is not cosmetic. A "year on year" change computed
with a twelve-observation lag on a *quarterly* series is a three-year change;
before this was corrected, federal debt growth was being measured over three
years and real GDP's "quarter on quarter" over a full year.

**Step 2 — choose the anchor.** Each indicator is measured against either an
economically meaningful reference or its own history:

| Anchor | Used for | Reference |
|---|---|---|
| Policy target | CPI, core PCE, core CPI, headline PCE | 2 % |
| Reference rate of expansion | Real GDP, consumption, industrial production, government consumption | 0.7 % a quarter for real GDP (≈2.8 % annualised); 1.5–2.0 % for the others |
| Zero | Net exports and the trade balance (the change should be positive) | 0 |
| Published reference point | 2s10s curve (inversion is the warning), NFCI (zero is normal), STLFSI4 (zero is no stress), high-yield spread (4 % is where credit bites) | as stated |
| Own trailing history | Volatile nominal series (retail sales, new orders, durable goods), money supply, credit delinquency, debt growth, all level indicators without a reference point | own average over the trailing window |

The anchor matters more than it looks. A steadily expanding economy has a
trailing average equal to its own trend, so measuring growth against its own
average alone scores *every* expanding economy as neutral. Growth is therefore
measured against a reference rate of expansion, and inflation against the
target the Federal Reserve actually sets.

**Step 3 — scale and clip.** The deviation from the anchor is divided by the
indicator's `scale` — the deviation that counts as a full reading — clipped to
[−1, +1] and multiplied by the indicator's `polarity` (+1 when higher is
stronger, −1 when higher is weaker). A `scale` for an anchored indicator is a
tolerance around that anchor (1.5 percentage points for the 2 % inflation
target); for an own-history indicator it is roughly two standard deviations of
the derived series.

**Step 4 — blend, weight and shrink.**

* Correlated indicators share one voice. Real GDP and its published growth rate
  are the same aggregate, so they are averaged inside a correlation group
  before the group is weighted (`CORRELATION_GROUPS`). A correlated set cannot
  dominate a dimension.
* The dimension score is `50 + 50 × blended × shrink`, where
  `shrink = 0.5 + 0.5 × coverage` and `coverage` is the share of the
  dimension's indicators that produced a reading. A dimension built on one
  strong indicator is therefore pulled towards neutral and can never print an
  extreme 0 or 100.
* The health score is `Σ weight × dimension score`.

### 1.4 Missing data

A missing series is **never** imputed and **never** silently dropped from the
disclosure. It is listed by name in the dimension's `missing` field, it lowers
that dimension's coverage and confidence, and it is written into the
assessment's `data_notes`. The dimension's confidence is the weighted average
of the eight dimension confidences, so a sparse database produces a low
overall confidence rather than a false precision.

---

## 2. Level, direction and momentum

These are three separate fields and are never collapsed into one another.

* **Level** — the health score and the condition label. *Where the economy is.*
* **Direction** — `IMPROVING`, `STABLE`, `DETERIORATING` or `MIXED`. *Which
  way it is moving.*
* **Momentum** — the weighted average of the per-dimension score changes.
  *How fast.*

The direction is computed from the score change over **three observation
periods** (a less noisy horizon on monthly and quarterly data); the
per-dimension "change" column in the scorecards uses **one period**. A
dimension is improving when its score rose more than 1.5 points, deteriorating
when it fell more than 1.5, mixed otherwise. The headline direction is
`IMPROVING` when only improving dimensions moved, `DETERIORATING` when only
deteriorating ones did, and `MIXED` when the weighted gains and losses
balance to within 0.4 points.

A strong economy that is slowing is reported as `STRONG` with the direction
`DETERIORATING` — not as weakness. A weak economy that is recovering is
reported as `RECOVERY` with the direction `IMPROVING`.

---

## 3. Condition classification

The eight condition labels are derived from the health score using the **same
thresholds as the health bands**, so the label can never contradict the band
printed beside it.

| Score | Condition | Band |
|---:|---|---|
| ≥ 90 | VERY STRONG | Excellent |
| 60–89 | STRONG | Very Healthy / Healthy |
| 55–59 | STABLE | Stable / Mixed |
| 45–54 | MODERATELY WEAK | Stable / Mixed |
| 30–44 | WEAKENING | Weakening |
| 15–29 | SEVERE WEAKNESS | Severely Weak |
| 0–14 | RECESSIONARY CONDITIONS | Critical |
| any, improving and score < 45 | RECOVERY | Weakening or worse |

Each dimension also carries its own classification vocabulary (for example
growth: *Strong Expansion, Moderate Expansion, Slowing Growth, Stagnation,
Contraction, Recovery*; inflation: *Inflation Accelerating, Inflation
Elevated, Inflation Stabilizing, Disinflation, Price Stability,
Deflationary Pressure*). The dimension label is refined with the momentum:
inflation above target but flat is *Elevated*, not *Accelerating*.

---

## 4. Economic cycle classification

The cycle position combines the growth dimension with the weighted momentum
and the labour market.

| Condition | Label |
|---|---|
| growth < 40 and momentum < 0 | Contraction |
| growth < 45 and momentum > 0.5 | Economic Trough (labour < 50) or Recovery |
| growth ≥ 55, momentum < −1 and inflation ≥ 55 | Late-Cycle Expansion |
| growth ≥ 60, momentum > 0 and labour ≥ 55 | Early Expansion |
| growth ≥ 48 and momentum < −1 | Economic Slowdown |
| growth ≥ 52 | Mid-Cycle Expansion |
| otherwise | Economic Slowdown |

The supporting dimension scores are carried in the assessment so the
classification can be inspected rather than taken on trust. **A single
negative GDP quarter does not produce a recession call** — the engine never
labels a cycle position "recession", and the recession-risk model below is
separate and multi-indicator.

---

## 5. Recession risk

Recession risk is a **multi-indicator** score, never a single-indicator call.
Each trigger contributes:

| Trigger | Contribution |
|---|---:|
| 2s10s curve inverted | 22 |
| Financial stress index above zero | 18 |
| High-yield spread above 4 % | 14 |
| Financial conditions tight (NFCI > 0) | 12 |
| Unemployment above 4.6 % | 12 |
| Initial claims above 260 000 | 12 |
| Growth dimension below 42 | 16 |
| Labour dimension below 45 | 14 |
| Business dimension below 42 | 10 |

Total ≥ 55 → **HIGH**; ≥ 35 → **ELEVATED**; ≥ 18 → **MODERATE**; otherwise
**LOW**.

When fewer than three of the risk indicators are stored, the assessment
returns **`DATA LIMITED`** rather than a reassuring low reading, and says so in
the data notes. An inverted yield curve on its own is one trigger among nine.

---

## 6. USD fundamental implication

The fundamental bias for the dollar is derived from the four dimensions that
carry the most direct currency content — growth, inflation, labour and
monetary policy — and reported as `SUPPORTIVE`, `NEUTRAL` or `UNFAVOURABLE`
with a per-dimension contribution so the reader can see what drove it. The
bias is explicitly separated from **observed FX market movements**: the
cross-asset module reports divergence between the two rather than reconciling
them (see [`regime-scoring.md`](regime-scoring.md) §5).

### 6.1 The scarcity leg of the dollar

A strong dollar is **not, by itself, a vote on the US economy**. It can also be
a scarcity premium: a liquidity phenomenon that builds while funding is tight
and reverses when it eases. `analytics/usd_scarcity.py` reads the scarcity leg
of the dollar and compares it with the fundamentals leg, so the dollar's call
is always published with the answer to *what is carrying it*.

The scarcity index is built from five drivers — the national financial
conditions index, the St. Louis Fed financial stress index, the 10-year real
yield, M2 growth (read the other way round) and the US high-yield credit
spread — each producing a pressure reading on 0–100, where 50 is that series'
own average. The two standardised indices are read against their **published
zero**, because loose conditions are abundant liquidity, not scarcity. The
price — the dollar index, the broad dollar, gold and the curve — is kept out of
the index and used as **confirmation**.

The fundamentals leg is built from the regime's growth, inflation and labour
pillars. The **liquidity pillar is excluded**: it is the scarcity side, and
counting it twice would let the scarcity premium explain itself. A gap of ten
points or more decides the verdict — *Scarcity-led*, *Fundamentals-led* or
*Two-way*.

The read is attached to the USD regime as an **attribution** (`regime.scarcity`),
not as an input to the score: the regime's liquidity pillar already carries the
same four scarcity drivers, so adding the index to the score would count them
twice. Full description: [`decision-terminal.md`](decision-terminal.md) §5.

---

## 7. The Economic Executive Assessment

The narrative is generated by a **deterministic local engine**
(`EconomyConditionEngine._executive_summary`) from the computed assessment
object. It is not written by a language model and it contains no figure that
is not present in the object it summarises.

Ten fixed sections, always present, always in this order:

1. OVERALL ECONOMIC CONDITION
2. ECONOMIC GROWTH
3. INFLATION ENVIRONMENT
4. EMPLOYMENT CONDITIONS
5. CONSUMER HEALTH
6. BUSINESS ENVIRONMENT
7. FEDERAL RESERVE & MONETARY POLICY
8. ECONOMIC RISKS
9. ECONOMIC OUTLOOK
10. USD FUNDAMENTAL IMPLICATION

The rules that keep it honest:

* Every number quoted is the computed score, rounded as displayed.
* The reading is taken from the dimension objects, so the narrative cannot
  drift from the scorecards.
* Where indicators disagree, the disagreement is stated rather than averaged
  away.
* Where data is missing, the limitation is stated in the same breath as the
  conclusion.
* The narrative never describes a healthy but slowing economy as being in
  recession.

An optional LLM may be used to *rephrase* the text. It may not introduce a
fact, a figure or a conclusion that is not already in the deterministic
output.

### 7.1 Provenance tiers

Every stored observation carries a tier so the terminal can distinguish what
kind of number it is showing (`analytics/data_quality.py`):

| Tier | Meaning |
|---|---|
| `official` | published by the statistical agency (FRED / BEA / BLS) |
| `preliminary` | first print, subject to revision |
| `revised` | a later vintage of the same period |
| `market` | derived from market prices (DXY, yields, gold) |
| `forecast` | a consensus or model estimate |
| `calculated` | computed by this platform from official data |
| `simulated` | demonstration data — never present in a production database |

The tier of every tracked series is persisted in `indicator_meta` and is
visible in the Data Health view.

---

## 8. The analytical basis: observe, compare, conclude

Every reading above is judged against a **framework** — a question, a mechanism,
a set of rules and a list of the series it needs — distilled from two reference
textbooks held in the repository (`reference/textbooks/`) and recorded in
`reference/frameworks/frameworks.json`. The full description of the library,
the index and the catalogue is in [`reference-library.md`](reference-library.md);
this section states how the basis enters the assessment.

The discipline has three steps, and each is enforced in code rather than
described in prose (`analytics/frameworks.py`):

| Step | Requirement | Enforcement |
|---|---|---|
| **Observe** | The series, value, observation date and source are stated before the assessment. | `ground()` returns `assessable=False` and a "cannot be assessed" verdict when there are no observations; `_refine_conditions()` leaves a dimension with no signals unlabelled, so a conclusion is never attached to an unobserved dimension. |
| **Compare** | Each observation is placed against the reference point the framework names — the policy target, the reference rate of expansion, a previous turning point, or the series' own trailing history — and the reference used is stated with the reading. | Each observation carries the comparison in its `detail`, and the executive text reproduces it. |
| **Conclude** | Only then is the reading classified, and the classification is labelled as this platform's own analytical framework. | Every dimension section states *Observed first: …* and then *Judged against &lt;framework&gt; (&lt;citation&gt;), which asks: &lt;question&gt;*. |

Consequences for the assessment:

* Each `DimensionScore` carries the framework that judged it and the evidence it
  was judged on (`framework`, `evidence`); the USD regime does the same for each
  of its four pillars.
* The **ANALYTICAL BASIS** section of the executive assessment collects the
  whole theoretical basis — every dimension's frameworks, rules and citations —
  in one place.
* A dimension whose required series are not stored is reported as *could not be
  assessed*, and the missing series are named.
* Where a framework asks for series that this dimension does not observe, the
  reading says so before the judgement.
* The **Data Health** view compares each framework's required series with the
  series the terminal holds, so a data gap is stated as the reading it
  prevents rather than as a bare missing-series count.

One rounding rule governs every score the terminal shows. The banner, the
dimension cards, the risk lines and the narrative all quote the same reported
value (`report_score()`), so a score can never read two ways on one screen.

---

## 9. The as-of reading and the recomputed history

### 9.1 Reading the economy as of a date

The engine can be asked for the economy **as it stood on a given date**.
`EconomyConditionEngine.__init__` takes an `as_of` date and
`analyze_economy()` takes the same keyword argument.  With it set, two things
change:

* **The evidence is cut at that date.**  `EconomyConditionEngine.history()`
  returns only the observations that had been published by the as-of day.  The
  rows are ordered by observation date, so the cut is a binary search rather
  than a scan, and nothing from the future can leak into a past reading.
* **The engine's "now" is that date.**  The calendar evidence - the releases
  that had landed - is filtered the same way, so a past reading is not given
  the benefit of a release that had not been published yet.

Everything else is unchanged.  The same normalisation, the same weights, the
same bands and the same labels are applied; only the evidence window moves.

### 9.2 The recomputed series

`analytics/history.py` runs the engine over a series of dates and returns one
dated point each - the health score, its band, the condition, the direction,
the cycle position, the recession risk, the confidence and the eight dimension
scores.  The series is what the history charts draw.

The details of the computation:

| Rule | What it does |
|---|---|
| **The evidence is read once.** | `load_cache()` reads every series the engine uses and keeps the last 400 observations of each, so a series of dates does not re-read the database for every date. |
| **The series is memoised.** | The memo key is (database, start date, sampling step, end date, newest observation date).  A new observation changes the last point, so the stamp is part of the key and the series is never served stale. |
| **The short horizons are sampled monthly.** | `3M`, `6M`, `1Y`, `3Y` and `5Y` are sampled at the end of each month, which is the point at which that month's evidence is complete. |
| **The full window is sampled quarterly.** | `MAX` runs from `HISTORY_FLOOR`, 1995-01-01, and is sampled every three months, because a reading recomputed for every month of thirty years costs more than the chart is worth. |

### 9.3 What the series is, and what it is not

A recomputed point is a **model estimate over stored observations**: this
platform's own analytical framework, applied to the data as it stood on that
date.  Three things follow, and they are absolute.

* It is **not an official history**.  It is not a published statistic, and it
  is not a determination by any statistical agency or any official body.
* It is **not a revision of the data**.  The stored observations are not
  rewritten, re-dated or replaced; the recomputed series is a derived view.
* It is **never written back** over the stored observations.  The database
  keeps the evidence and nothing else.

The interface states this.  Every chart that draws the series carries the
subtitle *recomputed over the stored observations (model estimate, not an
official history)*, the API returns the same statement in `method_note`, and
the series itself carries a `describe()` label naming the method, the number
of points and the date range.

### 9.4 The 1995 floor and the series that begin later

The full window starts in **1995** because that is where the stored evidence is
deep enough to normalise a reading.  By then every monthly core series carries
at least a decade of history, so the trailing windows the engine reads are
full and the normalisation is not being made on a handful of observations.

Two of the tracked series begin later: the 10-year real yield from 2003 and
the high-yield credit spread from 2023.  Before those dates they **do not
exist**, and the series says so - the dimension that depends on them reports
the missing series by name, which lowers the coverage of that point and pulls
the dimension towards neutral through the shrink in §1.3.  A missing series is
never imputed, proxied or back-filled to make a chart look complete.

---

## 10. Validation

* `tests/test_economic_condition.py` — 26 tests: the eight dimensions are
  always evaluated, the bands are consistent with the score, the condition and
  the direction are independent, thin evidence cannot produce an extreme score,
  the narrative contains every required section, the risks are ranked and
  traceable, and the USD bias is derived from the dimensions.
* `tests/test_end_to_end.py` — the thirteen-step release scenario, including
  the check that a strong-but-slowing economy is not labelled weak.
* `scripts/verify_series.py` — validates every FRED identifier against the
  official catalog before it is used.
* `tests/test_frameworks.py` — the guard on the reference library: every chapter
  indexed with an openable page, every dimension covered by a framework, every
  citation resolving to a real chapter, section or feature at the page the
  index gives it, and no grounding reaching a conclusion without evidence.
* `tests/test_decision_terminal.py` — the guard on the Decision Terminal and
  the scarcity read: the read observes before it concludes, refuses to
  conclude without evidence, does not read loose conditions as scarcity, and
  the printed document carries the whole output with its citations.
* `tests/test_labour_payrolls.py` — the guard on the payroll reading: the
  series is tracked, it reaches both labour readings, the reading follows the
  change rather than the trending level, and the scarcity attribution never
  changes the regime score.
* `tests/test_history_recompute.py` — the guard on the recomputed series: the
  as-of reading cannot see the future, a later as-of date sees more evidence,
  the series is a series rather than a single point, every point carries the
  eight dimensions, the chart axis carries dates rather than timestamps, the
  chart says how it was built, and the history never claims to be the stored
  assessments.
* `tests/test_web_terminal.py` — the guard on the web terminal: every route
  answers, the front end and the analyst scene are served, a path that climbs
  out of the asset roots is refused, and the printable document is downloaded
  as a PDF.

### Known limitations

* The reference rate of expansion (0.7 % a quarter for real GDP) is a
  conventional estimate, not a published statistic; it is configurable.
* The neutral *real* policy rate is set at 1.0 %. Estimates of the natural
  rate vary widely, so the monetary dimension is sensitive to this assumption.
* Capacity utilisation, sentiment and the saving rate are level indicators
  measured against a 12-month path; a structural break in any of them will
  read as a large move.
* Payroll employment is read as the three-month change against its own
  ten-year path, because the level of employment trends and the absolute
  number of jobs added has no published benchmark. A labour market that shrinks
  at a constant rate therefore reads as *stable pace* rather than as a
  contraction; the unemployment rate and the claims series are what carry the
  level.
* The health score weights are the specification's, normalised. They are not
  estimated from data and they are not claimed to be optimal.
* The recomputed history is a **model estimate**, not an official history, and
  it is only as good as the stored evidence. A database seeded from the
  bundled fixtures produces a thin series; a series that begins late is
  reported as missing before its first observation rather than extrapolated
  backwards.
