"""Shared pytest fixtures - every test runs fully offline."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Settings  # noqa: E402
from db.database import Database  # noqa: E402


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    """Offline settings pointing at the bundled fixtures."""
    base = Settings.from_env()
    return replace(
        base,
        db_path=tmp_path / "economist_hub_test.db",
        curated_dir=tmp_path / "curated",
        fixtures_dir=ROOT / "data" / "fixtures",
        offline=True,
        fred_api_key=None,
        webhook_url=None,
        export_parquet=True,
    )


@pytest.fixture()
def db(settings: Settings):
    database = Database(settings.db_path)
    database.init_schema()
    yield database
    database.close()


@pytest.fixture()
def seeded_db(db: Database):
    """A database with a deterministic macro history and calendar events."""
    _seed_macro(db)
    _seed_calendar(db)
    return db


def _seed_macro(db: Database) -> None:
    import math

    series = {
        # Rising CPI -> inflation pillar should read hawkish
        "CPIAUCSL": [300 + i * 0.9 + math.sin(i / 3) * 0.6 for i in range(48)],
        "PCEPILFE": [290 + i * 0.8 for i in range(48)],
        "UNRATE": [4.5 - i * 0.02 for i in range(48)],
        "GDPC1": [22000 + i * 40 for i in range(48)],
        "PCEC96": [16000 + i * 30 for i in range(48)],
        "GCEC1": [3500 + i * 6 for i in range(48)],
        "NETEXC": [-800 + i * 4 for i in range(48)],
        "M2SL": [21000 + i * 120 for i in range(48)],
        "FEDFUNDS": [5.25 - i * 0.01 for i in range(48)],
        "RBUSBIS": [120 + i * 0.08 for i in range(48)],
        "DTWEXBGS": [118 + i * 0.07 for i in range(48)],
    }
    for series_id, values in series.items():
        observations = [
            {
                "obs_date": f"{2022 + i // 12:04d}-{i % 12 + 1:02d}-01",
                "value": value,
                "vintage_date": "2026-12-01",
            }
            for i, value in enumerate(values)
        ]
        db.upsert_macro_observations(series_id, observations)

    # Daily series
    for series_id, base, drift in (("DGS2", 4.0, -0.02), ("DGS10", 4.6, -0.015)):
        observations = [
            {
                "obs_date": f"2026-{9 + i // 30:02d}-{(i % 28) + 1:02d}",
                "value": base + drift * i,
                "vintage_date": "2026-12-01",
            }
            for i in range(28)
        ]
        db.upsert_macro_observations(series_id, observations)


def _seed_calendar(db: Database) -> None:
    from connectors.calendar.merge import merge_events
    from connectors.calendar.models import CalendarEvent

    events = [
        CalendarEvent(
            source="forexfactory",
            event_name="Core CPI m/m",
            currency="USD",
            release_time_utc="2026-12-20T13:30:00Z",
            impact="High",
            actual=0.4,
            forecast=0.2,
            previous=0.2,
            unit="%",
        ),
        CalendarEvent(
            source="forexfactory",
            event_name="ISM Manufacturing PMI",
            currency="USD",
            release_time_utc="2026-12-21T15:00:00Z",
            impact="High",
            actual=55.0,
            forecast=52.0,
            previous=52.0,
        ),
        CalendarEvent(
            source="forexfactory",
            event_name="Unemployment Rate",
            currency="USD",
            release_time_utc="2026-12-22T13:30:00Z",
            impact="High",
            actual=4.4,
            forecast=4.2,
            previous=4.1,
            unit="%",
        ),
    ]
    merged = merge_events(events)
    db.upsert_calendar_events([m.to_dict() for m in merged])
