# XM Top 10 · Low-Spread Live Scanner

XM lists **1,666 symbols**. This scanner keeps the **ten** that a trader
actually wants to watch — the ones with the tightest spread and the deepest
liquidity — measures the trend behind each of them, and tells you which way
each one is leaning, **in Manila time**.

No login. No broker credentials. No spreadsheet.

```
┌───────────────────────────────────────────────────────────────────────────┐
│  XM Top 10 Scanner        ASIA       Source: public feed   13:24:07 PHT   │
├───────────────────────────────────────────────────────────────────────────┤
│  TOP 5 SETUPS TODAY                                                      │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐             │
│  │ GOLD    │ │ US500   │ │ EURUSD  │ │ BTCUSD  │ │ US100   │             │
│  │ 3,412.5 │ │ 6,204   │ │ 1.0842  │ │ 64,210  │ │ 21,880  │             │
│  │ BULLISH │ │ STRONG… │ │ NEUTRAL │ │ STRONG… │ │ BULLISH │             │
│  │ ▓▓▓▓░ 82│ │ ▓▓▓▓▓ 94│ │ ▓▓░░░ 31│ │ ▓▓▓▓░ 79│ │ ▓▓▓░░ 68│             │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘ └─────────┘             │
├───────────────────────────────────────────────────────────────────────────┤
│  #  XM Symbol  Live Price   24h%   Spread    1H Bias      Daily Bias  RSI │
│  1  GOLD       3,412.50     +0.42   Ultra-Low  BULLISH 82   BULLISH 71  58 │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## Why ten

XM's symbol list is long because XM lists everything: 518 forex crosses,
metals, indices, hundreds of equities across several exchanges, and a crypto
book that never closes. Almost none of it is worth a trader's attention
because almost none of it is *cheap to trade* — a wide spread turns a small
edge into a loss.

The shortlist is the ten instruments where the spread is tight enough to
trade and the liquidity is deep enough to get out of:

| # | Instrument | XM symbol | Data ticker | Category | Spread tier |
|---|---|---|---|---|---|
| 1 | Gold | `GOLD` | `GC=F` | Metals | Ultra-Low |
| 2 | US Tech 100 | `US100Cash` | `NQ=F` | Indices | Ultra-Low |
| 3 | S&P 500 | `US500Cash` | `ES=F` | Indices | Ultra-Low |
| 4 | EUR/USD | `EURUSD` | `EURUSD=X` | Forex | Ultra-Low |
| 5 | USD/JPY | `USDJPY` | `JPY=X` | Forex | Ultra-Low |
| 6 | Nvidia | `Nvidia` | `NVDA` | US Stocks | Low |
| 7 | Apple | `Apple` | `AAPL` | US Stocks | Low |
| 8 | Microsoft | `Microsoft` | `MSFT` | US Stocks | Low |
| 9 | Bitcoin | `BTCUSD` | `BTC-USD` | Crypto | Low (24/7) |
| 10 | Ethereum | `ETHUSD` | `ETH-USD` | Crypto | Low (24/7) |

All ten are present in XM's own symbol export, which is kept in
`data/xm_symbols.set` (re-encoded from XM's UTF-16 export to UTF-8 for the
repository; the loader reads either). The coverage check runs on every scan.

---

## Run it locally

One command, after the dependencies are in place:

```bash
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>.

To do it from a clean checkout in one line:

```bash
python -m venv .venv && .venv/Scripts/activate && pip install -r requirements.txt && uvicorn app:app --host 127.0.0.1 --port 8000
```

On macOS/Linux the activate line is `source .venv/bin/activate`.

### Or open it from the Economist Hub

The scanner is also a **view in the hub's terminal** — *XM Top 10 Scanner* in
the left rail. Start the terminal on your own machine and the hub finds the
scanner: it checks `XM_SCANNER_URL`, then port 8812, and starts one of its
own only if there is none. The view holds it live, with one scroll column
rather than two.

