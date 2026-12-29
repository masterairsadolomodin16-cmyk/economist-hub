"""End-to-end test: the thirteen-step release scenario.

One high-impact USD release travels the whole system:

    1. receive the calendar event      8. recalculate economic momentum
    2. store the event                 9. generate the executive assessment
    3. detect the actual release      10. identify the economic risks
    4. calculate the surprise          11. trigger the notification
    5. read the USD direction          12. update the dashboard
    6. update the USD regime           13. preserve the historical record
    7. update the health score

Everything is deterministic and offline: the calendar provider and the webhook
endpoint are replaced by in-process doubles, so the test never touches the
network and never depends on a live release.
"""

from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from analytics.economic_condition import analyze_economy, run_assessment
from analytics.usd_regime import compute_regime
from connectors.calendar.models import CalendarEvent
from connectors.calendar.surprise import DIRECTION_BULLISH
from db.database import Database
from pipelines.notify import WebhookNotifier
from pipelines.sync_hub import sync_calendar

from test_economic_condition import _seed_economy  # noqa: E402  (shared fixture)


# ---------------------------------------------------------------------------
# doubles
# ---------------------------------------------------------------------------
class _FakeCalendarClient:
    """A calendar provider that returns a fixed set of events."""

    name = "fixture"

    def __init__(self, events: list[CalendarEvent]) -> None:
        self.events = events
        self.calls = 0

    def fetch_events(self, currencies=None):  # noqa: ANN001 - provider protocol
        self.calls += 1
        return list(self.events)


class _FakeResponse:
    status_code = 200
    text = "ok"


class _FakeSession:
    """A requests-like session that records posts instead of sending them."""

    def __init__(self) -> None:
        self.posts: list[dict] = []

    def post(self, url, **kwargs):  # noqa: ANN001 - requests protocol
        self.posts.append({"url": url, **kwargs})
        return _FakeResponse()


def _released_event() -> CalendarEvent:
    """A high-impact USD release printed two hours ago."""
    stamp = datetime.now(timezone.utc) - timedelta(hours=2)
    return CalendarEvent(
        source="fixture",
        event_name="Non-Farm Payrolls Change",
        currency="USD",
        release_time_utc=stamp.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        impact="High",
        actual=250.0,
        forecast=180.0,
        previous=200.0,
        unit="K",
    )


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture()
def live_settings(settings):
    """Offline settings with a webhook endpoint and a full macro history."""
    return replace(
        settings,
        webhook_url="https://hooks.example.invalid/economist-hub",
        export_parquet=False,
    )


@pytest.fixture()
def economy_db(db: Database, live_settings):
    """A database holding a coherent expanding economy."""
    _seed_economy(db, hot=True)
    return db


# ---------------------------------------------------------------------------
# the scenario
# ---------------------------------------------------------------------------
def test_thirteen_step_release_scenario(economy_db: Database, live_settings):
    """Walk a release through every stage of the platform."""
    session = _FakeSession()
    notifier = WebhookNotifier(
        live_settings.webhook_url,
        session=session,
        db=economy_db,
    )
    client = _FakeCalendarClient([_released_event()])

    # -- 1. receive the calendar event ---------------------------------
    fetched = client.fetch_events(currencies=["USD"])
    assert len(fetched) == 1
    assert fetched[0].currency == "USD"
    assert fetched[0].impact == "High"

    # -- 2./3. store the event and detect the actual release ------------
    report = sync_calendar(
        economy_db,
        live_settings,
        clients=[client],
        notifier=notifier,
        alert_window_hours=24,
    )
    assert report.inserted_events == 1
    assert report.newly_released == 1

    stored = economy_db.calendar_events(currency="USD", status="released")
    assert len(stored) == 1
    row = stored[0]
    assert row["event_name"] == "Non-Farm Payrolls Change"
    assert row["actual"] == pytest.approx(250.0)
    assert row["forecast"] == pytest.approx(180.0)
    assert row["previous"] == pytest.approx(200.0)

    # -- 4. calculate the surprise -------------------------------------
    assert row["surprise"] == pytest.approx(70.0)
    assert row["surprise_pct"] == pytest.approx(38.888, abs=0.01)

    # -- 5. read the USD directional interpretation ---------------------
    # A payrolls beat is hawkish for the dollar.
    assert row["polarity_signal"] == DIRECTION_BULLISH

    # -- 6. update the USD regime --------------------------------------
    regime = compute_regime(economy_db, live_settings)
    assert -100.0 <= regime.regime_score <= 100.0
    assert regime.regime_label
    assert 0.0 <= regime.confidence <= 1.0
    economy_db.record_regime(regime.to_dict())

    # -- 7. update the economic health score ---------------------------
    assessment = analyze_economy(economy_db, live_settings)
    assert 0.0 <= assessment.health_score <= 100.0
    assert assessment.condition
    assert len(assessment.dimensions) == 8

    # -- 8. recalculate the economic momentum --------------------------
    assert isinstance(assessment.momentum, float)
    for dimension in assessment.dimensions.values():
        assert dimension.change is not None
        assert dimension.direction

    # -- 9. generate the executive assessment --------------------------
    assert assessment.executive_summary
    for section in (
        "OVERALL ECONOMIC CONDITION",
        "ECONOMIC GROWTH",
        "INFLATION ENVIRONMENT",
        "EMPLOYMENT CONDITIONS",
        "CONSUMER HEALTH",
        "BUSINESS ENVIRONMENT",
        "FEDERAL RESERVE & MONETARY POLICY",
        "ECONOMIC RISKS",
        "ECONOMIC OUTLOOK",
        "USD FUNDAMENTAL IMPLICATION",
    ):
        assert section in assessment.executive_summary

    # -- 10. identify the economic risks -------------------------------
    assert assessment.risks
    for index, risk in enumerate(assessment.risks, start=1):
        assert risk["rank"] == index
        assert risk["title"]
        assert isinstance(risk["indicators"], list)

    # -- 11. trigger the notification ----------------------------------
    assert report.alerts_sent == 1
    assert len(session.posts) == 1
    payload = session.posts[0]["json"]
    assert "Non-Farm Payrolls Change" in payload["title"]
    assert payload["surprise"] == pytest.approx(70.0)
    assert payload["bias"] == DIRECTION_BULLISH
    assert payload["event_id"] == row["event_id"]

    # -- 12. the dashboard can read the result -------------------------
    from app import SETTINGS as APP_SETTINGS  # noqa: PLC0415 - imported late on purpose

    assert APP_SETTINGS is not None
    dashboard_view = economy_db.latest_economic_assessment()
    assert dashboard_view is None  # nothing persisted yet - see step 13

    # -- 13. preserve the historical record ----------------------------
    run_assessment(economy_db, live_settings, persist=True)
    history = economy_db.economic_assessment_history()
    assert history
    assert history[0]["health_score"] is not None
    assert economy_db.latest_economic_assessment() is not None

    regime_rows = economy_db.regime_history()
    assert regime_rows
    assert regime_rows[0]["regime_score"] is not None


