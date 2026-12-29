"""Show a grounded assessment (build-time helper).

Runs the condition engine over the bundled fixtures and prints the executive
sections with the framework grounding attached.

Run:
    & 'D:\\Economists Hub\\.venv\\Scripts\\python.exe' scripts/show_grounded_assessment.py
"""

from __future__ import annotations

import sys
import tempfile
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics.economic_condition import analyze_economy  # noqa: E402
from config import Settings  # noqa: E402
from db.database import Database  # noqa: E402

sys.path.insert(0, str(ROOT / "tests"))
from conftest import _seed_macro  # noqa: E402


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    with tempfile.TemporaryDirectory() as tmp:
        base = Settings.from_env()
        settings = replace(
            base,
            db_path=Path(tmp) / "hub.db",
            curated_dir=Path(tmp) / "curated",
            fixtures_dir=ROOT / "data" / "fixtures",
            offline=True,
            fred_api_key=None,
            webhook_url=None,
        )
        database = Database(settings.db_path)
        database.init_schema()
        _seed_macro(database)
        assessment = analyze_economy(database, settings)
        for section in assessment.executive_sections:
            print("=" * 90)
            print(section["title"])
            print("-" * 90)
            print(section["body"])
        print("=" * 90)
        print("THEORETICAL BASIS")
        for entry in assessment.theoretical_basis:
            print(f"- {entry.get('label')}: {entry.get('name')}")
            for citation in entry.get("citations", [])[:2]:
                print(f"    {citation}")
        database.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
