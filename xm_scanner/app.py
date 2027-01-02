"""The XM Top 10 Low-Spread Live Scanner - the server.

A small FastAPI application over the scanner engine.  The page is a single
dark terminal; the data behind it comes from ``scanner.py`` and nothing else.

    uvicorn app:app --host 0.0.0.0 --port 8000

Run it from inside this folder for the standalone app, or from the repository
root as ``xm_scanner.app:app`` for the monorepo.

The endpoints:

* ``GET /`` - the terminal.
* ``GET /api/scan`` - the whole dashboard payload: the ten readings, the
  session, the ranked setups and any failure.
* ``GET /api/symbols`` - the watchlist and how it sits inside the XM
  universe.
* ``GET /api/quote/{xm_symbol}`` - one instrument.
* ``GET /api/health`` - is the service alive, and where the prices came from.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

try:  # running as a package from the repository root
    from . import scanner
except ImportError:  # running as a standalone app from inside this folder
    import scanner  # type: ignore

LOGGER = logging.getLogger("xm_scanner")

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(
    title="XM Top 10 Low-Spread Live Scanner",
    description=(
        "The ten lowest-spread, highest-liquidity instruments on XM, scored for "
        "trend conviction and reported in Manila time."
    ),
    version="1.0.0",
)

# The page is served from one place and read from another (a dashboard
# embedded elsewhere, a phone on the same network), so the API is open.
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("XM_CORS_ORIGINS", "*").split(","),
    allow_methods=["GET"],
    allow_headers=["*"],
)

# The compiled stylesheet and the two web fonts travel with the application.
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    """The terminal."""
    return TEMPLATES.TemplateResponse(
        request,
        "index.html",
        {
            "watchlist": [
                {
                    "xm_symbol": instrument.xm_symbol,
                    "name": instrument.name,
                    "category": instrument.category,
                    "spread_tier": instrument.spread_tier,
                }
                for instrument in scanner.WATCHLIST
            ],
            "refresh_seconds": 60,
        },
    )


@app.get("/api/scan")
def api_scan() -> JSONResponse:
    """The whole dashboard payload."""
    try:
        payload = scanner.build_payload()
    except Exception as exc:  # noqa: BLE001 - the page must always get an answer
        LOGGER.exception("the scan failed")
        return JSONResponse({"error": str(exc), "as_of": datetime.now(timezone.utc).isoformat()}, status_code=502)
    return JSONResponse(payload)


@app.get("/api/symbols")
def api_symbols() -> JSONResponse:
    """The watchlist, the universe it is drawn from, and the coverage."""
    coverage = scanner.watchlist_coverage()
    return JSONResponse(
        {
            "watchlist": [
                {
                    "xm_symbol": instrument.xm_symbol,
                    "name": instrument.name,
                    "ticker": instrument.ticker,
                    "category": instrument.category,
                    "spread_tier": instrument.spread_tier,
                    "filter_group": instrument.filter_group,
                }
                for instrument in scanner.WATCHLIST
            ],
            "coverage": coverage,
        }
    )


@app.get("/api/quote/{xm_symbol}")
def api_quote(xm_symbol: str) -> JSONResponse:
    """One instrument, measured on its own."""
    instrument = scanner.WATCHLIST_BY_SYMBOL.get(xm_symbol)
    if instrument is None:
        raise HTTPException(status_code=404, detail=f"{xm_symbol} is not on the watchlist")
    reading = scanner.measure(instrument)
    if reading.error:
        return JSONResponse({"xm_symbol": xm_symbol, "error": reading.error}, status_code=502)
    return JSONResponse(reading.as_dict())


@app.get("/api/health")
def api_health() -> JSONResponse:
    """Is the service alive, and where would the prices come from."""
    try:
        from .mt5_bridge import status as bridge_status
    except ImportError:  # running as a standalone app from inside this folder
        from mt5_bridge import status as bridge_status  # type: ignore

    return JSONResponse(
        {
            "ok": True,
            "service": "xm-top10-scanner",
            "time_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "time_manila": datetime.now(scanner.MANILA).strftime("%Y-%m-%d %H:%M:%S PHT"),
            "session": scanner.active_session(datetime.now(timezone.utc)).label,
            "bridge": bridge_status(),
            "tracked": len(scanner.WATCHLIST),
        }
    )
