# USD Regime Scoring & Cross-Asset Methodology

How the Economist Hub scores the fundamental outlook for the US dollar, and
how it compares that fundamental view with what the market is actually doing.

Source of truth: [`analytics/usd_regime.py`](../analytics/usd_regime.py) and
[`analytics/cross_asset.py`](../analytics/cross_asset.py).

---

## 1. Two scales, one set of numbers

The regime engine publishes two scales built from exactly the same
underlying readings, so they can never disagree:

| Scale | Range | Neutral | Where |
|---|---|---|---|
| Legacy | 0 … 100 | 50 | `pillar.score`, `report.composite` |
| Regime | −100 … +100 | 0 | `pillar.regime_score`, `report.regime_score` |

The mapping is exact and invariant:

```
regime_score = 2 × (score − 50)          # and therefore  regime_score = 100 × blended
```

The legacy scale is unchanged since the first release because the dashboard
badge and the existing test suite depend on it. The regime scale is the one
quoted in the specification.

---

## 2. The four pillars

| Pillar | Weight | Core inputs |
|---|---:|---|
| Growth | 30 % | GDPC1, PCEC96, GCEC1, NETEXC, ISM/PMI surprises |
| Inflation | 30 % | CPIAUCSL, PCEPILFE, CPI/PCE surprises |
| Labor | 20 % | UNRATE, PAYEMS, payroll and claims surprises |
| Liquidity, Monetary & FX | 20 % | M2SL, FEDFUNDS, DFF, DGS2, DGS10, RBUSBIS, DTWEXBGS, DXY |

Each pillar classifies its own inputs:

* **Growth** → Expansion, Deceleration, Contraction, Recovery
* **Inflation** → Inflation acceleration, Disinflation, Stabilisation, Deflationary pressure
* **Labor** → Strength, Cooling, Deterioration, Stabilisation
* **Liquidity** → Restrictive, Neutral, Accommodative, Liquidity expansion, Liquidity contraction

The pillar score is `50 + 50 × blended`, where `blended` is the weighted mean
of the *available* signals in that pillar.

---

## 3. Normalisation

Every signal is normalised to −1 … +1 before it enters a pillar.

* **Rate signals** (growth rates, inflation rates, money supply growth) are
  measured against the indicator's own trailing history or, where an anchor
  exists, against that anchor — the 2 % inflation target, a reference rate of
  expansion for growth. The scale is the deviation that counts as a full
  reading. See [`methodology.md`](methodology.md) §1.3 for the shared
  normalisation contract.
* **Level signals** (the federal funds rate against the neutral rate, the
  broad dollar index, the yield curve) are measured against their own
  trailing distribution.
* **Payroll signals** read the three-month change in non-farm payroll
  employment on two axes, and average them: the **level** of that change
  against zero (jobs added are strength, jobs shed are weakness, ±500 K a
  quarter is a full-range reading) and the **pace** against the same change's
  own trailing history (is hiring running above or below its recent norm).
  The *level* of payroll employment is never read directly: it trends upward,
  so its z-score is always positive and would make every growing economy look
  hawkish.
* **Calendar surprises** enter the pillars as normalised surprises:
  `(actual − forecast) / historical surprise standard deviation`, with the
  indicator's polarity applied. A payrolls beat is hawkish; a higher
  unemployment rate is dovish. Polarity is configurable — see §6.
* **Market quotes** (DXY, EUR/USD, USD/JPY, gold, the two Treasury yields) are
  market-derived and are always labelled as such.

---

## 4. Missing data, coverage and confidence

A signal whose series is absent is marked `available = False` and contributes
nothing. **No value is ever fabricated.**

* **Pillar coverage** is the share of *core* signals that are available, so
  the optional Phase-2 series can never dilute the coverage of an otherwise
  complete pillar.
* **Report coverage** is the weight-weighted average of the four pillar
  coverages.
* **Breadth** is available signals divided by expected signals.
* **Freshness** is 1.0 while the newest observation is at most 7 days old,
  decaying linearly to 0.0 at 180 days, and 0.5 when the age of the data
  cannot be determined.

```
confidence = 0.45 × coverage
           + 0.30 × freshness
           + 0.25 × breadth
```

When the report coverage falls below **50 %** the report is flagged
`insufficient_data = True`, the confidence is **capped at 0.40**, and a note
states the limitation. A thin dataset never produces a confident-looking
score.

---

## 5. Regime labels, transitions and history

| Regime score | Label |
|---:|---|
| ≥ +80 | Extremely Bullish USD |
| ≥ +50 | Strongly Bullish USD |
| ≥ +25 | Moderately Bullish USD |
| ≥ +10 | Mildly Bullish USD |
| −10 … +10 | Neutral |
| −25 … −10 | Mildly Bearish USD |
| −50 … −25 | Moderately Bearish USD |
| −80 … −50 | Strongly Bearish USD |
| ≤ −80 | Extremely Bearish USD |

Transitions compare the current label with the last row of the
`regime_history` table. That table is owned by the persistence layer and may
not exist yet, so it is read defensively — inside `try`/`except` and by
inspecting `PRAGMA table_info`. When it is missing the engine reports "no
prior regime recorded" and no transition.

Every regime can be persisted with `db.record_regime(...)`, which is what
builds the historical regime timeline and the transition alerts.

