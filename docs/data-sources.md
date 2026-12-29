# Data sources and provenance

Every number the terminal shows can be traced back to a stored observation, a
release event or a market quote.  This document is the source of truth for
*where the data comes from*, *how fresh it is* and *what kind of number it is*.

## 1. Provenance tiers

The platform classifies every observation so a reader always knows what kind of
number is on screen.

| Tier | Meaning | Examples |
|---|---|---|
| `official` | Published by a statistical agency | All FRED series (BLS, BEA, Federal Reserve) |
| `preliminary` | First estimate of a release | A calendar `actual` printed for the first time |
| `revised` | A later vintage of a published estimate | A FRED observation whose value changed between vintages |
| `market` | Market-derived quote | DXY, UUP, EUR/USD, Treasury yields, gold |
| `forecast` | Consensus or expectation | The `forecast` column of a calendar event |
| `calculated` | Model output | Economic health score, USD regime score, surprise, the recomputed history |
| `simulated` | Fixture / demonstration data | Everything under `data/fixtures/` when running with `--offline` |

## 2. Official macro series (FRED)

Source: <https://api.stlouisfed.org/fred> — key via the `FRED_API_KEY`
environment variable.  Ids are verified against the official catalog by
`scripts/verify_series.py`; **an id that does not resolve is never silently
replaced by a similar series**.

### Core macro layer

| Series | Title | Units | Frequency | Used for |
|---|---|---|---|---|
| `M2SL` | M2 Money Supply | USD bn | Monthly | Liquidity & FX pillar |
| `FEDFUNDS` | Effective Federal Funds Rate | % | Monthly | Policy stance, neutral-rate gap |
| `DFF` | Federal Funds Rate (daily) | % | Daily | Real-time policy signal |
| `UNRATE` | Unemployment Rate | % | Monthly | Labor pillar, recession risk |
| `CPIAUCSL` | CPI, All Urban Consumers | Index 1982-84=100 | Monthly | Inflation pillar |
| `PCEPILFE` | Core PCE Price Index | Index 2017=100 | Monthly | Inflation pillar |
| `PCEC96` | Real Personal Consumption Expenditures | USD bn (chained 2017) | Monthly | Growth + consumer dimensions |
| `GDPC1` | Real GDP | USD bn (chained 2017) | Quarterly | Growth dimension, cycle position |
| `GCEC1` | Real Government Consumption & Investment | USD bn (chained 2017) | Quarterly | Fiscal dimension |
| `NETEXC` | Real Net Exports | USD bn (chained 2017) | Quarterly | Growth + external dimension |
| `RBUSBIS` | Real Broad Dollar Index | Index 2020=100 | Monthly | Real FX positioning |
| `DTWEXBGS` | Nominal Broad Dollar Index | Index Jan-2006=100 | Daily | Nominal FX positioning |
| `DGS2` | 2-Year Treasury Yield | % | Daily | Policy expectations, curve |
| `DGS10` | 10-Year Treasury Yield | % | Daily | Term premium, curve |

### Extended economic layer

| Series | Title | Units | Frequency | Dimension |
|---|---|---|---|---|
| `CPILFESL` | Core CPI | Index 1982-84=100 | Monthly | Inflation |
| `PCEPI` | Headline PCE Price Index | Index 2017=100 | Monthly | Inflation |
| `PPIACO` | PPI, All Commodities | Index 1982=100 | Monthly | Inflation |
| `PSAVERT` | Personal Saving Rate | % | Monthly | Consumer |
| `UMCSENT` | U. Michigan Consumer Sentiment | Index 1966Q1=100 | Monthly | Consumer |
| `RSXFS` | Advance Retail Sales | USD mn | Monthly | Consumer |
| `DSPIC96` | Real Disposable Personal Income | USD bn (chained 2017) | Monthly | Consumer |
| `INDPRO` | Industrial Production | Index 2022=100 | Monthly | Business |
| `TCU` | Capacity Utilization | % | Monthly | Business |
| `DGORDER` | Durable Goods Orders | USD mn | Monthly | Business |
| `AMTMNO` | Total Manufacturing New Orders | USD mn | Monthly | Business |
| `NEWORDER` | Nondefense Capital Goods Orders (ex-aircraft) | USD mn | Monthly | Business investment |
| `MANEMP` | Manufacturing Employment | thousands | Monthly | Business |
| `ICSA` | Initial Jobless Claims | count | Weekly | Labor (real time) |
| `PAYEMS` | All Employees, Total Nonfarm | thousands | Monthly | Labor (payrolls) |
| `REVOLSL` | Revolving Consumer Credit | USD mn | Monthly | Consumer credit |
| `CCLACBW027SBOG` | Credit Card Loans, All Commercial Banks | USD bn | Weekly | Consumer credit |
| `DRCCLACBS` | Credit Card Delinquency Rate | % | Quarterly | Consumer stress |
| `TDSP` | Household Debt Service / Disposable Income | % | Quarterly | Household balance sheet |
| `BOPGSTB` | Trade Balance | USD mn | Monthly | External sector |
| `MTSDS133FMS` | Federal Surplus or Deficit | USD mn | Monthly | Fiscal stance |
| `GFDEBTN` | Federal Debt: Total Public Debt | USD mn | Quarterly | Fiscal sustainability |
| `GDP` | Gross Domestic Product (nominal) | USD bn | Quarterly | Output level (annual growth) |
| `FYFSGDA188S` | Federal Surplus or Deficit, % of GDP | % of GDP | Annual | Fiscal stance |
| `GPDIC1` | Real Gross Private Domestic Investment | chained 2017 USD | Quarterly | Capital accumulation |
| `RKNANPUSA666NRUG` | Capital Stock (Penn World Table) | constant national prices | Annual | Capital stock and the TFP residual |
| `T10Y2Y` | 10Y minus 2Y Treasury | % | Daily | Yield-curve regime |
| `T10YIE` | 10Y Breakeven Inflation | % | Daily | Inflation expectations |
| `DFII10` | 10Y Real (TIPS) Yield | % | Daily | Real rate / gold relationship |
| `NFCI` | Chicago Fed National Financial Conditions Index | index | Weekly | Financial conditions |
| `STLFSI4` | St. Louis Fed Financial Stress Index | index | Weekly | Financial stability |
| `BAMLH0A0HYM2` | ICE BofA US High Yield OAS | % | Daily | Credit stress |
| `DPRIME` | Bank Prime Loan Rate | % | Daily | Credit conditions |
| `A191RL1Q225SBEA` | Real GDP % change | % | Quarterly | Growth momentum |