So the two ways to see it are the same page:

```bash
# the scanner on its own
cd xm_scanner && uvicorn app:app --host 127.0.0.1 --port 8812

# the hub, with the scanner inside it
python -m server.app --host 127.0.0.1 --port 8000
```

---

## Deploy it free from GitHub

### Render

1. Push this folder to GitHub (it lives at `xm_scanner/` in the
   *economist-hub* repository).
2. In Render: **New → Blueprint**, pick the repository, and set **Root
   Directory** to `xm_scanner`. Render reads `render.yaml` and wires the
   service up: `pip install -r requirements.txt`, then
   `uvicorn app:app --host 0.0.0.0 --port $PORT`, with `/api/health` as the
   health check.
3. Deploy. The free plan is enough — the scanner reads public prices and
   caches them for 30 seconds.

### Railway

1. **New Project → Deploy from GitHub repo**, pick the repository.
2. Set **Root Directory** to `xm_scanner`.
3. Railway reads the `Procfile` and starts
   `uvicorn app:app --host 0.0.0.0 --port $PORT`. Nothing else to configure.

Both services are asleep on the free tier and wake on the first request.

---

## What the engine measures

For every instrument, on the **1H** and the **Daily** timeframe:

| Indicator | Why |
|---|---|
| EMA 20 / 50 / 200 | The trend, and the order the averages sit in. |
| RSI (14), Wilder | Whether the move has already gone too far. |
| ATR (14), Wilder | How big a normal move is, so distance means something. |
| Swing high / low (20 bars) | The nearest resistance and support. |

### The five signals

The precedence is fixed and lives in one function, `scanner.classify`:

1. **STRONG BULLISH** — price > EMA20 > EMA50 > EMA200 **and** RSI > 55.
2. **STRONG BEARISH** — price < EMA20 < EMA50 < EMA200 **and** RSI < 45.
3. **BULLISH** — price > EMA50 and EMA20 > EMA50, with RSI above 55.
4. **BEARISH** — price < EMA50 and EMA20 < EMA50, with RSI below 45.
5. **NEUTRAL / RANGING** — everything else: mixed EMAs, or an RSI inside the
   45–55 band.

Rules 3 and 4 carry the RSI band on purpose. A clean EMA tilt inside a flat
RSI is not a trend, so it falls through to rule 5 and is reported as ranging.
A *strong* reading always has RSI outside the band by definition, so rules 1
and 2 can never be shadowed by rule 5.

### The momentum score (0–100)

The score answers **how strongly does this instrument trend**, and it is what
the "Top 5 Setups" are ranked by. A strong bull and a strong bear both score
high — a strong bearish setup is a setup.

Four signed components, so that **agreement** is what earns points:

| Component | Weight | What it measures |
|---|---|---|
| EMA stack | 40% | How cleanly the averages are stacked in one direction. |
| RSI | 25% | How far the RSI has travelled from the neutral 50. |
| Momentum | 20% | The move over the last ten bars, measured in ATRs. |
| Extension | 15% | How far price sits from the EMA 20, in ATRs. |

They are added with their weights and the total is scaled to 0–100. Because
the components are signed, a reading where the EMAs say up and the RSI says
down earns almost nothing — which is the point.

### The times

Everything is reported in **Manila time (UTC+8)**, and the session and the
trading windows are computed from the real London and New York opens,
including each one's own daylight saving (the United States moves on the
second Sunday in March; the EU on the last Sunday in March — they do not
switch on the same day).

| Session | Manila hours | What it means |
|---|---|---|
| `ASIA` | 08:00 – 16:00 | Tokyo and Asia lead; London is opening. |
| `LONDON` | 16:00 – 21:30 | The London fix and the European open. |
| `NEW YORK OVERLAP` | 21:30 – 04:00 | New York is open; London shares the tape until 21:30. |
| `WEEKEND · CRYPTO ONLY` | Fri close – Sun open | Only crypto trades. |

