# Final Implementation & Testing Report

**Economist Hub — US Economic & USD Intelligence Terminal**
Phase 2 acceptance verification, 2026-12-28.

Every criterion below was **actually executed**, not asserted. The verification
is a script in the repository:

```bash
python scripts/verify_acceptance.py
```

It exercises the live database, the live code paths and the live network
where the environment allows, and prints the observed evidence for each
criterion. The raw output of the run that produced this report is saved at
[`docs/acceptance-evidence.txt`](acceptance-evidence.txt).

**Result: 28 of 28 criteria PASS, 0 fail, 0 skipped.**

| | |
|---|---|
| Automated test suite | 206 tests, exit 0 |
| Live macro observations | 131 794 across 43 series |
| Stored calendar events | 25 · market quotes 8 |
| Stored economic assessments | 1 · stored USD regimes 6 |
| Database integrity | `PRAGMA integrity_check` → `ok`, 0 foreign-key violations |

> **Scope note.** The health score, the condition labels, the cycle position
> and the recession risk are this platform's own analytical framework. They
> are not official statistics, not NBER recession dating, and are not
> presented as such anywhere in the product.

---

## Addendum — what changed after this report

This report records the **Phase 2** verification of 2026-12-28: 28 criteria and
206 tests. The hub has moved on since, and the report is kept as the record of
that phase rather than rewritten. What is true now:

| | Phase 2 (this report) | Now |
|---|---|---|
| Automated test suite | 206 tests | 342 tests, exit 0 |
| Acceptance criteria | 28 | 32 (`scripts/verify_acceptance.py`) |
| The surface | a Streamlit dashboard | a **web terminal** — a JSON API over the analytics engine (`server/`) and a static front end (`web/`), opened by the native shell |
| The history charts | the stored assessment log (one point) | **recomputed** over the stored observations — the same engine applied to the data as it stood on each date |
| The alerts channel | n8n / Telegram / Pushover | Discord added |

The criteria that were added later, and what they verify:

* **29 — the decision terminal is complete and printable.** The printed document
  carries the whole output: the verdict, the narrative, the eight dimensions
  with their evidence and their citations, the USD regime, the scarcity read,
  the release calendar, the data health and the analytical basis.
* **30 — the USD scarcity read is grounded and travels with the regime.** The
  read observes before it concludes, it is bounded and labelled, it refuses to
  conclude without evidence, and it is attached to the regime as an
  *attribution* - it never enters the regime score, because the liquidity
  pillar already carries the same four drivers.
* **31 — the terminal is a web application over the same engine.** The API
  answers with the engine's own reading and the front end is served.
* **32 — the history charts carry a real line, recomputed from the stored
  data.** The health score history plots dated points, the dimension chart
  plots eight series, and the chart discloses that the series is a model
  estimate rather than an official history.

The current evidence is produced by the same script and printed on demand:

```bash
python scripts/verify_acceptance.py   # the 32 criteria, with the evidence
```

---

## Criterion-by-criterion

### 1. Existing functionality remains operational

