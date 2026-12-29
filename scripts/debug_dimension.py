"""Debug one dimension's signals and grounding (build-time helper)."""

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
    key = sys.argv[1] if len(sys.argv) > 1 else "business"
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
        dimension = assessment.dimensions[key]
        print("condition:", dimension.condition, "score:", dimension.score)
        print("signals:", len(dimension.signals))
        for signal in dimension.signals:
            print("   ", signal)
        print("evidence keys:", list(dimension.evidence))
        print("observed:", dimension.evidence.get("observed"))
        print("assessable:", dimension.evidence.get("assessable"))
        print("missing:", dimension.evidence.get("missing"))
        database.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
