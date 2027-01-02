"""The freshness evidence - how the terminal answers "is this still true?".

The hub is only useful if the reader can check it.  These tests cover the
stamp of every source the readings rest on, the fingerprint that tells the
screen whether the evidence moved, and the fast refresh that keeps the macro
series current.
"""

from __future__ import annotations

from dataclasses import replace

from db.database import Database
from pipelines.sync_hub import _apply_overrides, build_parser
from server import api


def _seed_macro(
    db: Database,
    series_id: str = "UNRATE",
    obs_date: str = "2026-12-01",
    vintage_date: str = "2026-12-01",
) -> None:
    db.upsert_macro_observations(
        series_id,
        [{"obs_date": obs_date, "value": 4.2}],
        vintage_date=vintage_date,
    )


def _seed_quote(db: Database, symbol: str = "DX-Y.NYB", as_of: str = "2026-12-29T21:00:00Z") -> None:
    db.upsert_market_quotes(
        [
            {
                "symbol": symbol,
                "name": "Dollar index",
                "proxy_for": "DXY",
                "value": 108.2,
                "prev_close": 108.0,
                "change": 0.2,
                "change_pct": 0.18,
                "as_of": as_of,
                "source": "yahoo",
            }
        ]
    )


def _finish_run(db: Database, mode: str, status: str = "ok") -> None:
    run_id = db.start_sync_run(mode)
    db.finish_sync_run(run_id, status, {})


# ---------------------------------------------------------------------------
# The stamps
# ---------------------------------------------------------------------------
def test_freshness_carries_the_stamp_of_every_source(db: Database):
    _seed_macro(db)
    _seed_quote(db)
    _finish_run(db, "macro")
    _finish_run(db, "market")
    _finish_run(db, "calendar")

    fresh = db.freshness()

    assert fresh["macro"]["newest_observation"] == "2026-12-01"
    assert fresh["macro"]["last_run_status"] == "ok"
    assert fresh["macro"]["last_run"]
    assert fresh["market"]["oldest_quote_as_of"] == "2026-12-29T21:00:00Z"
    assert fresh["calendar"]["last_run_status"] == "ok"
    assert fresh["checked_at"]


def test_a_combined_run_is_the_stamp_of_every_source(db: Database):
    """One run that did everything stamps every source."""
    _seed_macro(db)
    _finish_run(db, "all")

    fresh = db.freshness()

    assert fresh["macro"]["last_run"]
    assert fresh["market"]["last_run"]
    assert fresh["calendar"]["last_run"]


def test_the_market_stamp_is_the_stalest_quote(db: Database):
    """A screen that shows four proxies is only as fresh as its stalest one."""
    _seed_quote(db, symbol="DX-Y.NYB", as_of="2026-12-29T21:00:00Z")
    _seed_quote(db, symbol="GC=F", as_of="2026-12-28T21:00:00Z")

    fresh = db.freshness()

    assert fresh["market"]["oldest_quote_as_of"] == "2026-12-28T21:00:00Z"
    assert len(fresh["market"]["quotes"]) == 2


def test_the_market_stamp_follows_the_quotes(db: Database):
    """The bot refreshes the market inside its own cycle, so the quotes are
    the stamp of that refresh - not an older market run."""
    _seed_quote(db)
    _finish_run(db, "market")

    fresh = db.freshness()

    assert fresh["market"]["last_run"]
    assert fresh["market"]["last_run"] >= fresh["market"]["oldest_quote_as_of"]


def test_the_market_line_states_an_older_quote_stamp(db: Database, settings):
    """One quote can carry an older trade stamp than the latest close.

    Yahoo reports the last *trade* of an instrument, which is not always the
    last bar it draws.  The market line says so instead of hiding it.
    """
    _seed_quote(db, as_of="2026-12-21T14:17:45Z")

    payload = api.freshness(db, settings)
    market = next(source for source in payload["sources"] if source["key"] == "market")

    assert "latest close" in market["detail"]
    assert "quotes" in market["detail"]


# ---------------------------------------------------------------------------
# The fingerprint
# ---------------------------------------------------------------------------
def test_the_fingerprint_is_stable_when_nothing_changed(db: Database):
    _seed_macro(db)
    before = db.freshness()["fingerprint"]

    _finish_run(db, "macro")  # a sync that re-read the same data
    after = db.freshness()["fingerprint"]

    assert before == after


def test_the_fingerprint_moves_when_a_print_lands(db: Database):
    _seed_macro(db, obs_date="2026-12-01")
    before = db.freshness()["fingerprint"]

    _seed_macro(db, obs_date="2026-12-02")

    assert db.freshness()["fingerprint"] != before


def _record_revision(db: Database, series_id: str, obs_date: str, value: float, vintage: str) -> None:
    """A revision, the way a sync records it: the new value and the count."""
    db.upsert_macro_observations(
        series_id,
        [{"obs_date": obs_date, "value": value}],
        vintage_date=vintage,
    )
    run_id = db.start_sync_run("macro")
    db.finish_sync_run(run_id, "ok", {"revised_observations": 1})


def test_the_fingerprint_moves_when_a_revision_lands(db: Database):
    """A revision is a new vintage beside the old one - the evidence moved."""
    _seed_macro(db, obs_date="2026-12-01")
    before = db.freshness()["fingerprint"]

    _record_revision(db, "UNRATE", "2026-12-01", 4.4, "2026-12-30")

    assert db.freshness()["fingerprint"] != before


def test_the_fingerprint_moves_when_a_same_day_revision_lands(db: Database):
    """A revision published on the day of the print replaces the row in place.

    The stored dates and the count of observations are all the same, so the
    fingerprint has to digest the prints and the revisions the syncs recorded.
    """
    _seed_macro(db, obs_date="2026-12-01", vintage_date="2026-12-30")
    before = db.freshness()["fingerprint"]

    _record_revision(db, "UNRATE", "2026-12-01", 4.4, "2026-12-30")

    assert db.freshness()["fingerprint"] != before