| | |
|---|---|
| **Test performed** | Full pytest suite over `tests/` against the live repository |
| **Expected** | Exit code 0, no failures |
| **Actual** | `pytest exit=0 in 4.6s`, 206 tests passed |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt`; test inventory below |
| **Outstanding issue** | None |

Test inventory: `test_calendar_clients` 7 · `test_cross_asset` 7 ·
`test_data_quality` 32 · `test_database` 7 · `test_economic_condition` 21 ·
`test_end_to_end` 4 · `test_market_client` 3 · `test_merge` 7 ·
`test_migrations` 15 · `test_notify` 8 · `test_regime` 6 ·
`test_regime_upgrade` 19 · `test_surprise` 30 · `test_surprise_upgrade` 34 ·
`test_sync_pipeline` 6.

### 2. Historical economic data is preserved

| | |
|---|---|
| **Test performed** | Counted `macro_series` rows and duplicate `(series_id, obs_date, value)` groups; listed the backup snapshots |
| **Expected** | Every observation retained, no duplicated observation value, a verified backup present |
| **Actual** | 133 323 rows across 48 series, all carrying a vintage; **0** duplicated values; 11 observations revised, each kept as an earlier vintage beside the new one (FRED revised the weekly credit-card-loans series between the 18 and the 29 December pull — the original estimate is never overwritten, see `docs/data-sources.md` §6); backup `Economist_Hub_BACKUP_2026-12-28_1124` present with a SHA-256 manifest |
| **Status** | ✅ PASS |
| **Evidence** | `scripts/inspect_state.py`; `docs/acceptance-evidence.txt` |
| **Outstanding issue** | None — the original 66 494 rows of the 14 core series are byte-identical to the pre-upgrade snapshot |

> **A revision is not a duplicate.** The store keeps a revised observation as
> an additional row carrying a new vintage, so one observation date can hold
> two rows when the source revised it — the original estimate is never
> overwritten. What the criterion forbids is the *same value* being stored
> twice, which is what a rewritten history would look like. The check in
> `scripts/verify_acceptance.py` therefore counts duplicated **values** and
> reports the revisions separately.

### 3. FRED integration works with a valid environment key

| | |
|---|---|
| **Test performed** | Live `FredClient` request against `api.stlouisfed.org` using the key from `.env` |
| **Expected** | A successful series response |
| **Actual** | FRED responded to a live series request |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt` |
| **Outstanding issue** | **The key in `.env` must be rotated** — an earlier revision of this repository contained a key, which has been treated as compromised and removed from the source, the docs, the git history and the backup. The replacement belongs in `.env` or the CI secret store. |

### 4. Calendar connectors handle unavailable providers

| | |
|---|---|
| **Test performed** | Live Investing.com calendar request from this host |
| **Expected** | The adapter degrades to its fixture without raising |
| **Actual** | `HTTP 403` from investing.com → "HTML scrape returned no usable events" → "live source unavailable - using the bundled fixture (9 events)" → 8 USD events returned, no exception |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt` (the 403 is visible in the raw output) |
| **Outstanding issue** | Investing.com blocks datacenter IPs. The adapter supports `INVESTING_API_URL` or an Apify actor for production use; Forex Factory remains live. |

### 5. Actual versus forecast calculations are correct

| | |
|---|---|
| **Test performed** | `compute_surprise(0.4, 0.3, 0.2, "CPI m/m", unit="%")` plus the unit test suite |
| **Expected** | surprise `+0.1`, pct `+33.33 %`, direction `bullish_usd` |
| **Actual** | `surprise=0.1 pct=33.33 direction=bullish_usd` |
| **Status** | ✅ PASS |
| **Evidence** | `tests/test_surprise.py` (30 tests) |
| **Outstanding issue** | None |

### 6. Indicator polarity is configurable

| | |
|---|---|
| **Test performed** | Read the default, applied a runtime override, cleared it, read again |
| **Expected** | The override changes the reading and clearing restores the default |
| **Actual** | `default=higher_hawkish` → `with override=higher_dovish` → `after clearing=higher_hawkish` |
| **Status** | ✅ PASS |
| **Evidence** | `tests/test_surprise_upgrade.py` |
| **Outstanding issue** | None — overrides never leak between tests (an autouse fixture resets them) |

### 7. USD regime scoring is transparent

| | |
|---|---|
| **Test performed** | Computed the live regime and checked the scale invariant on every pillar |
| **Expected** | `regime_score == 2 × (score − 50)` on the composite and on all four pillars; per-pillar scores, coverage and confidence exposed |
| **Actual** | `composite=68.0 regime=+36.0 (Moderately Bullish USD) conf=1.00 coverage=1.00`; growth 77.3, inflation 65.9, labor 60.5, liquidity 64.6 (coverage 1.00 each); the invariant holds on every pillar |
| **Status** | ✅ PASS |
| **Evidence** | `docs/regime-scoring.md`; `tests/test_regime_upgrade.py` |
| **Outstanding issue** | None |

### 8. Market proxy data is correctly labelled

| | |
|---|---|
| **Test performed** | Inspected the stored `market_quotes` rows and their source column; compared with the macro tier registry |
| **Expected** | Market data carries a market source and is held separately from official macro data |
| **Actual** | 8 quotes, all `source='yahoo'`; macro and market data live in separate tables with separate provenance tiers (`official` vs `market`) |
| **Status** | ✅ PASS |
| **Evidence** | `analytics/data_quality.py`; `docs/data-sources.md` |
| **Outstanding issue** | None — market quotes are never presented as economic observations |

### 9. Historical charts use actual stored observations

| | |
|---|---|
| **Test performed** | Built the GDPC1 figure from the database and compared the point count with the stored row count |
| **Expected** | The chart plots exactly the stored observations |
| **Actual** | The chart plots **319** points; the database holds **319** GDPC1 observations |
| **Status** | ✅ PASS |
| **Evidence** | `analytics/charts.py`; `docs/acceptance-evidence.txt` |
| **Outstanding issue** | **Fixed during this phase** — `analytics/charts.py` contained a syntax error (`def _figure(go.Figure)`) and `plotly` was not installed in the virtual environment, so the research page silently rendered nothing. Both were corrected, and the dashboard now reports a missing module instead of degrading silently. |

### 10. Notifications do not generate duplicate alerts

| | |
|---|---|
| **Test performed** | Grouped `webhook_log` by `event_id`; ran the same release through the pipeline twice |
| **Expected** | No event id delivered twice; the second run sends nothing |
| **Actual** | 0 event ids delivered more than once; the end-to-end test asserts `alerts_sent == 1` then `alerts_sent == 0` and `has_webhook_for(event_id) is True` |
| **Status** | ✅ PASS |
| **Evidence** | `tests/test_end_to_end.py::test_duplicate_release_does_not_alert_twice` |
| **Outstanding issue** | None — two independent guards: release detection, and the persistent delivery record |

### 11. Data health monitoring works

| | |
|---|---|
| **Test performed** | Ran `assess_data_quality()` against the live database |
| **Expected** | Every tracked series assessed with staleness, revisions and a status |
| **Actual** | 43 series assessed; 17 stale (their publication cadence is slower than the default window), 0 missing, 0 revised; overall system status `DEGRADED` |
| **Status** | ✅ PASS |
| **Evidence** | `analytics/data_quality.py`; the Data Health view in the dashboard |
| **Outstanding issue** | The 17 "stale" series are slow-cadence series (quarterly and monthly) measured against a default window; the per-series `DATA_STALENESS_DAYS` map overrides this and is surfaced in the Data Health view |

### 12. Application errors are logged

| | |
|---|---|
| **Test performed** | Read the most recent structured events |
| **Expected** | Every component run recorded with status, duration and retry count |
| **Actual** | `calendar/sync_calendar:ok`, `fred/sync_macro:ok`, `market/sync_market:ok`; 21 structured events recorded in total, with `duration_ms` and `retry_count` populated |
| **Status** | ✅ PASS |
| **Evidence** | `db/database.py::log_system_event`; `docs/system-health.md` §4 |
| **Outstanding issue** | None |

### 13. Automated tests pass

| | |
|---|---|
| **Test performed** | `pytest tests -q` |
| **Expected** | Exit 0 |
| **Actual** | Exit 0 — 206 passed |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt` |
| **Outstanding issue** | None — the whole suite runs offline |

