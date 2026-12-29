"""Prove the HTML -> PDF pipeline before the report is built on it.

Renders a small page through the local Chrome, then checks the result with
pypdf: page size, page count, the text of the page and the link annotations
that make a table of contents clickable.
"""

from __future__ import annotations

import base64
import subprocess
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

HTML = """<!doctype html>
<html><head><meta charset="utf-8"><style>
@page { size: A4; margin: 16mm 14mm; }
body { font-family: "Segoe UI", system-ui, sans-serif; color: #0f172a; }
h1 { color: #0369a1; page-break-after: avoid; }
section { page-break-inside: avoid; }
table { border-collapse: collapse; width: 100%; }
td, th { border: 1px solid #cbd5e1; padding: 4px 6px; font-size: 10pt; }
img { max-width: 100%; }
</style></head><body>
<h1 id="top">Economist Hub - pipeline probe</h1>
<p>A link to the <a href="#second">second section</a>.</p>
<section><h2 id="first">First section</h2>
<p>Body text for the first section.</p></section>
<img src="data:image/png;base64,__IMAGE__" alt="probe" style="width:420px">
<section><h2 id="second">Second section</h2>
<table><tr><th>Dimension</th><th>Score</th></tr><tr><td>Growth</td><td>66</td></tr></table>
</section>
</body></html>
"""


def find_browser() -> str | None:
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def main() -> int:
    browser = find_browser()
    if not browser:
        print("NO BROWSER FOUND")
        return 1
    print("browser:", browser)

    # A 1x1 PNG so the probe proves that an embedded image survives the render.
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )
    html = HTML.replace("__IMAGE__", base64.b64encode(png).decode("ascii"))

    with tempfile.TemporaryDirectory() as work:
        work_dir = Path(work)
        source = work_dir / "probe.html"
        source.write_text(html, encoding="utf-8")
        target = work_dir / "probe.pdf"
        command = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            "--user-data-dir=" + str(work_dir / "profile"),
            "--print-to-pdf=" + str(target),
            "--virtual-time-budget=10000",
            source.as_uri(),
        ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=180)
        print("exit:", result.returncode)
        if result.returncode != 0:
            print("stderr:", result.stderr[-800:])
            return 1
        if not target.exists():
            print("NO PDF PRODUCED")
            print("stderr:", result.stderr[-800:])
            return 1

        reader = PdfReader(str(target))
        print("pages:", len(reader.pages))
        box = reader.pages[0].mediabox
        width = float(box.width) / 72 * 25.4
        height = float(box.height) / 72 * 25.4
        print(f"page size: {width:.1f}mm x {height:.1f}mm (A4 = 210 x 297)")
        text = reader.pages[0].extract_text() or ""
        print("text contains heading:", "pipeline probe" in text)
        print("text contains table value:", "66" in text)
        annotations = reader.pages[0].get("/Annots") or []
        links = 0
        for annot in annotations:
            obj = annot.get_object()
            action = obj.get("/A")
            if action and action.get("/S") == "/URI":
                links += 1
        print("link annotations:", links)
        print("pdf bytes:", target.stat().st_size)
        out = Path(__file__).resolve().parent.parent / "data" / "pdf_pipeline_probe.pdf"
        out.write_bytes(target.read_bytes())
        print("saved:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