### 5.1 The timeline is the stored record, not a recomputation

The **USD regime timeline** chart is drawn from the stored regime snapshots -
the rows `db.record_regime(...)` has written, one per run.  It is *not*
recomputed over the stored observations the way the economic condition history
is, and the two histories are not interchangeable.

The reason is that the regime is a **call**, not a measurement.  A recomputed
regime would be the framework's own reading of the past applied to the
evidence of the past, and presenting that as the regime's own history would
blur the line between what the platform recorded and what it infers.  So the
timeline says what was actually recorded, and where there is no stored
snapshot it says that there is none yet.

Full description of the recomputed condition history:
[`decision-terminal.md`](decision-terminal.md) §3.

### 5.2 The scarcity attribution

The regime is published with the answer to *what is carrying the dollar*.
`analytics/usd_scarcity.py` reads the scarcity leg — financial conditions,
financial stress, the real yield, dollar money growth and the credit spread —
and compares it with a fundamentals leg built from the growth, inflation and
labour pillars. The verdict is *Scarcity-led*, *Fundamentals-led* or
*Two-way*.

The attribution travels **inside** the report as `regime.scarcity`, so the
dollar's call cannot be quoted without it, but it is deliberately **outside the
score**: the liquidity pillar already carries `NFCI`, `STLFSI4`, `DFII10` and
`M2SL`, so adding the scarcity index to the composite would count the same
four series twice. A test asserts that the composite and the four pillar
scores are unchanged by the attribution.

The scarcity read is therefore an **attribution on the regime** — an
explanation of what is behind the score — and never part of the score itself.
A regime score quoted without its attribution would be a number with no stated
basis; a regime score quoted with the scarcity index folded into it would be a
number that counts the same evidence twice.

Full description: [`decision-terminal.md`](decision-terminal.md) §5.

---

## 6. Surprise polarity

The surprise engine never assumes that a higher number is good for the
dollar. Each indicator has a registered polarity:

| Polarity | Meaning | Examples |
|---|---|---|
| `higher_hawkish` | a higher print is hawkish for USD | CPI, core PCE, PPI, payrolls, average hourly earnings |
| `higher_dovish` | a higher print is dovish for USD | Unemployment rate, initial jobless claims |
| `neutral` | inline, no directional call | retail sales, housing starts, durable goods |

Polarity is configurable at runtime through `set_polarity_overrides()` and
`polarity_for(name, overrides=...)`, so a deployment can re-map an indicator
without touching the code. The overrides are read at call time and never leak
between tests.

The surprise engine computes, in order:

1. **Raw surprise** — `actual − forecast`.
2. **Normalised surprise** — `(actual − forecast) / historical surprise
   standard deviation`, engaged only when at least two usable history points
   are supplied.
3. **Absolute and percentage surprise** — the percentage form is suppressed
   when the denominator is zero or when the base is negative and the ratio
   would be misleading.
4. **Historical percentile** — where this surprise sits in its own history.
5. **Magnitude** — negligible / moderate / large / extreme.
6. **Direction** — bullish USD, bearish USD, inline, neutral or pending.
7. **Confidence and reasoning** — a plain-language sentence naming the
   indicator, the surprise and the polarity that produced the call.

A missing forecast produces a neutral surprise, never a manufactured one.
An event with no actual is `pending`.

---

## 7. Cross-asset intelligence

The cross-asset module answers a question the regime engine cannot: *does the
market agree with the fundamentals?* It reads the stored market quotes and
produces a report containing a market snapshot, the individual relationship
readings, detected divergences, any missing feeds with their last available
observation, and notes.

### 7.1 Tracked relationships

| Relationship | Question |
|---|---|
| USD vs Treasury yields | Are rate moves consistent with the dollar? |
| DXY vs the interest-rate differential | Is the dollar paying for its carry? |
| Gold vs real rates | Is the inflation hedge behaving? |
| USD vs inflation expectations | Are breakevens moving with the dollar? |
| USD vs monetary policy expectations | Is the front end pricing the same path? |
| Yield-curve regime | Is the curve inverted, flat or steep? |
| Cross-asset divergence | Are any two of the above contradicting each other? |
| Fundamental vs price divergence | **Are the macro fundamentals and the market price telling opposite stories?** |

### 7.2 Divergence detection

The module flags, among others:

* USD fundamentals bullish while DXY declines
* USD fundamentals bearish while DXY strengthens
* Gold rising despite rising nominal yields
* Treasury yields moving independently of inflation expectations

Each divergence is reported with a **possible** explanation. The module never
asserts causation — market reactions depend on expectations, positioning,
policy and the broader environment, and a correlation in one sample is not a
mechanism.

### 7.3 Honest labelling of market data

Market quotes are **not** macro fundamentals. The report marks every feed as
market-derived, and where a feed is unavailable it names the missing feed and
gives its last available observation rather than substituting a proxy or
carrying a stale value forward silently. Delayed data is never presented as
real-time data.

---

## 8. What the regime engine is not

* It is not a forecast of the DXY price.
* It is not a call on the next FOMC decision.
* It is not a backtested trading signal. No backtest is claimed here.
* It is a transparent, reproducible scoring of the stored macro evidence, and
  every input is traceable to a series id and an observation date.
* Its scarcity attribution is a **reading of what is behind the score**, not an
  additional driver of it.