### 14. Database integrity is verified

| | |
|---|---|
| **Test performed** | `PRAGMA integrity_check` and `PRAGMA foreign_key_check` |
| **Expected** | `ok` and no violations |
| **Actual** | `integrity_check → ok`; `foreign_key_check → 0 violations` |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt` |
| **Outstanding issue** | None |

### 15. Security configuration is reviewed

| | |
|---|---|
| **Test performed** | Checked that `.env` is not tracked, that `.env.example` holds placeholders only, and that the previously exposed key is absent from the git history |
| **Expected** | `.env` untracked, no real secret in the template, no trace of the exposed key in any commit |
| **Actual** | `.env tracked by git: False`; `.env.example contains placeholders only: True`; no credential-shaped token found in any commit (verified with `git grep -E "[0-9a-f]{32}"` across every commit after the history rebuild) |
| **Status** | ✅ PASS |
| **Evidence** | `scripts/scrub_secrets.py`; `.gitignore`; `git log --oneline` shows a single flattened commit |
| **Outstanding issue** | **The exposed key must be rotated at FRED.** The repository is clean; the credential itself is not revoked by a code change. |

### 16. Dashboard remains responsive

| | |
|---|---|
| **Test performed** | Ran the real Streamlit application through `streamlit.testing.v1.AppTest` against the live database |
| **Expected** | The terminal renders without an exception |
| **Actual** | Rendered in **1.7 s** with no exception |
| **Status** | ✅ PASS |
| **Evidence** | `tests/test_end_to_end.py::test_dashboard_renders_with_the_stored_assessment` |
| **Outstanding issue** | None — the deprecated `use_container_width` parameter (15 occurrences, removal date already passed) was replaced with `width=` during this phase |

### 17. VPS deployment instructions are complete

| | |
|---|---|
| **Test performed** | Checked `docs/deployment.md` for the required topics |
| **Expected** | systemd, nginx, backup, health check, migrations, graceful shutdown all covered |
| **Actual** | 6/6 required topics present, plus concurrency safety, recovery matrix, logging and restart recovery |
| **Status** | ✅ PASS |
| **Evidence** | [`docs/deployment.md`](deployment.md) |
| **Outstanding issue** | None — deployment is documented, not executed on a VPS; the Windows path was executed end to end |

### 18. Application operates in mock-data mode without live credentials

| | |
|---|---|
| **Test performed** | Ran the full pipeline into a fresh database with `FRED_API_KEY` and `WEBHOOK_URL` emptied and `--offline` set, then assessed the result |
| **Expected** | Exit 0 and a complete assessment from fixtures alone |
| **Actual** | `offline sync exit=0`; the fresh database holds **43 distinct series / 5 130 observations**; the assessment returns **66.0 · Healthy · STRONG · IMPROVING** with **8/8 dimensions carrying signals and 0 missing indicators** |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt`; `scripts/capture_fixtures.py` |
| **Outstanding issue** | **Fixed during this phase** — the 29 Phase-2 series had no bundled fixtures, so an offline run on a new database could only populate the 14 core series. Fixtures were captured for all 43 series, so the offline path is now complete. |

