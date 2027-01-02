"""The static snapshot - the terminal baked so it can be opened from anywhere.

The terminal is a live application: it reads its store on every request and
refreshes itself while it runs.  The snapshot is the same terminal, frozen at
one hour, served by nothing but a folder of files.

These tests are the guard on that claim.  The snapshot must carry every
payload the front end asks for, it must carry the same numbers the live API
serves, and - the rule that matters most - it must never be able to pass
itself off as the live terminal.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "scripts"))

from conftest import _seed_calendar, _seed_macro  # noqa: E402
from config import Settings  # noqa: E402
from db.database import Database  # noqa: E402
from export_static import export, slug_for  # noqa: E402
from server import api  # noqa: E402

#: The chart keys the front end can ask for, and the windows it offers.
CHART_KEYS = [chart["key"] for chart in api.chart_catalogue()]
HORIZONS = list(api.HORIZONS)


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    """One baked snapshot, shared by the tests in this module.

    The store is built from the bundled fixtures, so the snapshot is the same
    offline every time and no test needs a network.
    """
    base = Settings.from_env()
    settings = replace(
        base,
        db_path=tmp_path_factory.mktemp("store") / "economist_hub_test.db",
        curated_dir=tmp_path_factory.mktemp("curated"),
        fixtures_dir=ROOT / "data" / "fixtures",
        offline=True,
        fred_api_key=None,
        webhook_url=None,
        export_parquet=True,
    )
    db = Database(settings.db_path)
    db.init_schema()
    try:
        _seed_macro(db)
        _seed_calendar(db)
        target = tmp_path_factory.mktemp("site")
        manifest = export(target, settings=settings)
    finally:
        db.close()
    return target, manifest, settings


# ---------------------------------------------------------------------------
# The routes the front end asks for
# ---------------------------------------------------------------------------
def _front_end_routes() -> list[str]:
    """Every API route ``web/js/app.js`` can ask for.

    The routes are read out of the front end itself, so the test fails the day
    the front end asks for something the snapshot does not carry.
    """
    source = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    literal = re.findall(r'get(?:JSON|Blob)\(\s*"([^"]+)"', source)
    template = re.findall(r"get(?:JSON|Blob)\(\s*`([^`]+)`", source)

    routes = list(literal)
    for pattern in template:
        if "${state.horizon}" in pattern and "${state.researchChart}" in pattern:
            for key in CHART_KEYS:
                for horizon in HORIZONS:
                    routes.append(
                        pattern.replace("${state.researchChart}", key).replace(
                            "${state.horizon}", horizon
                        )
                    )
        elif "${state.horizon}" in pattern:
            for horizon in HORIZONS:
                routes.append(pattern.replace("${state.horizon}", horizon))
        else:
            routes.append(pattern)
    return routes


def test_every_route_the_front_end_asks_for_is_baked(snapshot) -> None:
    target, manifest, _ = snapshot
    baked = set(manifest["files"])
    missing = [route for route in _front_end_routes() if route not in baked]
    assert not missing, f"the snapshot does not carry: {missing}"


def test_every_file_the_manifest_names_exists(snapshot) -> None:
    target, manifest, _ = snapshot
    for route, name in manifest["files"].items():
        path = target / name
        assert path.is_file(), f"{route} names a file that is not there: {name}"
        assert path.stat().st_size > 0, f"{route} names an empty file"


def test_the_manifest_says_when_the_snapshot_was_taken(snapshot) -> None:
    target, manifest, _ = snapshot
    written = json.loads((target / "export.json").read_text(encoding="utf-8"))
    assert written["exported_at"].endswith("Z")
    assert written["exported_at"] == manifest["exported_at"]
    assert "snapshot" in written["note"].lower()
    assert written["counts"]["payloads"] == len(manifest["routes"])


def test_the_baked_file_names_are_readable(snapshot) -> None:
    target, manifest, _ = snapshot
    assert slug_for("/api/summary") == "api__summary"
    assert slug_for("/api/history?horizon=3Y") == "api__history__horizon__3Y"
    assert slug_for("/api/chart/regime_timeline?horizon=3Y") == (
        "api__chart__regime_timeline__horizon__3Y"
    )


# ---------------------------------------------------------------------------
# The snapshot tells the same story as the live terminal
# ---------------------------------------------------------------------------
def test_the_baked_summary_is_the_summary_the_api_serves(snapshot) -> None:
    target, manifest, settings = snapshot
    db = Database(settings.db_path)
    try:
        live = api.summary(db, settings)
    finally:
        db.close()
    baked = json.loads((target / manifest["files"]["/api/summary"]).read_text(encoding="utf-8"))
    assert baked["verdict"]["health_score"] == live["verdict"]["health_score"]
    assert baked["verdict"]["condition"] == live["verdict"]["condition"]
    assert baked["regime"]["label"] == live["regime"]["label"]
    assert baked["data"]["observations"] == live["data"]["observations"]


def test_the_baked_chart_is_the_chart_the_api_serves(snapshot) -> None:
    target, manifest, settings = snapshot
    route = f"/api/chart/{CHART_KEYS[0]}?horizon=3Y"
    if route not in manifest["files"]:
        pytest.skip("the first chart could not be built from the store")
    db = Database(settings.db_path)
    try:
        live = api.chart(db, settings, CHART_KEYS[0], "3Y")
    finally:
        db.close()
    baked = json.loads((target / manifest["files"][route]).read_text(encoding="utf-8"))
    assert baked["figure"]["data"] == live["figure"]["data"]


# ---------------------------------------------------------------------------
# The snapshot carries the whole terminal
# ---------------------------------------------------------------------------
def test_the_snapshot_carries_the_front_end_and_the_instrument(snapshot) -> None:
    target, manifest, _ = snapshot
    for name in (
        "index.html",
        "assets/css/terminal.css",
        "assets/js/api.js",
        "assets/js/app.js",
        "assets/js/charts.js",
        "assets/js/scene3d.js",
        "static/instrument.html",
        "static/instrument.css",
        "static/instrument.js",
        "static/vendor/gsap.min.js",
        "static/vendor/three.module.js",
        "static/state.json",
    ):
        assert (target / name).is_file(), f"the snapshot is missing {name}"


def test_the_snapshot_names_the_instrument(snapshot) -> None:
    target, manifest, _ = snapshot
    page = (target / "index.html").read_text(encoding="utf-8")
    assert "./static/instrument.html" in page
    assert "character.html" not in page
    assert "Instrument dock" in page


def test_the_retired_character_is_gone() -> None:
    for name in ("character.html", "character.css", "character.js"):
        assert not (ROOT / "static" / name).exists(), f"{name} was retired"


# ---------------------------------------------------------------------------
# The snapshot never passes itself off as the live terminal
# ---------------------------------------------------------------------------
def test_the_front_end_falls_back_to_the_baked_snapshot() -> None:
    source = (ROOT / "web" / "js" / "api.js").read_text(encoding="utf-8")
    assert "export.json" in source, "the front end must look for the manifest"
    assert "baked.files[path]" in source, "the front end must ask the manifest for the file"
    assert "readSnapshot" in source


def test_the_front_end_says_it_is_reading_a_snapshot() -> None:
    client = (ROOT / "web" / "js" / "api.js").read_text(encoding="utf-8")
    application = (ROOT / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert "snapshot.active" in client, "the client must record that it is reading a snapshot"
    assert "onSnapshot" in application, "the page must be told"
    assert "snapshotBar" in application, "the page must say so on the screen"
    assert "snapshot" in application, "the live indicator must not claim to be live"


def test_the_page_carries_a_notice_for_the_snapshot() -> None:
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="snapshotBar"' in page
    assert "hidden" in page


def test_the_front_end_addresses_its_assets_relatively() -> None:
    """The same tree has to serve at the root of a host and inside a directory."""
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'src="/assets' not in page
    assert 'href="/assets' not in page
    assert 'src="/static' not in page
    assert 'src="/vendor' not in page
    scene = (ROOT / "web" / "js" / "scene3d.js").read_text(encoding="utf-8")
    assert 'from "/static' not in scene


def test_the_instrument_reads_the_assessment() -> None:
    source = (ROOT / "static" / "instrument.js").read_text(encoding="utf-8")
    assert "./state.json" in source, "the instrument must read the published assessment"
    assert "window.economistHub" in source
    page = (ROOT / "static" / "instrument.html").read_text(encoding="utf-8")
    assert 'id="scene"' in page
    assert "character" not in page