def test_the_fingerprint_moves_when_the_market_moves(db: Database):
    _seed_quote(db, as_of="2026-12-29T21:00:00Z")
    before = db.freshness()["fingerprint"]

    _seed_quote(db, as_of="2026-12-29T22:00:00Z")

    assert db.freshness()["fingerprint"] != before


# ---------------------------------------------------------------------------
# The payload
# ---------------------------------------------------------------------------
def test_the_api_carries_the_freshness_of_the_sources(db: Database, settings):
    _seed_macro(db)
    _seed_quote(db)
    _finish_run(db, "all")

    payload = api.freshness(db, settings)

    keys = [source["key"] for source in payload["sources"]]
    assert keys == ["macro", "market", "calendar"]
    assert payload["fingerprint"]
    macro = payload["sources"][0]
    assert macro["refreshed_at"]
    assert macro["as_of"] == "2026-12-01"
    assert macro["detail"]


def test_the_summary_route_carries_the_freshness(db: Database, settings):
    _seed_macro(db)

    payload = api.summary(db, settings)

    assert payload["freshness"]["fingerprint"]
    assert payload["freshness"]["sources"]


# ---------------------------------------------------------------------------
# The stamp comes from a run that finished
# ---------------------------------------------------------------------------
def test_the_stamp_comes_from_the_newest_finished_run(db: Database):
    """A run that never finished says nothing about how fresh the data is.

    The host died in the middle of that pull: the newest *finished* run is
    the one that tells the reader when the evidence last moved.
    """
    _finish_run(db, "macro")
    finished_stamp = db.freshness()["macro"]["last_run"]
    assert finished_stamp

    db.start_sync_run("macro")  # a run that never finishes

    fresh = db.freshness()

    assert fresh["macro"]["last_run"] == finished_stamp
    assert fresh["macro"]["last_run_status"] == "ok"
    assert fresh["macro"]["run_state"] == "running"


def test_a_run_that_never_finished_is_counted(db: Database):
    _finish_run(db, "macro")
    db.start_sync_run("macro")
    db.start_sync_run("macro")

    fresh = db.freshness()

    assert fresh["unfinished_runs"] == 2
    assert db.unfinished_run_count() == 2


def test_a_run_that_never_finished_is_stuck_not_running(db: Database):
    """A refresh that has been going for half an hour is not working.

    It is a refresh whose host died in the middle of it, and the reader is
    told the difference.
    """
    db.conn.execute(
        "INSERT INTO sync_runs (mode, started_at, status) VALUES ('macro', ?, 'running')",
        ("2020-01-01T00:00:00Z",),
    )
    db.conn.commit()

    fresh = db.freshness()

    assert fresh["macro"]["run_state"] == "stuck"


def test_a_run_that_is_working_is_running(db: Database):
    db.start_sync_run("macro")

    fresh = db.freshness()

    assert fresh["macro"]["run_state"] == "running"


def test_the_api_reports_the_unfinished_runs(db: Database, settings):
    db.start_sync_run("macro")

    payload = api.freshness(db, settings)

    assert payload["unfinished_runs"] == 1


# ---------------------------------------------------------------------------
# The provenance
# ---------------------------------------------------------------------------
def test_the_provenance_counts_the_rows_of_every_source(db: Database):
    db.upsert_macro_observations(
        "UNRATE", [{"obs_date": "2026-12-01", "value": 4.2}], source="fred"
    )
    db.upsert_macro_observations(
        "GDP", [{"obs_date": "2026-12-01", "value": 100.0}], source="fred-fixture"
    )

    fresh = db.freshness()

    assert fresh["provenance"]["macro"]["fred"] == 1
    assert fresh["provenance"]["macro"]["fred-fixture"] == 1


def test_the_api_tells_an_observed_row_from_a_fallback(db: Database, settings):
    db.upsert_macro_observations(
        "UNRATE", [{"obs_date": "2026-12-01", "value": 4.2}], source="fred"
    )
    db.upsert_macro_observations(
        "GDP", [{"obs_date": "2026-12-01", "value": 100.0}], source="fred-fixture"
    )

    payload = api.freshness(db, settings)

    macro = next(source for source in payload["sources"] if source["key"] == "macro")
    assert macro["provenance"]["observed"] == 1
    assert macro["provenance"]["fallback"] == 1


# ---------------------------------------------------------------------------
# The fast refresh
# ---------------------------------------------------------------------------
def test_the_fast_run_uses_the_short_window(settings):
    args = build_parser().parse_args(["--mode", "macro", "--fast"])

    applied = _apply_overrides(settings, args)

    assert applied.fred_history_lookback_days == settings.fred_fast_lookback_days


def test_an_explicit_window_wins_over_the_fast_one(settings):
    args = build_parser().parse_args(["--mode", "macro", "--fast", "--fred-lookback-days", "7"])

    applied = _apply_overrides(settings, args)

    assert applied.fred_history_lookback_days == 7


def test_the_configured_window_is_used_without_the_fast_flag(settings):
    args = build_parser().parse_args(["--mode", "macro"])

    applied = _apply_overrides(settings, args)

    assert applied.fred_history_lookback_days == settings.fred_history_lookback_days


def test_the_fast_window_is_configurable(settings):
    """The window is a setting, not a constant buried in a script."""
    tuned = replace(settings, fred_fast_lookback_days=45)
    args = build_parser().parse_args(["--mode", "macro", "--fast"])

    applied = _apply_overrides(tuned, args)

    assert applied.fred_history_lookback_days == 45