### 19. Economic Health Score is calculated correctly

| | |
|---|---|
| **Test performed** | Computed the live assessment; checked the band against the score and the dimension weights against 1.0 |
| **Expected** | Score inside 0–100, the band matching the score, the weights normalised |
| **Actual** | `score=65.5 band='Healthy'` (band matches: True); the eight dimension weights sum to exactly 1.0 (True) |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §1; `tests/test_economic_condition.py` |
| **Outstanding issue** | The specification's own weight table sums to 110 %, so the weights are normalised to 100 % while preserving their relative importance. This is documented and asserted by a test. |

### 20. All eight economic dimensions are evaluated

| | |
|---|---|
| **Test performed** | Listed the dimension scores and counted the dimensions with live signals |
| **Expected** | Eight dimensions, each with evidence |
| **Actual** | 8 dimensions evaluated, **8 with live signals**: growth 66, labor 78, inflation 89, consumer 53, business 64, monetary 52, fiscal_trade 34, stability 70 |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt`; `tests/test_economic_condition.py::test_all_eight_dimensions_are_evaluated` |
| **Outstanding issue** | None |

### 21. Economic momentum and direction are correctly distinguished

| | |
|---|---|
| **Test performed** | Read the level, the direction, the momentum and the per-dimension change column; separately asserted the independence of level and trajectory on a strong-but-slowing fixture |
| **Expected** | Level, direction and momentum are three separate fields |
| **Actual** | `level='STRONG' direction='IMPROVING' momentum=+2.31`; per-dimension changes `growth=+8.1, labor=+4.0, inflation=+0.3, consumer=+2.9, business=-4.2, monetary=+0.9, fiscal_trade=-0.3, stability=+1.6`. The fixture test confirms a strong economy that is slowing stays `STRONG` with the direction `DETERIORATING` |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §2; `tests/test_economic_condition.py` |
| **Outstanding issue** | None |

### 22. Economic cycle classification is evidence-based

| | |
|---|---|
| **Test performed** | Read the cycle label and the dimension scores it was derived from |
| **Expected** | The label is derived from growth, labour, inflation, business and momentum |
| **Actual** | `cycle='Early Expansion'` from growth 65.5, labour 78.3, inflation 88.6, business 64.0, momentum +2.31 |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §4 |
| **Outstanding issue** | The cycle engine never emits a "recession" label; the recession-risk model is separate and multi-indicator |

### 23. Executive economic assessment is generated from validated data

| | |
|---|---|
| **Test performed** | Checked all ten required sections and that the quoted score appears verbatim in the narrative |
| **Expected** | Ten sections, every quoted number traceable to the computed object |
| **Actual** | **10/10 sections present**; the quoted score appears verbatim (True); narrative length 3 597 characters |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §7; `tests/test_economic_condition.py::test_executive_summary_has_every_required_section` |
| **Outstanding issue** | The narrative is produced by a deterministic local engine. An LLM may rephrase it but is not in the loop and cannot introduce a fact |

### 24. Economic risks are traceable to supporting indicators

| | |
|---|---|
| **Test performed** | Inspected the risk list, its ranking, severities and supporting indicators |
| **Expected** | Ranked risks, each naming the indicators behind it |
| **Actual** | 2 risks: `#1 Persistent inflation pressure [HIGH]`, `#2 Fiscal vulnerabilities [MODERATE]` — each with an indicator list and a detail sentence |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §5 |
| **Outstanding issue** | Only two risks are currently triggered because no dimension is below its neutral reading; the risk model states explicitly that this is an absence of weak readings, not an absence of risk |

