"""Build the printable Decision Terminal from the stored database.

    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts\\build_decision_report.py

Writes ``data/decision_terminal.pdf`` and prints what it found: the pages, the
charts and the sources it carries.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import get_settings  # noqa: E402

from analytics.decision_report import build_decision_terminal, render_decision_pdf  # noqa: E402

DEFAULT_OUT = ROOT / "data" / "decision_terminal.pdf"


def main() -> int:
    settings = get_settings()
    target = DEFAULT_OUT
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
        if not target.is_absolute():
            target = ROOT / target

    payload = build_decision_terminal(settings.db_path, settings)
    pdf = render_decision_pdf(payload)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pdf)

    charts = payload.get("charts", [])
    rendered = [chart for chart in charts if chart.get("image")]
    failed = [chart for chart in charts if not chart.get("image")]
    print(f"decision terminal written: {target} ({len(pdf):,} bytes)")
    print(f"  generated      : {payload.get('generated_at')}")
    print(f"  health score   : {payload['verdict']['health_score']} ({payload['verdict']['health_band']})")
    print(f"  condition      : {payload['verdict']['condition']} · {payload['verdict']['direction']}")
    print(f"  cycle          : {payload['verdict']['cycle']}")
    print(f"  usd regime     : {payload['regime'].get('regime_score')} ({payload['regime'].get('regime_label')})")
    scarcity = payload.get("scarcity", {})
    print(
        f"  usd scarcity   : {scarcity.get('verdict')} "
        f"(liquidity {scarcity.get('scarcity_index')} vs fundamentals "
        f"{scarcity.get('fundamentals_index')})"
    )
    print(f"  charts         : {len(rendered)} rendered, {len(failed)} failed")
    for chart in failed:
        print(f"    FAILED {chart.get('key')}: {chart.get('error')}")
    print(f"  dimensions     : {len(payload.get('dimensions', []))}")
    print(f"  narrative      : {len(payload.get('narrative', []))} sections")
    print(f"  frameworks     : {len(payload.get('coverage', []))} covered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
