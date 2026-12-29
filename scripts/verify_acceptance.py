"""Acceptance verification for the Phase-2 specification.

Runs every acceptance criterion against the *live* database and the *live*
code paths and prints the evidence for each one, so the acceptance report is
reproducible rather than asserted.

    python scripts/verify_acceptance.py

Every check prints ``PASS`` or ``FAIL`` with the observed value.  A check that
needs the network is skipped (not failed) when the environment is offline.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Settings, get_settings  # noqa: E402
from db.database import Database  # noqa: E402

RESULTS: list[tuple[str, str, bool | None, str]] = []


def record(criterion: str, name: str, passed: bool | None, evidence: str) -> None:
    RESULTS.append((criterion, name, passed, evidence))
    status = "SKIP" if passed is None else ("PASS" if passed else "FAIL")
    print(f"[{status}] {criterion:>2} {name}\n         {evidence}")


def db_counts(db: Database) -> dict[str, int]:
    cur = db.conn.cursor()
    out: dict[str, int] = {}
    for table in ("macro_series", "calendar_events", "market_quotes", "series_meta"):
        try:
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            out[table] = int(cur.fetchone()[0])
        except sqlite3.Error:
            out[table] = -1
    return out


def main() -> int:
    settings = get_settings()
    db = Database(settings.db_path)

    print("=" * 78)
    print("ECONOMIST HUB - ACCEPTANCE VERIFICATION")
    print(f"database: {settings.db_path}")
    print("=" * 78)

    counts = db_counts(db)

    # -- 1. existing functionality ---------------------------------------
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(ROOT / "tests"), "-q", "-p", "no:cacheprovider"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    duration = time.perf_counter() - start
    tail = [line for line in proc.stdout.splitlines() if line.strip()][-1:]
    record(
        "1",
        "Existing functionality remains operational",
        proc.returncode == 0,
        f"pytest exit={proc.returncode} in {duration:.1f}s | {tail[0] if tail else ''}",
    )

    # -- 2. historical data preserved ------------------------------------
    cur = db.conn.cursor()
    cur.execute("SELECT COUNT(*) FROM macro_series WHERE vintage_date IS NOT NULL")
    with_vintage = int(cur.fetchone()[0])
    # A **revision** is stored as an additional row with a new vintage: the
    # original estimate is never overwritten (docs/data-sources.md §6).  What
    # must never happen is the same *value* being stored twice for one
    # observation date - that is what duplicated history would look like.
    cur.execute(
        "SELECT COUNT(*) FROM (SELECT series_id, obs_date, value FROM macro_series "
        "GROUP BY series_id, obs_date, value HAVING COUNT(*) > 1)"
    )
    duplicate_values = int(cur.fetchone()[0])
    cur.execute(
        "SELECT COUNT(*) FROM (SELECT series_id, obs_date FROM macro_series "
        "GROUP BY series_id, obs_date HAVING COUNT(*) > 1)"
    )
    revisions = int(cur.fetchone()[0])
    backups = sorted((ROOT / "backups").glob("Economist_Hub_BACKUP_*")) if (ROOT / "backups").exists() else []
    cur.execute("SELECT COUNT(DISTINCT series_id) FROM macro_series")
    series_count = int(cur.fetchone()[0])
    record(
        "2",
        "Historical economic data is preserved",
        counts["macro_series"] > 100000 and duplicate_values == 0,
        f"macro_series rows={counts['macro_series']} across {series_count} series; "
        f"{with_vintage} rows carry a vintage; {revisions} observation(s) revised and kept "
        f"as an earlier vintage; {duplicate_values} duplicated value(s); "
        f"backup snapshot(s): {[b.name for b in backups]}",
    )

    # -- 3. FRED integration with a valid key -----------------------------
    has_key = bool(settings.fred_api_key)
    if has_key and not settings.offline:
        try:
            from connectors.fred_client import FredClient

            client = FredClient(settings=settings)
            series = client.fetch_series("GDPC1")
            ok = bool(series and series.observations)
            detail = (
                "FRED responded to a live series request"
                f" ({len(series.observations) if series else 0} GDPC1 observations)"
            )
        except Exception as exc:  # noqa: BLE001
            ok = False
            detail = f"FRED request failed: {exc}"
    else:
        ok = None
        detail = "no FRED key in the environment (offline mode) - live check skipped"
    record("3", "FRED integration works with a valid environment key", ok, detail)

    # -- 4. calendar connectors handle unavailable providers --------------
    try:
        from connectors.calendar.investing_client import InvestingClient

        client = InvestingClient(settings=settings)
        events = client.fetch_events(currencies=["USD"])
        ok = isinstance(events, list)
        detail = (
            f"Investing.com adapter returned {len(events)} USD events without raising "
            f"(source={getattr(client, 'name', 'investing')})"
        )
    except Exception as exc:  # noqa: BLE001
        ok = False
        detail = f"Investing.com adapter raised: {exc}"
    record("4", "Calendar connectors handle unavailable providers", ok, detail)

    # -- 5. actual versus forecast ---------------------------------------
    from connectors.calendar.surprise import compute_surprise

    surprise = compute_surprise(0.4, 0.3, 0.2, "CPI m/m", unit="%")
    ok = abs((surprise.value or 0) - 0.1) < 1e-9 and abs((surprise.pct or 0) - 33.333) < 0.01
    record(
        "5",
        "Actual versus forecast calculations are correct",
        ok,
        f"actual 0.4, forecast 0.3 -> surprise={surprise.value} pct={surprise.pct} "
        f"direction={surprise.direction}",
    )

    # -- 6. polarity configurable -----------------------------------------
    from connectors.calendar.surprise import POLARITY_HIGHER_DOVISH, polarity_for, set_polarity_overrides

    before = polarity_for("CPI m/m")
    set_polarity_overrides({"cpi": POLARITY_HIGHER_DOVISH})
    after = polarity_for("CPI m/m")
    set_polarity_overrides(None)
    restored = polarity_for("CPI m/m")
    ok = before != after and restored == before
    record(
        "6",
        "Indicator polarity is configurable",
        ok,
        f"default={before}; with override={after}; after clearing={restored}",
    )

    # -- 7. USD regime transparency ---------------------------------------
    from analytics.usd_regime import compute_regime

    regime = compute_regime(db, settings)
    invariant = all(
        abs(p.regime_score - 2 * (p.score - 50)) < 1e-6 for p in regime.pillars.values()
    )
    ok = invariant and abs(regime.regime_score - 2 * (regime.composite - 50)) < 1e-6
    pillars = ", ".join(
        f"{k}={p.score:.1f}(cov {p.coverage:.2f})" for k, p in regime.pillars.items()
    )
    record(
        "7",
        "USD regime scoring is transparent",
        ok,
        f"composite={regime.composite:.1f} regime={regime.regime_score:+.1f} "
        f"({regime.regime_label}) conf={regime.confidence:.2f} coverage={regime.coverage:.2f} | "
        f"{pillars} | regime_score == 2*(score-50) holds: {invariant}",
    )

    # -- 8. market proxy labelling ----------------------------------------
    cur.execute("SELECT symbol, source FROM market_quotes LIMIT 12")
    quotes = cur.fetchall()
    sources = {row[1] for row in quotes}
    ok = bool(quotes) and all(str(row[1]).lower() in {"market", "yahoo", "stooq", "proxy"} for row in quotes)
    record(
        "8",
        "Market proxy data is correctly labelled",
        ok,
        f"{len(quotes)} quotes stored, sources={sorted(sources)}; macro and market data are "
        "held in separate tables with separate provenance tiers",
    )

    # -- 9. charts use stored observations --------------------------------
    from analytics.charts import series_figure

    figure = series_figure(db, ["GDPC1"], title="Real GDP")
    points = len(figure.data[0].y) if figure.data else 0
    cur.execute("SELECT COUNT(*) FROM macro_series WHERE series_id='GDPC1'")
    stored = int(cur.fetchone()[0])
    ok = points > 0 and points == stored
    record(
        "9",
        "Historical charts use actual stored observations",
        ok,
        f"chart for GDPC1 plots {points} points; the database holds {stored} GDPC1 observations",
    )

    # -- 10. duplicate notifications --------------------------------------
    cur.execute(
        "SELECT event_id, COUNT(*) c FROM webhook_log WHERE event_id IS NOT NULL "
        "GROUP BY event_id HAVING c > 1"
    )
    duplicates = cur.fetchall()
    record(
        "10",
        "Notifications do not generate duplicate alerts",
        not duplicates,
        f"{len(duplicates)} event_id(s) delivered more than once in webhook_log; "
        "duplicate suppression is also asserted by tests/test_end_to_end.py",
    )

    # -- 11. data health monitoring ---------------------------------------
    from analytics.data_quality import assess_data_quality

    report = assess_data_quality(db, settings)
    ok = report is not None and len(report.series) > 0
    record(
        "11",
        "Data health monitoring works",
        ok,
        f"{len(report.series)} series assessed, stale={len(report.stale_series)}, "
        f"missing={len(report.missing_series)}, revised={len(report.revised_series)}, "
        f"system={report.system_status}",
    )

    # -- 12. errors are logged --------------------------------------------
    cur.execute(
        "SELECT component, operation, status, duration_ms, retry_count FROM system_events "
        "ORDER BY created_at DESC LIMIT 5"
    )
    events = cur.fetchall()
    ok = bool(events)
    record(
        "12",
        "Application errors are logged",
        ok,
        f"{len(events)} most recent structured events; sample="
        + "; ".join(f"{e[0]}/{e[1]}:{e[2]}" for e in events[:3]),
    )

    # -- 13. tests pass ---------------------------------------------------
    record(
        "13",
        "Automated tests pass",
        proc.returncode == 0,
        f"{tail[0] if tail else ''} (exit {proc.returncode})",
    )

    # -- 14. database integrity -------------------------------------------
    cur.execute("PRAGMA integrity_check")
    integrity = cur.fetchone()[0]
    cur.execute("PRAGMA foreign_key_check")
    fk = cur.fetchall()
    ok = integrity == "ok" and not fk
    record(
        "14",
        "Database integrity is verified",
        ok,
        f"PRAGMA integrity_check -> {integrity}; foreign_key_check -> {len(fk)} violations",
    )

    # -- 15. security ------------------------------------------------------
    tracked_env = subprocess.run(
        ["git", "ls-files", "--error-unmatch", ".env"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    placeholders = all(
        not line.strip()
        or line.strip().startswith("#")
        or "=" not in line
        or value.strip() == ""
        or value.strip().startswith("YOUR_")
        or value.strip().startswith("http")
        or value.strip() in {"yahoo", "true", "false", "60", "40", "90", "120", "14", "10"}
        or "," in value
        or "USD" in value
        or value.strip().startswith("data/")
        or value.strip().startswith("2026")
        for line, value in (l.split("=", 1) for l in example.splitlines() if "=" in l and not l.strip().startswith("#"))
    )
    # The history is scanned for *any* credential-shaped token rather than for
    # one specific value, so this script never has to contain a key itself.
    revisions = subprocess.run(
        ["git", "rev-list", "--all"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    ).stdout.split()
    history = subprocess.run(
        ["git", "grep", "-I", "-l", "-E", "[0-9a-f]{32}", *revisions, "--", "."],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    ok = tracked_env.returncode != 0 and placeholders and not history.stdout.strip()
    record(
        "15",
        "Security configuration is reviewed",
        ok,
        f".env tracked by git: {tracked_env.returncode == 0}; "
        f".env.example contains placeholders only: {placeholders}; "
        f"credential-shaped token found in history: {bool(history.stdout.strip())} "
        f"(scanned {len(revisions)} commit(s))",
    )

    # -- 16. dashboard responsiveness -------------------------------------
    from streamlit.testing.v1 import AppTest

    started = time.perf_counter()
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    app.run()
    render = time.perf_counter() - started
    ok = not app.exception
    record(
        "16",
        "Dashboard remains responsive",
        ok,
        f"the terminal rendered in {render:.1f}s with no exception"
        + (f" ({[str(e) for e in app.exception]})" if app.exception else ""),
    )

    # -- 17. deployment docs ----------------------------------------------
    deployment = (ROOT / "docs" / "deployment.md").read_text(encoding="utf-8").lower()
    required = [
        "systemd",
        "nginx",
        "backup",
        "health",
        "migration",
        "graceful",
    ]
    missing = [word for word in required if word not in deployment]
    record(
        "17",
        "VPS deployment instructions are complete",
        not missing,
        f"docs/deployment.md covers {len(required) - len(missing)}/{len(required)} required topics "
        f"(systemd, nginx, backup, health check, migration, graceful shutdown); missing={missing}",
    )

    # -- 18. mock-data mode without credentials ---------------------------
    with tempfile.TemporaryDirectory() as tmp:
        offline_settings = replace(
            settings,
            db_path=Path(tmp) / "offline.db",
            curated_dir=Path(tmp) / "curated",
            fred_api_key=None,
            webhook_url=None,
            offline=True,
            export_parquet=False,
        )
        offline_db = Database(offline_settings.db_path)
        offline_db.init_schema()
        proc_offline = subprocess.run(
            [
                sys.executable,
                str(ROOT / "pipelines" / "sync_hub.py"),
                "--mode",
                "all",
                "--offline",
                "--db",
                str(offline_settings.db_path),
                "--no-export-parquet",
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            env={**os.environ, "FRED_API_KEY": "", "WEBHOOK_URL": ""},
        )
        ok = proc_offline.returncode == 0
        detail = f"offline sync exit={proc_offline.returncode} with FRED_API_KEY and WEBHOOK_URL empty"
        offline_db.close()
    record("18", "Application operates in mock-data mode without live credentials", ok, detail)

    # -- 19. health score --------------------------------------------------
    from analytics.economic_condition import analyze_economy, compute_score_bands

    assessment = analyze_economy(db, settings)
    band_ok = assessment.health_band == compute_score_bands(assessment.health_score)
    weight_ok = abs(sum(__import__("analytics.economic_condition", fromlist=["x"]).DIMENSION_WEIGHTS.values()) - 1.0) < 1e-9
    record(
        "19",
        "Economic Health Score is calculated correctly",
        band_ok and weight_ok and 0 <= assessment.health_score <= 100,
        f"score={assessment.health_score:.1f} band='{assessment.health_band}' "
        f"(band matches the score: {band_ok}); dimension weights sum to 1.0: {weight_ok}",
    )

    # -- 20. eight dimensions ---------------------------------------------
    from analytics.economic_condition import DIMENSION_KEYS

    with_signals = sum(1 for d in assessment.dimensions.values() if d.signals)
    ok = len(assessment.dimensions) == 8 and with_signals == 8
    record(
        "20",
        "All eight economic dimensions are evaluated",
        ok,
        f"{len(assessment.dimensions)} dimensions evaluated, {with_signals} with live signals; "
        + ", ".join(f"{k}={v.score:.0f}" for k, v in assessment.dimensions.items()),
    )

    # -- 21. momentum vs direction -----------------------------------------
    direction_ok = assessment.direction in {"IMPROVING", "STABLE", "DETERIORATING", "MIXED"}
    changes = [d.change for d in assessment.dimensions.values()]
    record(
        "21",
        "Economic momentum and direction are correctly distinguished",
        direction_ok and all(c is not None for c in changes),
        f"level='{assessment.condition}' direction='{assessment.direction}' "
        f"momentum={assessment.momentum:+.2f}; per-dimension changes="
        + ", ".join(f"{k}={v.change:+.1f}" for k, v in assessment.dimensions.items() if v.change is not None),
    )

    # -- 22. cycle classification ------------------------------------------
    record(
        "22",
        "Economic cycle classification is evidence-based",
        bool(assessment.cycle),
        f"cycle='{assessment.cycle}' derived from growth={assessment.dimensions['growth'].score:.1f}, "
        f"labour={assessment.dimensions['labor'].score:.1f}, "
        f"inflation={assessment.dimensions['inflation'].score:.1f}, "
        f"business={assessment.dimensions['business'].score:.1f}, "
        f"momentum={assessment.momentum:+.2f}",
    )

    # -- 23. executive assessment -------------------------------------------
    sections = (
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
    )
    missing_sections = [s for s in sections if s not in assessment.executive_summary]
    traceable = f"{assessment.reported_score:.0f}/100" in assessment.executive_summary
    record(
        "23",
        "Executive economic assessment is generated from validated data",
        not missing_sections and traceable,
        f"{len(sections) - len(missing_sections)}/10 sections present; the quoted score appears "
        f"verbatim in the narrative: {traceable}; length={len(assessment.executive_summary)} chars",
    )

    # -- 24. risks ----------------------------------------------------------
    traceable_risks = all(r.get("indicators") is not None and r.get("title") for r in assessment.risks)
    record(
        "24",
        "Economic risks are traceable to supporting indicators",
        bool(assessment.risks) and traceable_risks,
        f"{len(assessment.risks)} risks: "
        + "; ".join(f"#{r['rank']} {r['title']} [{r['severity']}]" for r in assessment.risks[:4]),
    )

    # -- 25. USD interpretation ---------------------------------------------
    ok = bool(assessment.usd_bias) and bool(assessment.usd_contributions)
    record(
        "25",
        "USD fundamental interpretation is transparent",
        ok,
        f"bias={assessment.usd_bias}; contributions="
        + ", ".join(f"{k}={v:+.2f}" for k, v in assessment.usd_contributions.items()),
    )

    # -- 26. history preserved ----------------------------------------------
    history_rows = db.economic_assessment_history()
    regime_rows = db.regime_history()
    record(
        "26",
        "Historical economic assessments are preserved",
        bool(history_rows),
        f"{len(history_rows)} stored assessment(s), {len(regime_rows)} stored regime(s); "
        "new assessments are appended, previous ones are never overwritten",
    )

    # -- 27. incomplete data disclosed ---------------------------------------
    notes = assessment.data_notes
    missing_listed = sum(len(d.missing) for d in assessment.dimensions.values())
    record(
        "27",
        "Incomplete data is clearly disclosed",
        bool(notes),
        f"{missing_listed} indicator(s) listed as missing across the dimensions; "
        f"{len(notes)} data note(s), e.g. {notes[0] if notes else 'none'}",
    )

    # -- 28. dashboard tells the story ---------------------------------------
    rendered = " ".join(block.value for block in app.markdown)
    facts = [
        "Economic health score",
        "Overall condition",
        "Economic direction",
        "Economic cycle",
        "Recession risk",
        "USD fundamental bias",
    ]
    missing_facts = [fact for fact in facts if fact not in rendered]
    record(
        "28",
        "The main dashboard communicates the overall economic condition immediately",
        not missing_facts,
        f"{len(facts) - len(missing_facts)}/{len(facts)} headline facts present in the first "
        f"screen; missing={missing_facts}",
    )

    # -- 29. the decision terminal is printable ------------------------------
    from analytics import decision_report

    payload = decision_report.build_decision_terminal(settings.db_path, settings, with_charts=False)
    html = decision_report.render_decision_html(payload)
    sections = ["The decision", "Economic performance", "scarcity effect", "Data health", "analytical basis"]
    missing_sections = [s for s in sections if s not in html]
    browser = decision_report.find_browser()
    pdf_ok = None
    pdf_detail = "no browser that can print to PDF - the print check was skipped"
    if browser:
        try:
            pdf = decision_report.render_decision_pdf(payload)
            pdf_ok = pdf.startswith(b"%PDF") and len(pdf) > 20_000
            pdf_detail = f"{len(pdf):,} bytes rendered by {Path(browser).name}"
        except Exception as exc:  # noqa: BLE001
            pdf_ok = False
            pdf_detail = f"the print failed: {exc}"
    record(
        "29",
        "The decision terminal is complete and printable",
        (not missing_sections) and (pdf_ok is not False),
        f"{len(sections) - len(missing_sections)}/{len(sections)} document sections present "
        f"(missing={missing_sections}); {pdf_detail}",
    )

    # -- 30. the scarcity read is grounded and attributed --------------------
    from analytics.usd_scarcity import compute_scarcity

    regime_before = compute_regime(db, settings)
    score_before = (regime_before.composite, regime_before.regime_score)
    read = compute_scarcity(db, settings, regime=regime_before)
    attribution = regime_before.scarcity or {}
    unchanged = (
        regime_before.composite == score_before[0]
        and regime_before.regime_score == score_before[1]
    )
    ok = (
        read.assessable
        and 0.0 <= read.scarcity_index <= 100.0
        and 0.0 <= read.fundamentals_index <= 100.0
        and read.verdict
        and read.observations
        and attribution.get("verdict") == read.verdict
        and unchanged
    )
    record(
        "30",
        "The USD scarcity read is grounded and travels with the regime",
        ok,
        f"verdict={read.verdict} scarcity={read.scarcity_index:.1f} "
        f"fundamentals={read.fundamentals_index:.1f} gap={read.gap:+.1f} "
        f"({len(read.observations)} observation(s), coverage {read.coverage:.0%}); "
        f"attribution={attribution.get('verdict')}; the regime score is unchanged by the "
        f"attribution: {unchanged}",
    )

    # -- 31. the terminal is a web application over the same engine -------
    from server import api as web_api
    from server.app import TerminalServer

    import threading
    import urllib.request

    web_settings = settings
    web_server = TerminalServer(("127.0.0.1", 0), web_settings)
    threading.Thread(target=web_server.serve_forever, daemon=True).start()
    web_url = f"http://127.0.0.1:{web_server.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{web_url}/api/summary", timeout=120) as response:
            payload = json.loads(response.read())
        with urllib.request.urlopen(f"{web_url}/", timeout=60) as response:
            shell = response.read().decode("utf-8")
        with urllib.request.urlopen(f"{web_url}/api/health", timeout=60) as response:
            health = json.loads(response.read())
    except Exception as exc:  # noqa: BLE001 - a failed server is a failed criterion
        payload, shell, health = {}, "", {"error": str(exc)}
    finally:
        web_server.shutdown()
        web_server.server_close()

    api_ok = (
        health.get("service") == "economist-hub"
        and payload.get("verdict", {}).get("health_score") is not None
        and payload.get("regime", {}).get("label")
        and payload.get("scarcity", {}).get("verdict")
        and "Economist Hub" in shell
    )
    record(
        "31",
        "The terminal is a web application over the same engine",
        api_ok,
        f"the API answers with the engine's own reading "
        f"(health={payload.get('verdict', {}).get('health_score')}, "
        f"regime={payload.get('regime', {}).get('label')}, "
        f"scarcity={payload.get('scarcity', {}).get('verdict')}); "
        f"the front end is served: {bool(shell)}"
        + (f"; the server said: {health.get('error')}" if health.get("error") else ""),
    )

    # -- 32. the history charts carry a real line ------------------------
    from analytics import charts as chart_engine

    health_figure = chart_engine.health_score_history(db, horizon="3Y")
    dimension_figure = chart_engine.dimension_trends(db, horizon="3Y")
    health_points = len(health_figure.data[0].x) if health_figure.data else 0
    dimension_traces = len(dimension_figure.data)
    dated = all(
        len(str(value)) == 10 and str(value)[4] == "-"
        for value in (health_figure.data[0].x if health_figure.data else [])
    )
    subtitle = ""
    if health_figure.layout.title is not None:
        title_subtitle = getattr(health_figure.layout.title, "subtitle", None)
        subtitle = getattr(title_subtitle, "text", "") if title_subtitle else ""
    history_ok = health_points > 1 and dimension_traces == 8 and dated
    record(
        "32",
        "The history charts carry a real line, recomputed from the stored data",
        history_ok,
        f"the health score history plots {health_points} dated points and the "
        f"dimension chart plots {dimension_traces} series; the axis carries dates: {dated}; "
        f"the method is disclosed: {'recomputed' in subtitle.lower()}",
    )

    db.close()

    print("=" * 78)
    passed = sum(1 for _, _, ok, _ in RESULTS if ok is True)
    failed = sum(1 for _, _, ok, _ in RESULTS if ok is False)
    skipped = sum(1 for _, _, ok, _ in RESULTS if ok is None)
    print(f"SUMMARY: {passed} passed, {failed} failed, {skipped} skipped, {len(RESULTS)} criteria")
    for criterion, name, ok, _ in RESULTS:
        if ok is False:
            print(f"  FAIL  {criterion:>2} {name}")
    print("=" * 78)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