### ISM PMI - a deliberate exclusion

`ISM Manufacturing PMI` and `ISM Services PMI` are **not** available on FRED
under any current id (`NAPM`, `NAPMN`, `NAPMNO` all fail catalog validation,
and `ISRATIO` is the *inventories-to-sales ratio*, not ISM).  The platform
therefore consumes ISM PMI **through the release calendar** (the same channel
as any other print) rather than substituting a different series.  `MANEMP`,
`INDPRO`, `AMTMNO` and `TCU` are used as the manufacturing-activity proxies.

## 3. Release calendar

| Provider | Transport | Refresh | Notes |
|---|---|---|---|
| Forex Factory | Public weekly JSON feed | every poll | Live; `ff_calendar_nextweek.json` may 404 - handled |
| Investing.com | `INVESTING_API_URL` JSON → Apify actor → HTML scrape | every poll | Datacenter IPs receive HTTP 403; the connector falls back to the bundled fixture and logs it |

Both providers are normalised into one `calendar_events` row per real-world
release using canonical names plus a time tolerance
(`DEDUPE_TOLERANCE_MINUTES`, default 90).  `merged_sources` records every
provider that contributed.

## 4. Market proxies

| Proxy | Source symbol | Provider chain |
|---|---|---|
| DXY | `DX-Y.NYB` (ICE US Dollar Index) | Yahoo chart API → Stooq → fixture |
| UUP | `UUP` | Yahoo → Stooq → fixture |
| EUR/USD | `EURUSD=X` (inverse USD) | Yahoo → Stooq → fixture |
| USD/JPY | `JPY=X` | Yahoo → Stooq → fixture |
| GBP/USD | `GBPUSD=X` | Yahoo → Stooq → fixture |
| Gold | `GC=F` | Yahoo → Stooq → fixture |
| 2Y yield | `2YY=F` | Yahoo → Stooq → fixture |
| 10Y yield | `^TNX` | Yahoo → Stooq → fixture |

Every quote stores `value`, `prev_close`, `as_of` and `source`.  The terminal
computes the age of each quote and **never presents a stale quote as
real-time** - feeds older than three days are listed under "unavailable or
stale market feeds" with their last observation date.

### 4.1 Daily market history

The quotes are the *now*; the annual regime panel needs the *path*.  The
`market_history` table holds the daily closes for the dollar index and for
gold, keyed by `(symbol, proxy_for, obs_date)` with the close and its source.
It is backfilled with `--mode history --history-years N` and refreshed in a
trailing window afterwards; it is deliberately **not** part of `--mode all`,
so a routine run never pulls years of history.

## 5. Refresh cadence

| Layer | Cadence | Mode |
|---|---|---|
| FRED macro + economic series | every 15 minutes on the short window, plus a full pull daily | `--mode macro --fast` / `--mode macro` |
| Release calendar | every 1-5 minutes during US release windows, hourly otherwise | `--mode calendar` |
| Market proxies | every 5 minutes | `--mode market` |
| Market history (daily closes) | on demand, then a trailing window | `--mode history` |

The **fast refresh** re-requests a short window of each stored series
(`FRED_FAST_LOOKBACK_DAYS`, 30 days by default).  It finds every new print
and every revision of the recent past at a fraction of the traffic of a full
pull, which is what makes a fifteen-minute cadence affordable.  A series that
publishes less often than the window - quarterly GDP, annual debt - has
nothing inside it; that is not a failure, and its stored observations stay as
they are until the daily full pull re-reads them.

The terminal repaints itself when the stored evidence moves, and every
reading carries the stamp of the source it came from - see
[`data-freshness.md`](data-freshness.md).

## 6. Revision handling

`macro_series` is keyed by `(series_id, obs_date, vintage_date)`.

* A first observation is stored with the vintage of the day it was seen.
* A changed value is stored as an **additional** row with a new vintage - the
  original estimate is never overwritten.
* An unchanged value is not rewritten, so daily runs do not duplicate history.

Routine syncs pull a trailing window (`FRED_HISTORY_LOOKBACK_DAYS`, default
120) to stay fast.  A complete revision audit requires
`--full-history`, which re-reads the entire series and compares every
observation against the stored vintages.

## 7. Offline / demonstration mode

`python pipelines/sync_hub.py --mode all --offline` uses the bundled fixtures
in `data/fixtures/`.  Fixture-sourced values are tiered `simulated` and the
terminal labels them accordingly, so a demo run can never be mistaken for a
live reading.