### 25. USD fundamental interpretation is transparent

| | |
|---|---|
| **Test performed** | Read the bias and the per-dimension contributions |
| **Expected** | A bias plus the contributions that produced it |
| **Actual** | `bias=NEUTRAL`; contributions `growth=+1.60, inflation=+3.90, labor=+2.80, monetary=+0.20, composite=+2.10` |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §6 |
| **Outstanding issue** | The fundamental bias is deliberately kept separate from observed FX moves; the cross-asset module reports the divergence instead of hiding it |

### 26. Historical economic assessments are preserved

| | |
|---|---|
| **Test performed** | Read the stored assessment history and the stored regime history |
| **Expected** | Assessments are appended, previous ones never overwritten |
| **Actual** | 1 stored assessment (`2026-12-28T04:32:59Z · 66.6 · Healthy · STRONG · IMPROVING`) and 6 stored regimes |
| **Status** | ✅ PASS |
| **Evidence** | `docs/acceptance-evidence.txt`; `db.economic_assessment_history()` |
| **Outstanding issue** | **Fixed during this phase** — the assessment was computed but never written to the database, so there was no history at all. The sync pipeline now persists an assessment whenever the macro layer changed (or when no assessment exists yet), and `db/upsert_economic_assessment` appends rather than replaces. The history will accumulate from the next scheduled run onward. |

### 27. Incomplete data is clearly disclosed

| | |
|---|---|
| **Test performed** | Counted the indicators listed as missing and the data notes attached to the assessment; checked the `DATA LIMITED` behaviour |
| **Expected** | Missing series are named, never imputed |
| **Actual** | 0 indicators missing on the live database (all 43 series are stored); 1 data note attached, stating that the recession risk is a multi-indicator model output and not an official determination. The engine lists missing indicators by name per dimension, lowers the confidence, and returns `DATA LIMITED` for the recession risk when fewer than three risk indicators exist |
| **Status** | ✅ PASS |
| **Evidence** | `docs/methodology.md` §1.4; `tests/test_economic_condition.py::test_missing_series_are_disclosed` and `::test_recession_risk_is_data_limited_without_indicators` |
| **Outstanding issue** | None — this criterion passes most convincingly on a *sparse* database, which the unit tests exercise directly |

### 28. The main dashboard communicates the overall economic condition immediately

| | |
|---|---|
| **Test performed** | Rendered the real application and inspected the first screen for the headline facts |
| **Expected** | Health score, overall condition, direction, cycle, recession risk and USD bias all on the first screen |
| **Actual** | **6/6 headline facts present** in the first screen: *Economic health score, Overall condition, Economic direction, Economic cycle, Recession risk, USD fundamental bias* |
| **Status** | ✅ PASS |
| **Evidence** | `tests/test_end_to_end.py::test_dashboard_renders_with_the_stored_assessment`; the desktop screenshot below |
| **Outstanding issue** | None — verified in the native window, not only in the test harness |

---

## Desktop application

The user's original complaint was that the shortcut opened a Streamlit console
instead of a real application. That was addressed and then verified by
launching the app:

| Check | Result |
|---|---|
| Window type | Native WebView2 window titled **"Economist Hub"**, owned by `pythonw.exe` |
| Console window | None |
| Browser tab | None |
| Server start-up | Ready in ~1 s on a free port |
| Rendered content | Hero panel with the health score, condition and direction badges (see below) |
| Closing the window | Server tree stopped, port released, no orphan processes |
| Forced termination | The same cleanup, via a Windows job object |
| Second launch | Detected the running instance and exited instead of starting a second server |