---

## The MetaTrader 5 bridge (optional)

`mt5_bridge.py` reads the **live XM bid, ask and real spread** from a running
MetaTrader 5 terminal through the official `MetaTrader5` package. That is the
only place the true XM spread exists — everywhere else the spread tier is the
curated label, and the page says so.

It is **off by default** and never required:

```powershell
pip install -r requirements-mt5.txt      # Windows only
$env:XM_MT5_ENABLED = "1"
uvicorn app:app --port 8000               # with XM MetaTrader 5 open and signed in
```

The `MetaTrader5` package talks to the terminal through Windows DLLs, so it
**cannot be installed on Linux** — which is why it is kept out of
`requirements.txt` and out of the cloud deployment. When the bridge is off,
unavailable or unreachable, the scanner falls back to the public feed and the
page carries on.

---

## The API

| Route | What it answers |
|---|---|
| `GET /` | The terminal. |
| `GET /api/scan` | The whole payload: the ten readings, the session, the ranked setups, the failures. |
| `GET /api/symbols` | The watchlist and the coverage against XM's universe. |
| `GET /api/quote/{xm_symbol}` | One instrument, measured on its own. |
| `GET /api/health` | Is the service alive, and where would the prices come from. |

The payloads are cached for 30 seconds and the fetches run concurrently, so
one slow ticker delays only its own row and never the dashboard.

---

## Project layout

```
xm_scanner/
├── app.py                  the FastAPI server and its endpoints
├── scanner.py              the engine: indicators, signals, score, sessions, cache
├── mt5_bridge.py           the optional MetaTrader 5 bridge
├── templates/
│   └── index.html          the terminal
├── assets/
│   └── tailwind.css        the stylesheet source
├── static/
│   ├── tailwind.css        the compiled stylesheet (committed)
│   └── fonts/              Inter and JetBrains Mono, carried by the app
├── data/
│   └── xm_symbols.set      XM's own symbol export, 1,666 names
├── requirements.txt        the cloud dependencies
├── requirements-mt5.txt    the local Windows bridge, on top of the above
├── package.json            the stylesheet build
├── tailwind.config.js      the Tailwind theme
├── render.yaml             the Render blueprint
├── Procfile                the Railway/Render start command
├── .env.example            the one switch there is
└── README.md               this file
```

The tests live with the rest of the repository's suite, in
`tests/test_xm_scanner.py`, and need no network.

---

## The stylesheet

The page carries **its own** CSS and **its own** fonts — there is no CDN in
the request list and nothing asked of a third party at run time.

Tailwind is compiled ahead of time rather than in the browser, so the
compiled `static/tailwind.css` is committed and a deployment never needs
npm. To change the markup and rebuild:

```bash
npm install
npm run build:css      # or: npm run watch:css
```

`tailwind.config.js` holds the theme (the terminal's ink, its teal, its
palette) and `assets/tailwind.css` holds the components Tailwind has no
utility for — the panel, the control bar, the meter, the scrollbars.

---

## Risk disclaimer

These signals measure **current trend momentum**. They are not predictions
and they are not guaranteed profits. A strong bullish reading on gold means
the price is above its moving averages with momentum behind it *right now*;
it does not mean the position will pay. Trends end, gaps happen, and a
correct signal entered at the wrong price can still lose money.

Before trading any instrument on XM, **verify the overnight swap (financing)
fee** charged on that symbol for your account tier and size the position so
that a normal adverse move against your entry cannot hurt you. Trading
foreign exchange and CFDs on a leveraged margin carries a high level of risk
and is not suitable for every investor.

---

## Licence

MIT for the code. The market data comes from Yahoo Finance through
`yfinance`; the symbol list is XM's own export. Neither is redistributed
here, and nothing in this project is affiliated with XM or with MetaQuotes.
