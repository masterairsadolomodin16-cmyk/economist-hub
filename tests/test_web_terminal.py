"""The web terminal - the JSON API and the front end.

The terminal is a web application now: a JSON API over the analytics engine and
a static front end.  These tests are the guard on the boundary between them:
the API must answer with the engine's own readings, the front end must be
served, and the server must not serve anything outside its roots.
"""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server import api  # noqa: E402
from server.app import TerminalServer  # noqa: E402


@pytest.fixture()
def live_server(settings, seeded_db):
    """A running terminal, bound to the loopback interface."""
    server = TerminalServer(("127.0.0.1", 0), settings)
    import threading

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _get(url: str, timeout: float = 60.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read(), dict(response.headers)


# ---------------------------------------------------------------------------
# The API
# ---------------------------------------------------------------------------
def test_the_terminal_answers(live_server) -> None:
    status, body, _ = _get(f"{live_server}/api/health")
    assert status == 200
    assert json.loads(body)["service"] == "economist-hub"


def test_the_summary_carries_the_decision(live_server) -> None:
    status, body, _ = _get(f"{live_server}/api/summary")
    assert status == 200
    payload = json.loads(body)
    assert 0.0 <= payload["verdict"]["health_score"] <= 100.0
    assert payload["verdict"]["condition"]
    assert payload["regime"]["label"]
    assert payload["scarcity"]["verdict"]
    assert payload["narrative"]
    assert payload["data"]["observations"] >= 0


def test_the_summary_says_where_the_alerts_go(live_server) -> None:
    """The alerts are reported by target, never by their secret."""
    _, body, _ = _get(f"{live_server}/api/summary")
    payload = json.loads(body)
    assert payload["alerts"]["enabled"] is False  # the test settings have no URL
    assert payload["alerts"]["target"] == "disabled"


def test_the_dimensions_carry_their_evidence(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/dimensions")
    payload = json.loads(body)
    assert len(payload["dimensions"]) == 8
    for dimension in payload["dimensions"]:
        assert dimension["key"]
        assert dimension["label"]
        assert dimension["signals"] is not None
        assert dimension["framework"] is not None


def test_the_history_is_a_series(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/history?horizon=3Y")
    payload = json.loads(body)
    assert payload["method"] == "recomputed"
    assert payload["points"]
    for point in payload["points"]:
        assert point["date"]
        assert point["dimensions"]


def test_a_chart_is_the_terminals_own_figure(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/chart/health_score_history?horizon=3Y")
    payload = json.loads(body)
    assert payload["figure"]["data"]
    assert payload["figure"]["layout"]


def test_the_calendar_is_served(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/calendar")
    payload = json.loads(body)
    assert "released" in payload
    assert "upcoming" in payload


def test_the_data_health_is_served(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/data-health")
    payload = json.loads(body)
    assert payload["system_status"]
    assert payload["series"] is not None


def test_the_reading_carries_its_freshness(live_server) -> None:
    """The reader can check how current the evidence is, source by source."""
    _, body, _ = _get(f"{live_server}/api/summary")
    payload = json.loads(body)
    fresh = payload["freshness"]
    assert fresh["fingerprint"]
    assert [source["key"] for source in fresh["sources"]] == ["macro", "market", "calendar"]
    for source in fresh["sources"]:
        assert source["label"]
        assert source["refreshed_at"] is not None


def test_the_data_health_carries_the_freshness(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/data-health")
    payload = json.loads(body)
    assert payload["freshness"]["sources"]
    assert payload["freshness"]["checked_at"]


def test_the_front_end_keeps_itself_current(live_server) -> None:
    """The terminal looks again on a timer and repaints when the evidence moves."""
    _, body, _ = _get(f"{live_server}/assets/js/app.js")
    text = body.decode("utf-8")
    assert "pollFreshness" in text
    assert "fingerprint" in text
    assert "statFresh" in text
    assert "statLive" in text


def test_the_reference_library_is_served(live_server) -> None:
    _, body, _ = _get(f"{live_server}/api/reference")
    payload = json.loads(body)
    assert payload["frameworks"]
    assert payload["books"] is not None


def test_the_annual_regime_panel_is_served(live_server, seeded_db) -> None:
    """The panel is the engine's own annual reading, not a second engine."""
    _, body, _ = _get(f"{live_server}/api/annual-regime")
    payload = json.loads(body)
    assert payload["years"], "the panel must carry the years it classified"
    for row in payload["years"]:
        assert row["year"]
        assert row["regime"]
        assert row["metrics"] is not None
        assert row["usd"] is not None
        assert row["gold"] is not None
    assert payload["models"]["dollar"]["rows"] is not None
    assert payload["models"]["gold"]["rows"] is not None
    assert payload["notes"], "the panel must say what it rests on"


def test_the_annual_panel_carries_the_fitted_transmission(live_server, seeded_db) -> None:
    """With the daily history stored, the panel carries the fitted models."""
    _seed_market_history(seeded_db)
    _, body, _ = _get(f"{live_server}/api/annual-regime")
    payload = json.loads(body)
    dollar = payload["models"]["dollar"]
    gold = payload["models"]["gold"]
    assert dollar["rows"], "the dollar model must be fitted"
    assert gold["rows"], "the gold model must be fitted"
    terms = [row["term"] for row in gold["rows"]]
    assert "d_real_10y" in terms
    assert "dln_dxy" in terms
    for row in dollar["rows"]:
        assert row["coefficient"] is not None
        assert row["std_error"] is not None
        assert row["t_stat"] is not None
    assert payload["models"]["sub_periods"]


def _seed_market_history(db) -> None:
    """A synthetic weekly market history, enough to fit the models."""
    import math
    from datetime import date, timedelta

    points = []
    for index in range(160):
        obs_date = (date(2018, 1, 1) + timedelta(days=7 * index)).isoformat()
        points.append(
            {
                "symbol": "DX-Y.NYB",
                "proxy_for": "DXY",
                "obs_date": obs_date,
                "value": 100 + 0.05 * index + 2 * math.sin(index / 6),
                "source": "test",
            }
        )
        points.append(
            {
                "symbol": "GC=F",
                "proxy_for": "XAUUSD",
                "obs_date": obs_date,
                "value": 1200 + 0.9 * index - 3 * math.sin(index / 9),
                "source": "test",
            }
        )
    db.upsert_market_history(points)

    for series_id, base, drift in (
        ("DFII10", 1.0, 0.002),
        ("T10YIE", 2.0, 0.001),
        ("NFCI", -0.5, 0.001),
    ):
        observations = [
            {
                "obs_date": (date(2018, 1, 1) + timedelta(days=7 * index)).isoformat(),
                "value": base + drift * index,
                "vintage_date": "2026-12-01",
            }
            for index in range(160)
        ]
        db.upsert_macro_observations(series_id, observations)


# ---------------------------------------------------------------------------
# The front end
# ---------------------------------------------------------------------------
def test_the_front_end_is_served(live_server) -> None:
    status, body, headers = _get(f"{live_server}/")
    assert status == 200
    assert "text/html" in headers.get("Content-Type", "")
    text = body.decode("utf-8")
    assert "Economist Hub" in text
    assert "/assets/js/app.js" in text


def test_the_front_end_carries_the_views(live_server) -> None:
    """The views live in the application module, not in the shell."""
    _, body, _ = _get(f"{live_server}/assets/js/app.js")
    text = body.decode("utf-8")
    for label in (
        "Decision Terminal",
        "Economic Condition",
        "USD Regime",
        "Annual Regime",
        "XM Top 10 Scanner",
        "Release Calendar",
        "Historical Research",
        "Data Health",
        "Reference Library",
    ):
        assert label in text, f"the front end must offer {label}"


def test_the_front_end_assets_are_served(live_server) -> None:
    for path in ("/assets/css/terminal.css", "/assets/js/app.js", "/assets/js/scene3d.js"):
        status, body, _ = _get(f"{live_server}{path}")
        assert status == 200, path
        assert body


def test_the_instrument_scene_is_served(live_server) -> None:
    status, body, _ = _get(f"{live_server}/static/instrument.html")
    assert status == 200
    assert b"scene" in body


def test_the_retired_analyst_scene_is_gone(live_server) -> None:
    """The character was replaced by the instrument; it must not be served."""
    with pytest.raises(urllib.error.HTTPError) as failure:
        _get(f"{live_server}/static/character.html")
    assert failure.value.code == 404


def test_an_unknown_route_is_refused(live_server) -> None:
    with pytest.raises(urllib.error.HTTPError) as failure:
        _get(f"{live_server}/api/nothing-here")
    assert failure.value.code == 404

def test_the_server_will_not_serve_outside_its_roots(live_server) -> None:
    """A path that climbs out of the asset root is refused."""
    for path in ("/assets/../../app.py", "/assets/..%2f..%2fapp.py"):
        try:
            status, body, _ = _get(f"{live_server}{path}")
        except urllib.error.HTTPError as failure:
            assert failure.code == 404, path
            continue
        assert b"def main" not in body, f"{path} must not serve the source"


# ---------------------------------------------------------------------------
# The printable terminal
# ---------------------------------------------------------------------------
def test_the_decision_terminal_is_downloaded_as_a_pdf(live_server, monkeypatch) -> None:
    """The endpoint hands the document over as a PDF attachment."""
    monkeypatch.setattr(api, "decision_pdf", lambda *args, **kwargs: b"%PDF-1.4 test")
    status, body, headers = _get(f"{live_server}/api/decision/pdf")
    assert status == 200
    assert headers.get("Content-Type") == "application/pdf"
    assert "decision_terminal.pdf" in headers.get("Content-Disposition", "")
    assert body.startswith(b"%PDF")


def test_the_document_is_built_from_the_engine(live_server, monkeypatch) -> None:
    """The endpoint builds the document through the same module as the app."""
    seen: dict[str, object] = {}

    def fake(payload):
        seen["payload"] = payload
        return b"%PDF-1.4 test"

    monkeypatch.setattr(api, "render_decision_pdf", fake)
    _get(f"{live_server}/api/decision/pdf")
    payload = seen.get("payload")
    assert isinstance(payload, dict)
    assert payload["verdict"]["health_score"] is not None
    assert payload["dimensions"]
    assert payload["scarcity"]["verdict"]


# ---------------------------------------------------------------------------
# The XM scanner
# ---------------------------------------------------------------------------
class _StubScannerHandler(BaseHTTPRequestHandler):
    """Answers the one endpoint the terminal asks a scanner about."""

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/health":
            body = b'{"ok": true, "service": "xm-top10-scanner"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: A003
        pass


class _StubScanner:
    """A stand-in for the scanner, so the terminal can be tested against one."""

    def __init__(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _StubScannerHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def stub_scanner():
    stub = _StubScanner()
    yield stub
    stub.stop()


def _terminal_with_scanner(settings, scanner_url: str | None) -> str:
    """A terminal that knows about a scanner, and the URL it answers on."""
    server = TerminalServer(("127.0.0.1", 0), settings, scanner_url=scanner_url)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{server.server_address[1]}"


def test_the_terminal_says_when_the_scanner_is_not_running(live_server) -> None:
    """Without a scanner the view explains itself rather than showing a hole."""
    status, body, _ = _get(f"{live_server}/api/scanner")
    assert status == 200
    payload = json.loads(body)
    assert payload["available"] is False
    assert payload["url"] == ""
    assert "scanner" in payload["detail"].lower()


def test_a_running_scanner_is_pointed_at(settings, stub_scanner) -> None:
    """A scanner that is up is reported with the address it answers on."""
    base = _terminal_with_scanner(settings, stub_scanner.url)
    _, body, _ = _get(f"{base}/api/scanner")
    payload = json.loads(body)
    assert payload["available"] is True
    assert payload["url"] == stub_scanner.url


def test_a_scanner_that_has_stopped_is_not_offered(settings, stub_scanner) -> None:
    """A scanner that has died leaves an explanation, not a broken frame."""
    base = _terminal_with_scanner(settings, stub_scanner.url)
    stub_scanner.stop()
    _, body, _ = _get(f"{base}/api/scanner")
    payload = json.loads(body)
    assert payload["available"] is False
    assert payload["url"] == ""


def test_the_front_end_holds_the_scanner(settings, stub_scanner) -> None:
    """The view is a frame, and the frame is sized to what the scanner says."""
    base = _terminal_with_scanner(settings, stub_scanner.url)
    _, body, _ = _get(f"{base}/assets/js/app.js")
    text = body.decode("utf-8")
    assert 'id: "scanner"' in text
    assert "renderScanner" in text
    assert "eh-scanner-frame" in text
    assert "xm-scanner:height" in text


def test_the_scanner_reports_its_own_height() -> None:
    """The scanner tells its host how tall it is, so there is one scroll column."""
    template = (ROOT / "xm_scanner" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "reportHeight" in template
    assert "xm-scanner:height" in template


# ---------------------------------------------------------------------------
# The dimension landscape
# ---------------------------------------------------------------------------
def test_the_landscape_does_not_invent_readings(live_server) -> None:
    """The paths are centripetal.

    A uniform Catmull-Rom spline overshoots a sharp corner, so the landscape
    used to draw readings the engine never produced - and the spikes it drew
    were the renderer, not the economy.
    """
    _, body, _ = _get(f"{live_server}/assets/js/scene3d.js")
    text = body.decode("utf-8")
    assert '"centripetal"' in text
    assert '"catmullrom"' not in text


def test_the_paths_are_not_cut_by_the_surface(live_server) -> None:
    """A tube that sat in the surface fought it for the depth buffer and broke
    into a dashed line.  It rides above the skin now, and the skin does not
    write depth."""
    _, body, _ = _get(f"{live_server}/assets/js/scene3d.js")
    text = body.decode("utf-8")
    assert "TUBE_LIFT" in text
    assert "depthWrite: false" in text


def test_the_skin_and_the_paths_are_the_same_curve(live_server) -> None:
    """The surface is sampled from the curves the tubes follow, so the two can
    never disagree about where a dimension stood."""
    _, body, _ = _get(f"{live_server}/assets/js/scene3d.js")
    text = body.decode("utf-8")
    assert "curves[d].getPoint(u)" in text
    assert "new THREE.TubeGeometry(curves[d]" in text


def test_the_camera_does_not_carry_the_labels_with_it(live_server) -> None:
    """A camera that turns through a full circle sweeps the axis labels across
    the middle of the plot.  The scene sways around its reading angle."""
    _, body, _ = _get(f"{live_server}/assets/js/scene3d.js")
    text = body.decode("utf-8")
    assert "DEFAULT_AZIMUTH" in text
    assert "view.azimuth +=" not in text