def test_duplicate_release_does_not_alert_twice(economy_db: Database, live_settings):
    """The same release must never produce a second notification."""
    session = _FakeSession()
    notifier = WebhookNotifier(live_settings.webhook_url, session=session, db=economy_db)
    client = _FakeCalendarClient([_released_event()])

    first = sync_calendar(
        economy_db, live_settings, clients=[client], notifier=notifier, alert_window_hours=24
    )
    assert first.alerts_sent == 1
    assert len(session.posts) == 1

    second = sync_calendar(
        economy_db, live_settings, clients=[client], notifier=notifier, alert_window_hours=24
    )
    # The event is no longer a *new* release, so nothing is sent again.
    assert second.newly_released == 0
    assert second.alerts_sent == 0
    assert len(session.posts) == 1

    # ... and even when it is offered again as a candidate, the delivery
    # record blocks it.
    event_id = economy_db.calendar_events(currency="USD")[0]["event_id"]
    assert economy_db.has_webhook_for(event_id) is True


def test_offline_run_needs_no_credentials(live_settings, tmp_path):
    """The platform runs on fixtures with no API key and no webhook."""
    from config import Settings

    offline = replace(
        live_settings,
        fred_api_key=None,
        webhook_url=None,
        db_path=tmp_path / "offline.db",
        fixtures_dir=Settings.from_env().fixtures_dir,
    )
    database = Database(offline.db_path)
    database.init_schema()
    _seed_economy(database, hot=True)

    assessment = analyze_economy(database, offline)
    assert assessment.health_score > 0
    assert assessment.executive_summary
    database.close()


@pytest.mark.skipif(
    os.environ.get("ECONOMIST_HUB_SKIP_DASHBOARD_TEST") == "1",
    reason="dashboard render test disabled",
)
def test_dashboard_renders_with_the_stored_assessment(economy_db: Database, live_settings):
    """The terminal renders the assessment the pipeline just produced."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    run_assessment(economy_db, live_settings, persist=True)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    previous = os.environ.get("DB_PATH")
    os.environ["DB_PATH"] = str(live_settings.db_path)
    try:
        app = AppTest.from_file(os.path.join(root, "app.py"), default_timeout=120)
        app.run()
    finally:
        if previous is None:
            os.environ.pop("DB_PATH", None)
        else:
            os.environ["DB_PATH"] = previous

    assert not app.exception, [str(exc) for exc in app.exception]
    # The decision terminal is the first screen: the health score, the
    # condition, the cycle, the recession risk and the USD regime are all on
    # screen, and the printable document can be built from it.
    rendered = " ".join(block.value for block in app.markdown)
    assert "Decision terminal" in rendered
    assert "Economic health score" in rendered
    assert "Recession risk" in rendered
    assert "USD regime" in rendered
    assert "The printable decision terminal" in rendered
    assert any(
        "Build the printable decision terminal" in str(button.label)
        for button in app.button
    )
