"""The terminal's web server.

A small, dependency-free HTTP server that serves two things:

* the **front end** - a static application under ``web/``;
* the **API** - the JSON payloads of :mod:`server.api`, which are assembled by
  the same analytics modules that build the printed decision terminal.

It binds to the loopback interface only: the terminal is a local application,
and nothing about it needs to be reachable from the network.

The server is threaded, because building the printable terminal takes a few
seconds and must not freeze the screen that asked for it.
"""

from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import os
import socket
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Settings, get_settings  # noqa: E402
from db.database import Database  # noqa: E402
from server import api  # noqa: E402

WEB_DIR = ROOT / "web"
STATIC_DIR = ROOT / "static"

LOGGER = logging.getLogger("server")
#: The media types the front end is served with.
MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}

#: The size of a chunk written to the client.
CHUNK = 64 * 1024


class TerminalServer(ThreadingHTTPServer):
    """The terminal's HTTP server."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        settings: Settings,
        scanner_url: str | None = None,
    ) -> None:
        self.settings = settings
        #: Where the XM scanner is listening, when it is running.  ``None``
        #: means the scanner is not part of this terminal.
        self.scanner_url = scanner_url
        super().__init__(address, TerminalHandler)


class TerminalHandler(BaseHTTPRequestHandler):
    """Serves the front end and the API."""

    server_version = "EconomistHub/1.0"

    # ------------------------------------------------------------------
    # The plumbing
    # ------------------------------------------------------------------
    @property
    def settings(self) -> Settings:
        return self.server.settings  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        LOGGER.debug("%s - %s", self.address_string(), fmt % args)

    def _send(self, status: HTTPStatus, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: HTTPStatus, message: str) -> None:
        self._json({"error": message, "status": int(status)}, status)

    # ------------------------------------------------------------------
    # The routes
    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        try:
            self._route()
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001 - a failed request must not kill the server
            LOGGER.exception("request failed: %s", exc)
            try:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, str(exc))
            except Exception:  # noqa: BLE001
                pass

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def _route(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/":
            return self._serve_file(WEB_DIR / "index.html", WEB_DIR)
        if path.startswith("/assets/"):
            return self._serve_file(WEB_DIR / path[len("/assets/"):], WEB_DIR)
        if path.startswith("/static/"):
            return self._serve_file(STATIC_DIR / path[len("/static/"):], STATIC_DIR)
        if path == "/vendor/plotly.min.js":
            return self._serve_plotly()
        if path == "/api/health":
            return self._json({"ok": True, "service": "economist-hub"})
        if path == "/api/scanner":
            return self._json(self._scanner_payload())
        if path == "/api/summary":
            return self._with_db(lambda db: api.summary(db, self.settings))
        if path == "/api/dimensions":
            return self._with_db(lambda db: api.dimensions(db, self.settings))
        if path == "/api/history":
            horizon = _first(query, "horizon", "3Y")
            return self._with_db(lambda db: api.history(db, self.settings, horizon))
        if path == "/api/charts":
            return self._json({"charts": api.chart_catalogue()})
        if path.startswith("/api/chart/"):
            key = path[len("/api/chart/"):]
            horizon = _first(query, "horizon", "3Y")
            return self._with_db(lambda db: api.chart(db, self.settings, key, horizon))
        if path == "/api/calendar":
            return self._with_db(api.calendar)
        if path == "/api/data-health":
            return self._with_db(lambda db: api.data_health(db, self.settings))
        if path == "/api/continuity":
            return self._with_db(lambda db: api.continuity(db, self.settings))
        if path == "/api/annual-regime":
            return self._with_db(lambda db: api.annual_regime(db, self.settings))
        if path == "/api/reference":
            return self._with_db(api.reference)
        if path == "/api/decision/pdf":
            return self._decision_pdf()
        return self._error(HTTPStatus.NOT_FOUND, f"no route for {path}")

    # ------------------------------------------------------------------
    # The payloads
    # ------------------------------------------------------------------
    def _scanner_payload(self) -> dict[str, Any]:
        """Where the XM scanner is, and whether it is up.

        The scanner is a separate application, so the terminal does not
        proxy its readings - it tells the front end where to find them.  The
        address is checked on every call, so a scanner that has stopped is
        reported as stopped rather than left as a broken frame.
        """
        url = getattr(self.server, "scanner_url", None)
        if url and scanner_alive(url, timeout=1.5):
            return {
                "available": True,
                "url": url,
                "detail": "The scanner is running on this machine.",
            }
        return {
            "available": False,
            "url": "",
            "detail": (
                "The XM scanner is not running. Start it with "
                "`python -m uvicorn xm_scanner.app:app --port 8812` from the "
                "repository root, or open the terminal through the desktop app."
            ),
        }

    def _with_db(self, builder: Callable[[Database], Any]) -> None:
        db = Database(self.settings.db_path)
        try:
            db.init_schema()
            self._json(builder(db))
        finally:
            db.close()

    def _decision_pdf(self) -> None:
        """Build the printable terminal and hand it over as a download."""
        pdf = api.decision_pdf(str(self.settings.db_path), self.settings)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        self._send(
            HTTPStatus.OK,
            pdf,
            "application/pdf",
            {"Content-Disposition": 'attachment; filename="decision_terminal.pdf"'},
        )
        LOGGER.info("decision terminal built: %d bytes (%s)", len(pdf), stamp)

    # ------------------------------------------------------------------
    # The files
    # ------------------------------------------------------------------
    def _serve_file(self, path: Path, root: Path) -> None:
        target = _safe(path, root)
        if target is None or not target.is_file():
            return self._error(HTTPStatus.NOT_FOUND, f"not found: {path}")
        content_type = MEDIA_TYPES.get(
            target.suffix.lower(), mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        )
        body = target.read_bytes()
        self._send(HTTPStatus.OK, body, content_type)

    def _serve_plotly(self) -> None:
        """The Plotly bundle, taken from the installed package."""
        try:
            import plotly
        except Exception as exc:  # noqa: BLE001
            return self._error(HTTPStatus.NOT_FOUND, f"plotly is not installed: {exc}")
        bundle = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
        if not bundle.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "plotly.min.js is not in the package")
        self._send(HTTPStatus.OK, bundle.read_bytes(), "text/javascript; charset=utf-8")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _first(query: dict[str, list[str]], name: str, default: str) -> str:
    values = query.get(name) or []
    return values[0] if values else default


def _safe(path: Path, root: Path) -> Path | None:
    """Resolve a request path inside a root directory, or nothing."""
    try:
        candidate = path.resolve()
        candidate.relative_to(root.resolve())
    except (ValueError, OSError):
        return None
    return candidate


# ---------------------------------------------------------------------------
# The entry point
# ---------------------------------------------------------------------------
def free_port() -> int:
    """An unused TCP port on the loopback interface."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def scanner_alive(base: str, timeout: float = 2.0) -> bool:
    """Is a scanner answering at this address?"""
    try:
        with urllib.request.urlopen(f"{base.rstrip('/')}/api/health", timeout=timeout) as response:
            return response.status == 200
    except Exception:  # noqa: BLE001 - a scanner that is not there is not an error
        return False


