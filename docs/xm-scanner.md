# The XM Top 10 Low-Spread Live Scanner

A **second application** inside this repository, beside the Economist Hub
terminal. It answers a different question and it stands on its own:

| | The Economist Hub | The XM Top 10 Scanner |
|---|---|---|
| Question | What does the macro data say about the US economy and the dollar? | Which way is each of the ten most tradable XM instruments leaning right now? |
| Market | Macro releases, rates, DXY, gold | Metals, indices, FX, US equities, crypto |
| Engine | `analytics/` | `xm_scanner/scanner.py` |
| Surface | The web terminal and the Streamlit dashboard | One FastAPI page |
| Deploy | Wherever you host the hub | Render or Railway, free tier |

## Where it lives

```
xm_scanner/
├── app.py                  the FastAPI server and its endpoints
├── scanner.py              the engine: indicators, signals, score, sessions, cache
├── mt5_bridge.py           the optional MetaTrader 5 bridge
├── templates/index.html    the terminal
├── assets/tailwind.css     the stylesheet source
├── static/                 the compiled stylesheet and the two web fonts
├── data/xm_symbols.set     XM's own symbol export, 1,666 names
├── requirements.txt        the cloud dependencies
├── requirements-mt5.txt    the local Windows bridge
├── render.yaml             the Render blueprint
└── Procfile                the Railway/Render start command
```

Its own README carries the full documentation: the watchlist, the five
signals, the momentum score, the Manila sessions, the API and the deployment
steps. This page covers only how it sits inside the repository.

## Running it

```bash
pip install -r xm_scanner/requirements.txt
cd xm_scanner
uvicorn app:app --host 127.0.0.1 --port 8000
```

It is a separate server on a separate port: it does not share the hub's
engine, its store or its database, and it never writes to them.

## It is also a view in the terminal

The hub's left rail carries **XM Top 10 Scanner**, between the annual regime
and the release calendar, and the scanner is held live inside that view.

The terminal does not proxy the scanner's readings and does not touch its
store. It does three things:

1. **Finds it.** On start-up the hub looks for `XM_SCANNER_URL`, then for the
   default port, and only then starts a scanner of its own on a free port. A
   scanner that is already running is used as it is — one engine, one cache,
   one price feed.
2. **Checks it.** `GET /api/scanner` answers with the address and with
   whether that address is still answering. A scanner that has stopped is
   reported as stopped, so the view explains itself rather than showing a
   broken frame.
3. **Holds it.** The scanner reports its own height to the host and the frame
   is sized to fit it, so the reader scrolls one column instead of two.

If the scanner cannot start — no FastAPI, no uvicorn, no network — the
terminal carries on without it and the view says how to start it by hand.
Nothing about the scanner is allowed to take the terminal down.

The published static snapshot has no scanner in it: it is a live application,
so it runs on your own machine.

## The tests

The scanner's tests live in the repository's own suite, in
`tests/test_xm_scanner.py`, and need no network — the market data is
replaced with series built inside the test. They are covered by the usual
command:

```bash
python -m pytest tests -q
```

and by the acceptance verification, which runs the same suite.

## Deploying it

Render and Railway both need the **root directory** set to `xm_scanner`,
because that is where `requirements.txt`, `Procfile` and `render.yaml` sit.
The details are in the scanner's own README.

## The one rule it inherits

The hub never presents stale data as current, and neither does the scanner.
The scanner says which feed a price came from — the public feed or the live
XM terminal — and the page carries a risk disclaimer that says what the
signals measure and what they do not.