Two defects were found and fixed during this verification:

* `streamlit run` **re-execs itself**, so the process holding the port is a
  grandchild of the one the launcher starts. Terminating only the direct child
  left the server running and the port bound. The launcher now kills the whole
  process tree.
* The 64-bit job handle was being truncated to 32 bits by `ctypes`, so
  `AssignProcessToJobObject` silently failed and a force-quit leaked the
  server. The handle signatures are now explicit.

![The Economist Hub desktop window](desktop-window.png)

---

## Defects found and fixed during this phase

| Defect | Severity | Fix |
|---|---|---|
| "Year on year" and "quarter on quarter" lags were hardcoded to 12 and 4 observations, so **a quarterly series was measured over three years and real GDP's "qoq" over a full year** | High | The publication frequency is now read off the observation dates and the lags follow it |
| Growth was measured against its own trailing average, so **every steadily expanding economy scored neutral** | High | Growth is measured against a reference rate of expansion; inflation against the 2 % target; the financial-conditions, curve and stress indicators against their published reference points |
| The federal balance had the **wrong polarity** and was read as a raw monthly print dominated by the tax-filing calendar | Medium | The twelve-month average is used and the reading is the change in the annual balance |
| The yield curve treated a **steep** curve as a warning because the polarity was inverted | Medium | The curve is anchored at the inversion threshold |
| Policy stance was measured against a **nominal** neutral rate, so a 4 % policy rate looked neutral | Medium | The stance is measured in real terms against a real neutral rate, with inflation folded into the gap |
| `analytics/charts.py` had a **syntax error** and `plotly` was not installed — the research page rendered nothing, silently | High | Fixed; the dashboard now reports a missing module instead of degrading silently |
| The economic assessment was **never persisted** — there was no assessment history | Medium | The sync pipeline stores an assessment whenever the macro layer changed |
| The 29 Phase-2 series had **no offline fixtures**, so a fresh offline database was incomplete | Medium | Fixtures captured for all 43 series |
| `use_container_width` is **past its removal date** in Streamlit (15 occurrences) | Low | Replaced with `width=` |
| The desktop app **leaked the server** on a forced exit | Medium | Process-tree kill plus a Windows job object; a second launch is now refused |
| The dimension shrinkage let one strong indicator reach 83/100 | Low | Shrinkage tightened from `0.6 + 0.4×coverage` to `0.5 + 0.5×coverage` |
| The health band and the condition label could **contradict each other** (59.3 → "Stable / Mixed" but "MODERATELY WEAK") | Medium | The condition thresholds are now the health-band thresholds |
| Working-tree line endings had drifted to LF | Low | Restored to CRLF; git's `autocrlf` normalises the stored form |

---

## Outstanding issues

1. **Rotate the FRED key.** The repository is clean, but the credential that
   was committed in an earlier revision must be revoked at FRED and replaced
   in `.env` / the CI secret store. This is the only item that requires an
   action outside the repository.
2. **Investing.com returns HTTP 403 from datacenter IPs.** Production use
   needs `INVESTING_API_URL` or an Apify actor; otherwise the connector uses
   the bundled fixture and says so.
3. **The assessment history starts from this run.** Earlier assessments were
   never stored, so the health-score trend chart has one point until the next
   scheduled runs accumulate more.
4. **The 17 "stale" series in the data-health view** are slow-cadence series
   measured against the default window; the per-series staleness map is the
   intended mechanism and is surfaced, but the default view still reads
   alarming for them.
5. **No backtest is claimed.** The regime engine and the surprise engine are
   transparent scoring frameworks over stored evidence; no claim is made that
   either has been validated against realised market returns.
6. **The desktop path was verified on Windows only.** The VPS path is
   documented and the pipeline is platform-neutral, but it has not been
   deployed to a VPS as part of this work.

---

## Reproducing this report

```bash
python -m pytest tests -q          # 206 tests
python scripts/verify_acceptance.py # the 28 criteria, with the evidence
```

The verification script touches the live database but is otherwise read-only
apart from the assessment it stores through the dashboard render test.
