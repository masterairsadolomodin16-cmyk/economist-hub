"""Bake the terminal into a static snapshot that opens from anywhere.

    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts\\export_static.py

Writes a self-contained ``site/`` tree: the front end, the 3D instrument, the
vendored libraries and a baked copy of every payload the terminal's API
serves.  The snapshot answers exactly the questions the live terminal
answers, with the numbers the terminal held when the snapshot was taken -
and it says so, in the manifest and on the page, because a snapshot that
passes itself off as live is a lie the reader cannot see.

The payloads are assembled by ``server/api.py`` - the same modules the live
server calls - so the snapshot and the terminal cannot tell different
stories about the same store.  Nothing here computes a reading of its own.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402
from db.database import Database  # noqa: E402
from server import api  # noqa: E402

DEFAULT_OUT = ROOT / "site"

#: The manifest written at the root of the snapshot.  The front end reads it
#: to learn that it is looking at a snapshot, and when it was taken.
MANIFEST_NAME = "export.json"


# ---------------------------------------------------------------------------
# The naming rule
# ---------------------------------------------------------------------------
def slug_for(path: str) -> str:
    """The name a payload is baked under.

    The file name is the exporter's own business - the front end never has to
    guess it, because the manifest maps the route it asked for to the file
    that holds it.  The rule is only here to keep the names readable.

    ``/api/history?horizon=3Y`` -> ``api__history__horizon__3Y``
    """
    route, _, query = path.partition("?")
    base = route.strip("/").replace("/", "__")
    params = parse_qs(query) if query else {}
    return base + "".join(f"__{key}__{params[key][0]}" for key in sorted(params))


def _write_bytes(target: Path, body: bytes) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(body)
    return len(body)


def _write_json(target: Path, payload: Any) -> int:
    body = json.dumps(payload, default=str, separators=(",", ":")).encode("utf-8")
    return _write_bytes(target, body)


# ---------------------------------------------------------------------------
# The payloads
# ---------------------------------------------------------------------------
def collect(db: Database, settings) -> tuple[list[tuple[str, Any]], list[dict[str, str]]]:
    """Every payload the front end can ask for, as ``(path, payload)`` pairs.

    The paths are written exactly as the front end writes them, so the baked
    file of a route and the request the browser makes agree on one name.

    A chart that cannot be built from the store is not fatal: it is left out
    and recorded, so one broken figure cannot cost the reader the terminal.
    """
    collected: list[tuple[str, Any]] = [
        ("/api/health", {"ok": True, "service": "economist-hub"}),
        (
            "/api/scanner",
            {
                "available": False,
                "url": "",
                "detail": (
                    "The XM scanner is not part of this published snapshot. It is a "
                    "live application, so it runs on your own machine: open the "
                    "terminal there and the scanner will be found."
                ),
            },
        ),
        ("/api/summary", api.summary(db, settings)),
        ("/api/dimensions", api.dimensions(db, settings)),
        ("/api/charts", {"charts": api.chart_catalogue()}),
        ("/api/calendar", api.calendar(db)),
        ("/api/data-health", api.data_health(db, settings)),
        ("/api/continuity", api.continuity(db, settings)),
        ("/api/annual-regime", api.annual_regime(db, settings)),
        ("/api/reference", api.reference(db)),
    ]
    failed: list[dict[str, str]] = []
    for horizon in api.HORIZONS:
        collected.append((f"/api/history?horizon={horizon}", api.history(db, settings, horizon)))
    for chart in api.chart_catalogue():
        key = chart.get("key")
        if not key:
            continue
        for horizon in api.HORIZONS:
            path = f"/api/chart/{key}?horizon={horizon}"
            try:
                payload = api.chart(db, settings, key, horizon)
            except Exception as exc:  # noqa: BLE001 - one broken figure is not the whole terminal
                failed.append({"route": path, "error": str(exc)})
                continue
            collected.append((path, payload))
    return collected, failed


# ---------------------------------------------------------------------------
# The assets
# ---------------------------------------------------------------------------
#: The assets that are copied as text.  They are published in git's canonical
#: form - LF - so the snapshot's bytes are the repository's bytes and a reader
#: can check one against the other.
TEXT_SUFFIXES = {".css", ".html", ".js", ".json", ".md", ".txt", ".toml"}


def _copy_bytes(source: Path) -> bytes:
    """The bytes of a file, folded to LF when it is text."""
    raw = source.read_bytes()
    if source.suffix.lower() in TEXT_SUFFIXES:
        raw = raw.replace(b"\r\n", b"\n")
    return raw


def copy_assets(site: Path) -> list[str]:
    """Copy the front end, the instrument and the vendored libraries."""
    copied: list[str] = []

    def copy(source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_copy_bytes(source))
        copied.append(str(target.relative_to(site)).replace("\\", "/"))

    copy(ROOT / "web" / "index.html", site / "index.html")
    for path in sorted((ROOT / "web" / "css").glob("*")):
        if path.is_file():
            copy(path, site / "assets" / "css" / path.name)
    for path in sorted((ROOT / "web" / "js").glob("*")):
        if path.is_file():
            copy(path, site / "assets" / "js" / path.name)
    for name in ("icon.png", "icon.ico"):
        source = ROOT / "static" / name
        if source.is_file():
            copy(source, site / "static" / name)
    for name in ("instrument.html", "instrument.css", "instrument.js"):
        source = ROOT / "static" / name
        if not source.is_file():
            raise FileNotFoundError(f"the instrument asset is missing: {source}")
        copy(source, site / "static" / name)
    for path in sorted((ROOT / "static" / "vendor").glob("*")):
        if path.is_file():
            copy(path, site / "static" / "vendor" / path.name)
    return copied


def copy_plotly(site: Path) -> str | None:
    """Copy the Plotly bundle out of the installed package."""
    try:
        import plotly
    except Exception:  # noqa: BLE001 - the snapshot still works without charts
        return None
    bundle = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
    if not bundle.is_file():
        return None
    target = site / "vendor" / "plotly.min.js"
    _write_bytes(target, bundle.read_bytes())
    return str(target.relative_to(site)).replace("\\", "/")


def copy_state(site: Path) -> str:
    """Copy the assessment the instrument reacts to.

    The live state file is written by the terminal on every pass.  When it is
    absent - the terminal has not run since the last clean checkout - the
    snapshot carries a placeholder that says exactly that, rather than a
    reading nobody observed.
    """
    source = ROOT / "static" / "state.json"
    target = site / "static" / "state.json"
    if source.is_file():
        _write_bytes(target, _copy_bytes(source))
        return "copied"
    payload = {
        "condition": "UNKNOWN",
        "direction": "UNKNOWN",
        "score": 0.0,
        "cycle": "",
        "recession_risk": "",
        "usd_bias": "NEUTRAL",
        "updated_at": None,
        "note": "the terminal had not published an assessment when this snapshot was baked",
    }
    _write_json(target, payload)
    return "placeholder"


# ---------------------------------------------------------------------------
# The export
# ---------------------------------------------------------------------------
def export(target: Path, *, skip_pdf: bool = False, settings=None) -> dict[str, Any]:
    """Bake the snapshot into ``target`` and return what was written."""
    settings = settings or get_settings()
    site = target
    site.mkdir(parents=True, exist_ok=True)

    db = Database(settings.db_path)
    try:
        db.init_schema()
        payloads, failed = collect(db, settings)
        pdf = None if skip_pdf else api.decision_pdf(str(settings.db_path), settings)
    finally:
        db.close()

    files: dict[str, str] = {}
    written = 0
    for path, payload in payloads:
        name = f"{slug_for(path)}.json"
        written += _write_json(site / "api" / name, payload)
        files[path] = f"api/{name}"

    if pdf is not None:
        name = f"{slug_for('/api/decision/pdf')}.pdf"
        written += _write_bytes(site / "api" / name, pdf)
        files["/api/decision/pdf"] = f"api/{name}"

    assets = copy_assets(site)
    plotly = copy_plotly(site)
    state = copy_state(site)

    manifest = {
        "exported_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
            "+00:00", "Z"
        ),
        "generator": "scripts/export_static.py",
        "source": "the terminal's own API, read from the local store",
        "note": (
            "A snapshot, not a live terminal.  Every reading is as it stood at "
            "exported_at; the live terminal keeps moving."
        ),
        "store": settings.db_path,
        "routes": [path for path, _ in payloads],
        "files": files,
        "failed": failed,
        "counts": {
            "payloads": len(payloads),
            "assets": len(assets),
            "pdf": pdf is not None,
            "instrument_state": state,
            "failed": len(failed),
        },
        "bytes": written,
    }
    _write_json(site / MANIFEST_NAME, manifest)
    return manifest


def main() -> int:
    target = DEFAULT_OUT
    skip_pdf = False
    for argument in sys.argv[1:]:
        if argument in ("--skip-pdf", "-np"):
            skip_pdf = True
            continue
        target = Path(argument)
        if not target.is_absolute():
            target = ROOT / target

    manifest = export(target, skip_pdf=skip_pdf)
    site = target.resolve()
    total = sum(path.stat().st_size for path in site.rglob("*") if path.is_file())
    print(f"snapshot written: {site}")
    print(f"  exported at    : {manifest['exported_at']}")
    print(f"  payloads       : {manifest['counts']['payloads']}")
    print(f"  assets         : {manifest['counts']['assets']}")
    print(f"  printable pdf  : {'baked' if manifest['counts']['pdf'] else 'skipped'}")
    print(f"  instrument     : {manifest['counts']['instrument_state']}")
    for failure in manifest.get("failed", []):
        print(f"    FAILED {failure['route']}: {failure['error']}")
    print(f"  json bytes     : {manifest['bytes']:,}")
    print(f"  tree bytes     : {total:,}")
    print(f"  manifest       : {site / MANIFEST_NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
