"""The optional MetaTrader 5 bridge.

XM runs MetaTrader 5.  When the terminal is open **on this machine**, the
official ``MetaTrader5`` Python package can read the live bid, the live ask
and the real spread straight from the broker - which is the only place the
true XM spread exists.  When it is not - hosted in the cloud, on Linux, on a
Mac, or simply with XM closed - the bridge says so and the scanner falls
back to the public price feed.

Nothing here is required.  The module never raises at import time, never
raises out of a call, and never blocks the scanner for long: if MetaTrader 5
is not there, ``live_quote`` returns ``None`` and the dashboard carries on
with the public feed and the curated spread tier.

Enable it with the ``XM_MT5_ENABLED`` environment variable:

    XM_MT5_ENABLED=1

Set it to ``0`` to force the bridge off even where MetaTrader 5 is installed.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

LOGGER = logging.getLogger(__name__)

#: How long a quote is reused before it is asked for again.
QUOTE_TTL_SECONDS = 5.0

#: How long the bridge waits for the terminal before it gives up.
INITIALISE_TIMEOUT_SECONDS = 8.0

#: The pip size of the instruments whose quotes are quoted to five decimals.
PIP_SIZE = 0.0001

#: The pip size of the instruments quoted to three decimals (JPY crosses).
PIP_SIZE_JPY = 0.01


@dataclass
class _State:
    """What the bridge knows about the terminal."""

    ready: bool = False
    checked_at: float = 0.0
    detail: str = "not checked"
    quotes: dict[str, tuple[float, dict[str, Any]]] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.quotes is None:
            self.quotes = {}


STATE = _State()
_LOCK = threading.Lock()


def _enabled() -> bool:
    """Whether the bridge is switched on.

    It is off unless ``XM_MT5_ENABLED`` says otherwise, so an install that
    happens to have MetaTrader 5 present does not silently start talking to
    a terminal the operator did not intend.
    """
    return os.environ.get("XM_MT5_ENABLED", "0").strip().lower() in ("1", "true", "yes", "on")


def _load_module() -> Any | None:
    """The ``MetaTrader5`` package, or None."""
    try:
        import MetaTrader5 as mt5  # type: ignore
    except Exception as exc:  # noqa: BLE001 - the package is Windows-only
        LOGGER.debug("MetaTrader5 is not available: %s", exc)
        return None
    return mt5


def status() -> dict[str, Any]:
    """What the bridge can do right now, and why."""
    module = _load_module()
    if not _enabled():
        return {
            "enabled": False,
            "available": module is not None,
            "connected": False,
            "detail": "XM_MT5_ENABLED is not set - the public price feed is in use",
        }
    if module is None:
        return {
            "enabled": True,
            "available": False,
            "connected": False,
            "detail": "the MetaTrader5 package is not installed (Windows and XM MT5 only)",
        }
    return {
        "enabled": True,
        "available": True,
        "connected": STATE.ready,
        "detail": STATE.detail,
    }


def is_available() -> bool:
    """Whether the bridge can reach the terminal."""
    if not _enabled():
        return False
    module = _load_module()
    if module is None:
        return False
    now = time.time()
    with _LOCK:
        if STATE.ready and now - STATE.checked_at < 30.0:
            return True
    try:
        ok = bool(module.initialize(path=module.path))
    except Exception as exc:  # noqa: BLE001
        LOGGER.info("MetaTrader 5 did not initialise: %s", exc)
        ok = False
    with _LOCK:
        STATE.ready = ok
        STATE.checked_at = now
        STATE.detail = (
            "connected to the MetaTrader 5 terminal" if ok else "the terminal is not running"
        )
    return ok


def _pip_size(symbol: str) -> float:
    """The pip size of a symbol: five-decimal FX, three-decimal JPY."""
    return PIP_SIZE_JPY if symbol.upper().endswith("JPY") else PIP_SIZE


def _quote_from(mt5: Any, symbol: str) -> dict[str, Any] | None:
    """The live quote for one symbol, with the spread in points."""
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return None
    bid = float(tick.bid)
    ask = float(tick.ask)
    if bid <= 0 or ask <= 0:
        return None

    info = mt5.symbol_info(symbol)
    point = float(info.point) if info is not None and getattr(info, "point", 0) else 0.0
    digits = int(info.digits) if info is not None else 5
    spread_points = (ask - bid) / point if point else None

    pip = _pip_size(symbol)
    spread_pips = (ask - bid) / pip if pip else None

    return {
        "symbol": symbol,
        "bid": round(bid, digits if digits <= 8 else 8),
        "ask": round(ask, digits if digits <= 8 else 8),
        "mid": round((bid + ask) / 2.0, digits if digits <= 8 else 8),
        "spread_points": round(spread_points, 1) if spread_points is not None else None,
        "spread_pips": round(spread_pips, 2) if spread_pips is not None else None,
        "digits": digits,
        "point": point,
        "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
            "+00:00", "Z"
        ),
        "source": "MT5",
    }


def live_quote(symbol: str) -> dict[str, Any] | None:
    """The live XM quote for a symbol, or None when there is none.

    The call never raises: a terminal that is closed, a symbol that is not
    in the terminal's Market Watch, or a package that is not installed all
    come back as ``None``, and the scanner carries on with the public feed.
    """
    if not is_available():
        return None

    module = _load_module()
    if module is None:
        return None

    now = time.time()
    with _LOCK:
        cached = STATE.quotes.get(symbol)
        if cached and now - cached[0] < QUOTE_TTL_SECONDS:
            return cached[1]

    try:
        quote = _quote_from(module, symbol)
    except Exception as exc:  # noqa: BLE001
        LOGGER.debug("no live quote for %s: %s", symbol, exc)
        return None

    if quote is not None:
        with _LOCK:
            STATE.quotes[symbol] = (now, quote)
    return quote


def shutdown() -> None:
    """Release the terminal connection."""
    module = _load_module()
    if module is not None:
        try:
            module.shutdown()
        except Exception as exc:  # noqa: BLE001
            LOGGER.debug("MetaTrader 5 did not shut down cleanly: %s", exc)
    with _LOCK:
        STATE.ready = False
        STATE.quotes.clear()