def start_scanner() -> str | None:
    """Find or run the XM scanner and return its URL.

    The scanner is its own FastAPI application with its own engine, and the
    terminal is a standard-library HTTP server.  So the scanner is started as
    a small uvicorn server on the loopback interface and the front end is
    pointed at it; the terminal never proxies the readings and never writes
    to the scanner's state.

    A scanner that is already running is used as it is - one engine, one
    cache, one price feed - so ``XM_SCANNER_URL`` or the default port is
    checked before a second one is started.

    Everything stays on this machine.  A scanner that will not start - no
    FastAPI, no uvicorn, no network - leaves the view empty instead of
    taking the terminal down with it, so every failure here is a warning
    rather than an error.
    """
    configured = os.environ.get("XM_SCANNER_URL", "").strip()
    if configured:
        if scanner_alive(configured):
            LOGGER.info("the XM scanner is serving %s", configured)
            return configured.rstrip("/") + "/"
        LOGGER.warning("the XM scanner at %s did not answer", configured)

    default = f"http://127.0.0.1:{os.environ.get('XM_SCANNER_PORT', '8812')}"
    if scanner_alive(default):
        LOGGER.info("the XM scanner is already serving %s", default)
        return default + "/"

    try:
        import uvicorn
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("the XM scanner is not available: %s", exc)
        return None

    try:
        from xm_scanner.app import app as scanner_app
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("the XM scanner is not available: %s", exc)
        return None

    port = free_port()
    config = uvicorn.Config(
        scanner_app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="xm-scanner", daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        if scanner_alive(base, timeout=1.0):
            LOGGER.info("the XM scanner is serving %s", base)
            return base + "/"
        time.sleep(0.1)

    LOGGER.warning("the XM scanner did not come up on %s", base)
    server.should_exit = True
    return None


def publish_instrument_state(settings: Settings) -> None:
    """Publish the assessment for the 3D instrument to react to.

    The instrument polls ``static/state.json``, so a change in the economic
    condition is answered with a movement rather than with a page reload.  A
    failure here must never take the terminal down.
    """
    try:
        db = Database(settings.db_path)
        try:
            from analytics.economic_condition import analyze_economy

            assessment = analyze_economy(db, settings)
        finally:
            db.close()
        payload = {
            "condition": str(assessment.condition),
            "direction": str(assessment.direction),
            "score": float(assessment.health_score),
            "cycle": str(assessment.cycle),
            "recession_risk": str(assessment.recession_risk),
            "usd_bias": str(assessment.usd_bias),
            "updated_at": datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
        }
        target = STATIC_DIR / "state.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name("state.json.tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(target)
    except Exception as exc:  # noqa: BLE001
        LOGGER.warning("Could not publish the instrument state: %s", exc)


def serve(
    port: int = 0,
    settings: Settings | None = None,
    with_scanner: bool = True,
) -> tuple[ThreadingHTTPServer, str]:
    """Start the server and return it with the URL it listens on."""
    settings = settings or get_settings()
    scanner_url = start_scanner() if with_scanner else None
    server = TerminalServer(("127.0.0.1", int(port)), settings, scanner_url=scanner_url)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    publish_instrument_state(settings)
    return server, url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="server", description="The Economist Hub web server.")
    parser.add_argument("--port", type=int, default=0, help="the port to listen on (0 = pick one)")
    parser.add_argument("--host", default="127.0.0.1", help="the interface to bind")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(message)s")
    settings = get_settings()
    scanner_url = start_scanner()
    server = TerminalServer((args.host, int(args.port)), settings, scanner_url=scanner_url)
    url = f"http://{args.host}:{server.server_address[1]}/"
    publish_instrument_state(settings)
    LOGGER.info("the terminal is serving %s", url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("stopping")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
