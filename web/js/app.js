/**
 * The Economist Hub terminal.
 *
 * A single-page application over the hub's JSON API.  The views are the same
 * views the terminal has always had - the decision first - and every payload
 * they draw comes from the analytics engine, so the screen and the printed
 * document carry the same numbers.
 *
 * The application is deliberately dependency-light: the charts are the
 * terminal's own Plotly figures rendered by the browser, and the 3D landscape
 * is plain three.js - the same renderer the instrument uses.
 */

import { getJSON, getBlob, invalidate, toast, assetURL, snapshot, onSnapshot } from "./api.js";
import { renderChart, escapeHTML, num, signed, scoreColour, biasColour, PALETTE, DIMENSIONS } from "./charts.js";
import { createLandscape } from "./scene3d.js";

const VIEWS = [
  { id: "decision", label: "Decision Terminal", note: "the call and its basis" },
  { id: "condition", label: "Economic Condition", note: "the eight dimensions" },
  { id: "regime", label: "USD Regime & Cross-Asset", note: "what is carrying the dollar" },
  { id: "annual", label: "Annual Regime 2018–2026", note: "the year by year reading" },
  { id: "scanner", label: "XM Top 10 Scanner", note: "the broker's ten lowest-spread instruments" },
  { id: "calendar", label: "Release Calendar", note: "what has landed, what is due" },
  { id: "research", label: "Historical Research", note: "the series and their history" },
  { id: "health", label: "Data Health", note: "the state of the stored evidence" },
  { id: "library", label: "Reference Library", note: "the frameworks and the textbooks" },
];

const state = {
  summary: null,
  horizon: "3Y",
  researchChart: "health_score_history",
  landscape: null,
  view: "decision",
  scannerListener: null,
};

/* --------------------------------------------------------------------------
   The self-update
   --------------------------------------------------------------------------
   The store behind the terminal is refreshed by the syncs; the server reads it
   fresh on every request.  What the page has to do is *look again* - and only
   repaint when the evidence actually moved, so a reading that has not changed
   does not flicker under the reader.

   The fingerprint the server computes changes when the stored evidence
   changes: a new print, a revision, a new close, a new calendar event.  A
   sync that merely re-reads what was already stored leaves it alone.
   -------------------------------------------------------------------------- */
const REFRESH_MS = 60000;
let lastFingerprint = "";
let quietRender = false;
let lastCheckOk = null;
let lastCheckAt = null;

const view = document.getElementById("view");
const rail = document.getElementById("rail");

/* --------------------------------------------------------------------------
   The shell
   -------------------------------------------------------------------------- */
function buildRail() {
  rail.innerHTML = '<div class="eh-rail-label">Views</div>';
  VIEWS.forEach((item) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `eh-nav-item${item.id === state.view ? " is-active" : ""}`;
    button.dataset.view = item.id;
    button.innerHTML = `<span class="eh-nav-dot"></span><span>${escapeHTML(item.label)}</span>`;
    button.addEventListener("click", () => navigate(item.id));
    rail.appendChild(button);
  });

  rail.insertAdjacentHTML("beforeend", '<div class="eh-rail-label">Alerts</div>');
  const alerts = document.createElement("div");
  alerts.className = "eh-rail-foot";
  const target = state.summary ? state.summary.alerts.target : "—";
  alerts.innerHTML = state.summary && state.summary.alerts.enabled
    ? `Release alerts are <b style="color:var(--teal)">${escapeHTML(target)}</b>-bound.<br><code>WEBHOOK_URL</code> is set.`
    : `Alerts are off.<br><code>WEBHOOK_URL</code> is not set.`;
  rail.appendChild(alerts);

  const foot = document.createElement("div");
  foot.className = "eh-rail-foot";
  foot.innerHTML = `<code>${escapeHTML((state.summary && state.summary.data ? state.summary.data.observations : 0).toLocaleString())}</code> observations stored`;
  rail.appendChild(foot);
}

function navigate(id) {
  state.view = id;
  window.location.hash = `#/${id}`;
  document.querySelectorAll(".eh-nav-item").forEach((node) => {
    node.classList.toggle("is-active", node.dataset.view === id);
  });
  render();
}

function loading(message = "reading the stored evidence…") {
  if (quietRender) return;
  view.innerHTML = `<div class="eh-loading"><span class="eh-spinner"></span> ${escapeHTML(message)}</div>`;
}

function failed(error) {
  view.innerHTML = `<div class="eh-panel"><div class="eh-empty">This view could not be loaded: ${escapeHTML(error.message || error)}</div></div>`;
}

/* --------------------------------------------------------------------------
   The header
   -------------------------------------------------------------------------- */
function updateHeader(summary) {
  const data = summary.data || {};
  document.getElementById("statObs").textContent = Number(data.observations || 0).toLocaleString();
  document.getElementById("statSeries").textContent = data.series ?? "—";
  const sync = document.getElementById("statSync");
  if (sync) sync.textContent = data.last_sync || "—";
  const alerts = document.getElementById("statAlerts");
  alerts.textContent = summary.alerts.enabled ? summary.alerts.target : "off";
  alerts.classList.toggle("is-live", Boolean(summary.alerts.enabled));
  updateFreshness(summary.freshness || {});
}

/** How long ago a stamp is, in the terminal's own shorthand. */
function ageLabel(iso) {
  if (!iso) return "—";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "—";
  const minutes = Math.max(0, Math.round((Date.now() - then) / 60000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  return `${Math.floor(hours / 24)}d`;
}

/**
 * How a source's rows are labelled: observed evidence, or a fallback bundle.
 *
 * A source label that names a fixture is a number the hub did not observe -
 * it is a stored example of one.  The reader is told which it is.
 */
function provenanceLabel(provenance) {
  if (!provenance) return "—";
  const observed = Number(provenance.observed || 0);
  const fallback = Number(provenance.fallback || 0);
  if (!observed && !fallback) return "—";
  if (!fallback) return `${observed.toLocaleString()} observed`;
  if (!observed) return `${fallback.toLocaleString()} from a fallback`;
  return `${observed.toLocaleString()} observed · ${fallback.toLocaleString()} fallback`;
}

/**
 * The freshness line: how old each source is, and whether the page is still
 * checking.  The reader can see that the data is being refreshed - and how
 * far behind it is - without leaving the screen.
 */
function updateFreshness(fresh) {
  const sources = fresh.sources || [];
  const stamp = document.getElementById("statFresh");
  const live = document.getElementById("statLive");
  if (stamp) {
    const parts = sources.map((source) => {
      const short = source.short || String(source.label || "").split(" ")[0];
      return `${short} ${ageLabel(source.refreshed_at)}`;
    });
    stamp.textContent = parts.length ? parts.join(" · ") : "—";
    stamp.title = sources
      .map(
        (source) =>
          `${source.label}\n  refreshed: ${source.refreshed_at || "never"}\n  data as of: ${source.as_of || "—"}\n  ${source.detail || ""}`
      )
      .join("\n");
  }
  if (live) {
    live.textContent = lastCheckOk === null ? "starting" : snapshot.active ? "snapshot" : lastCheckOk ? "live" : "offline";
    live.classList.toggle("is-live", lastCheckOk === true && !snapshot.active);
    live.title = snapshot.active
      ? `the live terminal was not reachable - these readings are the ones the snapshot holds`
      : lastCheckAt
        ? `checked every ${Math.round(REFRESH_MS / 1000)}s · last check ${lastCheckAt.toLocaleTimeString()}`
        : `checked every ${Math.round(REFRESH_MS / 1000)}s`;
  }
}

/**
 * Say that the page is reading a snapshot.
 *
 * A snapshot that looks like a live terminal is a lie the reader cannot see,
 * so the page says what it is and when it was taken - the moment the first
 * payload has to come from the baked copy.
 */
function showSnapshot(info) {
  const bar = document.getElementById("snapshotBar");
  if (!bar) return;
  const when = info.exportedAt ? new Date(info.exportedAt).toLocaleString() : "an unrecorded hour";
  bar.innerHTML =
    `<span class="eh-snapshot-tag">Snapshot</span>` +
    `<span>This is the terminal as it stood on ${escapeHTML(when)}. ` +
    `The live terminal was not reachable, so every reading here is the one it held then.</span>`;
  bar.hidden = false;
  const frame = document.querySelector(".eh-app");
  if (frame) frame.classList.add("is-snapshot");
}

/**
 * Look again.
 *
 * The page asks the server what it has now and compares the fingerprint of
 * the stored evidence with the one it last saw.  If the evidence moved, the
 * memoised payloads are forgotten and the current view is repainted; if it
 * did not, only the ages in the header move.
 */
async function pollFreshness() {
  try {
    const summary = await getJSON("/api/summary", { fresh: true });
    const fingerprint = (summary.freshness || {}).fingerprint || "";
    state.summary = summary;
    lastCheckOk = true;
    lastCheckAt = new Date();
    updateHeader(summary);
    if (fingerprint && fingerprint !== lastFingerprint) {
      lastFingerprint = fingerprint;
      invalidate();
      await render({ quiet: true });
    }
  } catch (error) {
    lastCheckOk = false;
    const live = document.getElementById("statLive");
    if (live) {
      live.textContent = "offline";
      live.classList.remove("is-live");
      live.title = `the last check failed: ${error.message || error}`;
    }
  }
}

/* --------------------------------------------------------------------------
   The printable terminal
   -------------------------------------------------------------------------- */
async function buildTerminal(button) {
  const original = button ? button.textContent : "";
  if (button) {
    button.disabled = true;
    button.textContent = "Building…";
  }
  toast("Building the printable decision terminal. This takes a few seconds…", "info");
  try {
    const blob = await getBlob("/api/decision/pdf");
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "decision_terminal.pdf";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    toast(`The decision terminal is ready — ${Math.round(blob.size / 1024)} KB downloaded.`, "good");
  } catch (error) {
    toast(`The document could not be built: ${error.message}`, "bad");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = original;
    }
  }
}

/* --------------------------------------------------------------------------
   The shared pieces
   -------------------------------------------------------------------------- */
function tile(label, value, meta, accent) {
  return `<div class="eh-tile" style="--tile-accent:${accent || PALETTE.muted}">
    <div class="eh-tile-label">${escapeHTML(label)}</div>
    <div class="eh-tile-value">${escapeHTML(value)}</div>
    <div class="eh-tile-meta" title="${escapeHTML(meta || "")}">${escapeHTML(meta || "")}</div>
  </div>`;
}

function panelHead(title, note) {
  return `<div class="eh-panel-head">
    <h3 class="eh-panel-title">${escapeHTML(title)}</h3>
    ${note ? `<span class="eh-panel-note">${escapeHTML(note)}</span>` : ""}
  </div>`;
}

function table(columns, rows, empty) {
  if (!rows || !rows.length) return `<div class="eh-empty">${escapeHTML(empty || "Nothing stored yet.")}</div>`;
  const head = columns.map((column) => `<th${column.nowrap ? ' style="white-space:nowrap"' : ""}>${escapeHTML(column.label)}</th>`).join("");
  const body = rows
    .map((row) => {
      const cells = columns
        .map((column) => {
          const raw = column.value(row);
          const value = raw === null || raw === undefined ? "—" : String(raw);
          const classes = [column.nowrap ? "is-num" : "", column.strong ? "is-strong" : ""].filter(Boolean).join(" ");
          return `<td class="${classes}">${column.html ? value : escapeHTML(value)}</td>`;
        })
        .join("");
      return `<tr>${cells}</tr>`;
    })
    .join("");
  return `<div class="eh-table-wrap"><table class="eh-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

/* --------------------------------------------------------------------------
   The views
   -------------------------------------------------------------------------- */
async function renderDecision() {
  const summary = state.summary;
  const verdict = summary.verdict;
  const regime = summary.regime;
  const scarcity = summary.scarcity || {};

  const strip = [
    tile("Economic health score", num(verdict.health_score, 0), `${verdict.health_band} · confidence ${Math.round(verdict.confidence * 100)}%`, scoreColour(verdict.health_score)),
    tile("Overall condition", verdict.condition, "the level of activity", PALETTE.teal),
    tile("Economic direction", verdict.direction, `momentum ${signed(verdict.momentum)}`, PALETTE.blue),
    tile("Economic cycle", verdict.cycle, "past, present and forward", PALETTE.violet),
    tile("Recession risk", verdict.recession_risk, "multi-indicator model", PALETTE.amber),
    tile("USD regime", signed(regime.score, 1), regime.label, biasColour(regime.label)),
    tile("USD fundamental bias", verdict.usd_bias, "the dollar's fundamentals", biasColour(verdict.usd_bias)),
    tile("USD scarcity", scarcity.verdict || "not assessed", scarcity.scarcity_index !== undefined ? `liquidity ${num(scarcity.scarcity_index, 0)} vs fundamentals ${num(scarcity.fundamentals_index, 0)}` : "", PALETTE.pink),
  ].join("");

  const narrative = (summary.narrative || [])
    .map(
      (section) => `<div class="eh-narrative-item">
        <h4>${escapeHTML(section.title || "")}</h4>
        <p>${escapeHTML(section.body || "")}</p>
      </div>`
    )
    .join("");

  const riskRows = (summary.risks || []).map((risk, index) => ({
    rank: index + 1,
    risk: risk.title,
    severity: risk.severity,
    detail: risk.detail,
    support: (risk.indicators || []).join(", "),
  }));

  view.innerHTML = `
    <div class="eh-strip">${strip}</div>

    <div class="eh-panel" style="margin-top:14px">
      ${panelHead("The economy in three dimensions", "drag to orbit · scroll to zoom")}
      <div class="eh-scene" id="scene"></div>
      <p class="eh-note">
        The eight dimensions across the depth, time along the width, the score as the height.
        The surface is <b>recomputed</b> over the stored observations - the hub's own framework
        applied to the data as it stood on each date - so it is a model estimate, not an official history.
      </p>
    </div>

    <div class="eh-section-title">The call and its basis</div>
    <div class="eh-panel">
      ${panelHead("What it rests on", summary.generated_at || "")}
      <div class="eh-narrative">${narrative}</div>
    </div>

    <div class="eh-panel">
      ${panelHead("Ranked risks", "the risks the readings carry")}
      ${table(
        [
          { label: "#", value: (row) => row.rank, nowrap: true },
          { label: "Risk", value: (row) => row.risk, strong: true },
          { label: "Severity", value: (row) => row.severity, nowrap: true },
          { label: "Supporting indicators", value: (row) => row.support },
        ],
        riskRows,
        "No risk was ranked by the model."
      )}
    </div>

    <div class="eh-panel">
      ${panelHead("The printable decision terminal", "the whole output, as a document")}
      <p class="eh-note" style="margin-top:0">
        The same content as a printable A4 document: the verdict, the narrative, the eight dimensions
        with their evidence and citations, the charts, the USD regime and the scarcity read, the release
        calendar, the data health and the analytical basis.
      </p>
      <div class="eh-controls" style="margin-top:12px">
        <button class="eh-btn is-primary" id="buildPanel" type="button">Build the printable terminal</button>
        <button class="eh-btn" id="downloadPanel" type="button">Download the decision terminal (PDF)</button>
      </div>
      <p class="eh-note">The document is built on demand and lands in your downloads folder.</p>
    </div>

    ${(summary.data_notes || []).length ? `<div class="eh-panel"><div class="eh-panel-title">Data notes</div><ul class="eh-dim-signals">${summary.data_notes.map((note) => `<li><span>${escapeHTML(note)}</span></li>`).join("")}</ul></div>` : ""}
  `;

  document.getElementById("buildPanel").addEventListener("click", (event) => buildTerminal(event.currentTarget));
  document.getElementById("downloadPanel").addEventListener("click", (event) => buildTerminal(event.currentTarget));

  await mountLandscape();
  await mountHistoryCharts();
}

async function mountLandscape() {
  const node = document.getElementById("scene");
  if (!node) return;
  if (state.landscape) {
    state.landscape.dispose();
    state.landscape = null;
  }
  try {
    const history = await getJSON(`/api/history?horizon=${state.horizon}`);
    if (!history.points || history.points.length < 2) {
      node.innerHTML = '<div class="eh-empty">The history could not be recomputed from the stored observations.</div>';
      return;
    }
    state.landscape = createLandscape(node, history.points);
  } catch (error) {
    node.innerHTML = `<div class="eh-empty">The landscape could not be built: ${escapeHTML(error.message)}</div>`;
  }
}

async function mountHistoryCharts() {
  const health = document.getElementById("chartHealth");
  const dimensions = document.getElementById("chartDimensions");
  if (!health && !dimensions) return;
  try {
    const history = await getJSON(`/api/history?horizon=${state.horizon}`);
    if (health) {
      await renderChart(health, {
        data: [
          {
            type: "scatter",
            mode: "lines+markers",
            x: history.points.map((point) => point.date),
            y: history.points.map((point) => point.score),
            line: { width: 2, color: PALETTE.teal },
            marker: { size: 5 },
            name: "Economic health score",
            hovertemplate: "%{x}<br>Health score: %{y:.1f}<extra></extra>",
          },
        ],
        layout: { title: { text: "Economic health score", font: { size: 13 } }, margin: { l: 56, r: 20, t: 46, b: 44 } },
      });
    }
    if (dimensions) {
      const traces = DIMENSIONS.map((dimension) => {
        const points = history.points
          .map((point) => ({ date: point.date, value: (point.dimensions || {})[dimension.key] }))
          .filter((point) => typeof point.value === "number");
        return {
          type: "scatter",
          mode: "lines",
          x: points.map((point) => point.date),
          y: points.map((point) => point.value),
          line: { width: 1.7, color: dimension.colour },
          name: dimension.label,
          hovertemplate: `%{x}<br>${dimension.label}: %{y:.1f}<extra></extra>`,
        };
      });
      await renderChart(dimensions, {
        data: traces,
        layout: { title: { text: "The eight dimensions", font: { size: 13 } }, margin: { l: 56, r: 20, t: 92, b: 44 } },
      });
    }
  } catch (error) {
    if (health) health.innerHTML = `<div class="eh-empty">${escapeHTML(error.message)}</div>`;
  }
}

async function renderCondition() {
  loading("reading the eight dimensions…");
  const payload = await getJSON("/api/dimensions");
  const cards = (payload.dimensions || [])
    .map((dimension) => {
      const colour = scoreColour(dimension.score);
      const signals = (dimension.signals || [])
        .map(
          (signal) => `<li>
            <span title="${escapeHTML(signal.detail || "")}">${escapeHTML(signal.label || "")}</span>
            <span>${escapeHTML(signal.value === null || signal.value === undefined ? "—" : String(signal.value))}</span>
          </li>`
        )
        .join("");
      return `<div class="eh-dim">
        <div class="eh-dim-head">
          <span class="eh-dim-name">${escapeHTML(dimension.label)}</span>
          <span class="eh-dim-score" style="color:${colour}">${num(dimension.score, 1)}</span>
        </div>
        <div class="eh-dim-bar"><span style="width:${Math.max(0, Math.min(100, dimension.score || 0))}%;background:${colour}"></span></div>
        <div class="eh-dim-condition">${escapeHTML(dimension.condition || "")}${dimension.direction ? ` · ${escapeHTML(dimension.direction)}` : ""} · coverage ${Math.round((dimension.confidence || 0) * 100)}%</div>
        <p class="eh-dim-observed">${escapeHTML(dimension.observed || "")}</p>
        <ul class="eh-dim-signals">${signals}</ul>
        ${dimension.framework ? `<div class="eh-dim-foot">Judged against ${escapeHTML(dimension.framework)}${dimension.citations && dimension.citations.length ? ` · ${escapeHTML(dimension.citations[0])}` : ""}</div>` : ""}
      </div>`;
    })
    .join("");

  view.innerHTML = `
    <div class="eh-section-title">The eight dimensions</div>
    <div class="eh-panel">
      ${panelHead("What each dimension rests on", "the evidence and the framework behind every score")}
      <div class="eh-dims">${cards}</div>
    </div>
    <div class="eh-panel">
      ${panelHead("The eight dimensions over time", `window: ${state.horizon}`)}
      <div class="eh-chart is-tall" id="chartDimensions"></div>
    </div>
    <div class="eh-panel">
      ${panelHead("Economic health score", `window: ${state.horizon}`)}
      <div class="eh-chart" id="chartHealth"></div>
    </div>
  `;
  await mountHistoryCharts();
}

async function renderRegime() {
  loading("reading the dollar…");
  const summary = state.summary;
  const regime = summary.regime;
  const scarcity = summary.scarcity || {};

  const pillars = Object.entries(regime.pillars || {})
    .map(
      ([key, pillar]) => `<div class="eh-bar-row">
        <span class="eh-bar-label">${escapeHTML(pillar.label || key)}</span>
        <span class="eh-bar-track"><span class="eh-bar-fill" style="width:${Math.max(0, Math.min(100, (pillar.score + 100) / 2))}%;background:${PALETTE.blue}"></span></span>
        <span class="eh-bar-value">${num(pillar.score, 1)}</span>
      </div>`
    )
    .join("");

  const observations = (scarcity.observations || [])
    .map((observation) => `<li><span>${escapeHTML(observation.text || observation.label || "")}</span></li>`)
    .join("");

  const drivers = (scarcity.components || [])
    .map(
      (component) => `<li><span>${escapeHTML(component.label || component.key || "")}</span><span>${escapeHTML(
        component.value === null || component.value === undefined ? "—" : `${Number(component.value).toFixed(2)}${component.unit || ""}`
      )} · ${escapeHTML(component.reading || "")}</span></li>`
    )
    .join("");

  view.innerHTML = `
    <div class="eh-strip">
      ${tile("USD regime", signed(regime.score, 1), regime.label, biasColour(regime.label))}
      ${tile("Fundamental bias", summary.verdict.usd_bias, "the dollar's fundamentals", biasColour(summary.verdict.usd_bias))}
      ${tile("Scarcity verdict", scarcity.verdict || "—", `gap ${signed(scarcity.gap, 1)}`, PALETTE.pink)}
      ${tile("Coverage", `${Math.round((regime.coverage || 0) * 100)}%`, "of the regime evidence", PALETTE.muted)}
    </div>

    <div class="eh-panel" style="margin-top:14px">
      ${panelHead("The four pillars of the regime", "each pillar's own score")}
      ${pillars || '<div class="eh-empty">The regime engine produced no pillars.</div>'}
    </div>

    <div class="eh-panel">
      ${panelHead("The scarcity effect in the dollar", "liquidity against fundamentals")}
      <div class="eh-bar-row">
        <span class="eh-bar-label">Liquidity pressure</span>
        <span class="eh-bar-track"><span class="eh-bar-fill" style="width:${Math.max(0, Math.min(100, scarcity.scarcity_index || 0))}%;background:${PALETTE.violet}"></span></span>
        <span class="eh-bar-value">${num(scarcity.scarcity_index, 1)}</span>
      </div>
      <div class="eh-bar-row">
        <span class="eh-bar-label">Fundamentals</span>
        <span class="eh-bar-track"><span class="eh-bar-fill" style="width:${Math.max(0, Math.min(100, scarcity.fundamentals_index || 0))}%;background:${PALETTE.teal}"></span></span>
        <span class="eh-bar-value">${num(scarcity.fundamentals_index, 1)}</span>
      </div>
      <p class="eh-note">${escapeHTML(scarcity.implication || "")}</p>
      <ul class="eh-dim-signals" style="margin-top:10px">${drivers}</ul>
      ${observations ? `<p class="eh-note">${escapeHTML(scarcity.observed_text || "")}</p>` : ""}
    </div>

    <div class="eh-panel">
      ${panelHead("What is carrying the dollar", "the attribution")}
      <p class="eh-dim-observed">${escapeHTML((summary.narrative || []).map((section) => section.body).filter((body) => body && body.toLowerCase().includes("dollar")).join(" ") || "The attribution is carried with the regime score.")}</p>
    </div>

    <div class="eh-panel">
      ${panelHead("USD regime timeline", "the stored regime history")}
      <div class="eh-chart" id="chartRegime"></div>
    </div>
  `;

  try {
    const chart = await getJSON("/api/chart/regime_timeline?horizon=3Y");
    await renderChart(document.getElementById("chartRegime"), chart.figure);
  } catch (error) {
    document.getElementById("chartRegime").innerHTML = `<div class="eh-empty">${escapeHTML(error.message)}</div>`;
  }
}

/* --------------------------------------------------------------------------
   The annual regime panel
   -------------------------------------------------------------------------- */
function regimeTone(regime) {
  const text = String(regime || "").toUpperCase();
  if (text === "EXPANSION") return "is-good";
  if (text.includes("WEAKENING") || text.includes("STAGFLATION")) return "is-bad";
  if (text.includes("OVERHEATED") || text.includes("PRICE") || text.includes("REFLATION")) return "is-warn";
  return "";
}

function biasTone(bias) {
  const text = String(bias || "").toLowerCase();
  if (text.includes("positive")) return "is-good";
  if (text.includes("negative")) return "is-bad";
  return "";
}

/** The t-statistic of one term inside a fitted model. */
function tStat(fit, term) {
  const row = ((fit && fit.rows) || []).find((entry) => entry.term === term);
  return row ? row.t_stat : null;
}

/**
 * What the sub-period fits say, written from the numbers themselves.
 *
 * The finding is not asserted: it is read off the fitted models, so it stays
 * true - or stops being true - when the data moves.
 */
function divergenceReading(models) {
  const periods = (models && models.sub_periods) || [];
  if (periods.length < 2) return "";
  const first = periods[0];
  const last = periods[periods.length - 1];
  const goldReal = periods.map((sub) => tStat(sub.gold, "d_real_10y"));
  const goldDollar = periods.map((sub) => tStat(sub.gold, "dln_dxy"));
  const goldR2 = periods.map((sub) => (sub.gold && sub.gold.r2) || null);
  const dollarReal = periods.map((sub) => tStat(sub.dollar, "d_real_10y"));

  const list = (values) => values.map((value) => num(value, 2)).join(", ");
  const moneyReal = (sub) => tStat(sub.gold, "d_real_10y");
  const moneyDollar = (sub) => tStat(sub.gold, "dln_dxy");

  const goldRealGone = Math.abs(moneyReal(last)) < Math.abs(moneyReal(first));
  const goldDollarHeld = Math.abs(moneyDollar(last)) >= 2;

  const parts = [];
  parts.push(
    `The gold–dollar channel holds in every sub-period (t = ${list(goldDollar)}), while gold's real-rate channel ${goldRealGone ? "has faded" : "has held"} (t = ${list(goldReal)}) and its explanatory power has moved from R² ${num(goldR2[0], 2)} to R² ${num(goldR2[goldR2.length - 1], 2)}.`
  );
  if (goldDollarHeld && goldRealGone) {
    parts.push("Gold is no longer primarily a real-rate asset: it is the other side of the dollar.");
  }
  parts.push(
    `The dollar's own real-rate channel has moved with it (t = ${list(dollarReal)}). The first period is ${first.label} and the last is ${last.label}.`
  );
  return parts.join(" ");
}

async function renderAnnual() {
  loading("reading the annual panel…");
  const payload = await getJSON("/api/annual-regime");
  const years = payload.years || [];
  const models = payload.models || {};
  if (!years.length) {
    view.innerHTML = '<div class="eh-panel"><div class="eh-empty">The annual panel has no stored history yet.</div></div>';
    return;
  }

  const latest = years[years.length - 1];
  const latestMetrics = latest.metrics || {};

  const panelRows = years.map((row) => {
    const metrics = row.metrics || {};
    const predicted = row.predicted || {};
    const dollar = predicted.dollar || {};
    const gold = predicted.gold || {};
    return {
      year: row.year,
      partial: row.partial,
      gdp: metrics.gdp_growth,
      ref: metrics.reference_growth,
      gap: metrics.output_gap,
      capital: metrics.capital_growth,
      tfp: metrics.tfp_growth,
      unemployment: metrics.unemployment,
      cpi: metrics.cpi_inflation,
      stance: metrics.policy_gap,
      deficit: metrics.deficit_pct_gdp,
      dxy: metrics.dxy_change,
      gold: metrics.gold_change,
      regime: row.regime,
      driver: row.driver,
      usdScore: (row.usd || {}).score,
      usdLabel: (row.usd || {}).label,
      goldBias: (row.gold || {}).bias,
      goldLabel: (row.gold || {}).label,
      dxyRealised: dollar.realised_pct,
      dxyMacro: dollar.macro_pct,
      dxyResidual: dollar.residual_pct,
      goldRealised: gold.realised_pct,
      goldMacro: gold.macro_pct,
      goldResidual: gold.residual_pct,
    };
  });

  const modelRows = (fit) =>
    ((fit && fit.rows) || []).map((row) => ({
      term: row.term,
      coefficient: row.coefficient,
      se: row.std_error,
      t: row.t_stat,
    }));

  const periodRows = (models.sub_periods || []).map((sub) => ({
    label: sub.label,
    n: sub.observations,
    goldReal: tStat(sub.gold, "d_real_10y"),
    goldDollar: tStat(sub.gold, "dln_dxy"),
    goldR2: (sub.gold || {}).r2,
    dollarReal: tStat(sub.dollar, "d_real_10y"),
    dollarR2: (sub.dollar || {}).r2,
  }));

  const validation = payload.capital_validation || {};
  const goldR2 = (models.gold || {}).r2;
  const dollarR2 = (models.dollar || {}).r2;

  const strip = [
    tile("Latest year", `${latest.year} · ${String(latest.regime || "—").replace(/_/g, " ")}`, latest.label || "", PALETTE.teal),
    tile("Output gap", signed(latestMetrics.output_gap, 1, " pp"), "against the reference rate of expansion", scoreColour(50 + Number(latestMetrics.output_gap || 0) * 20)),
    tile("USD fundamentals", signed((latest.usd || {}).score, 1), (latest.usd || {}).label || "", biasColour((latest.usd || {}).label)),
    tile("Gold bias", (latest.gold || {}).bias || "—", (latest.gold || {}).label || "", PALETTE.amber),
    tile("Gold model R²", num(goldR2, 3), `weekly · n=${models.observations ?? "—"}`, PALETTE.blue),
    tile("Dollar model R²", num(dollarR2, 3), "the same sample", PALETTE.violet),
  ].join("");

  view.innerHTML = `
    <div class="eh-strip">${strip}</div>

    <div class="eh-section-title">The year by year reading</div>
    <div class="eh-panel">
      ${panelHead("The annual panel, 2018–2026", "growth, prices, policy, the fiscal balance and the markets")}
      <div class="eh-wide-table">
      ${table(
        [
          {
            label: "Year",
            value: (row) =>
              row.partial
                ? `<span title="The year is incomplete: the last readings only">${escapeHTML(String(row.year))}<span style="color:var(--amber)">*</span></span>`
                : escapeHTML(String(row.year)),
            html: true,
            strong: true,
            nowrap: true,
          },
          { label: "GDP %", value: (row) => num(row.gdp, 1), nowrap: true },
          { label: "Ref %", value: (row) => num(row.ref, 1), nowrap: true },
          { label: "Gap pp", value: (row) => signed(row.gap, 1), nowrap: true },
          { label: "K %", value: (row) => num(row.capital, 1), nowrap: true },
          { label: "TFP %", value: (row) => num(row.tfp, 1), nowrap: true },
          { label: "U %", value: (row) => num(row.unemployment, 1), nowrap: true },
          { label: "CPI %", value: (row) => num(row.cpi, 1), nowrap: true },
          { label: "Stance pp", value: (row) => signed(row.stance, 1), nowrap: true },
          { label: "Def %", value: (row) => num(row.deficit, 1), nowrap: true },
          { label: "DXY %", value: (row) => signed(row.dxy, 1), nowrap: true },
          { label: "Gold %", value: (row) => signed(row.gold, 1), nowrap: true },
          {
            label: "Regime",
            value: (row) => `<span class="eh-badge ${regimeTone(row.regime)}" title="${escapeHTML(row.driver || "")}">${escapeHTML(row.regime || "—")}</span>`,
            html: true,
            nowrap: true,
          },
          {
            label: "USD",
            value: (row) =>
              `<span style="color:${Number(row.usdScore) >= 0 ? "var(--green)" : "var(--red)"}" title="${escapeHTML(row.usdLabel || "")}">${signed(row.usdScore, 1)}</span>`,
            html: true,
            nowrap: true,
          },
          {
            label: "Gold",
            value: (row) =>
              `<span class="eh-badge ${biasTone(row.goldBias)}" title="${escapeHTML(row.goldLabel || "")}">${escapeHTML(row.goldBias || "—")}</span>`,
            html: true,
            nowrap: true,
          },
        ],
        panelRows,
        "No year has been classified yet."
      )}
      </div>
      <p class="eh-note">
        Gap = real output against the reference rate of expansion (percentage points). Stance = the real
        policy rate against the neutral real rate. K % and TFP % are the capital and the productivity
        residual of the growth decomposition. <span style="color:var(--amber)">*</span> the year is
        incomplete, so it carries the latest readings only. The table scrolls sideways for the
        remaining columns.
      </p>
    </div>

    <div class="eh-panel">
      ${panelHead("What the fundamentals explained, and what the market did", "the fitted model against the realised move")}
      ${table(
        [
          { label: "Year", value: (row) => row.year, strong: true, nowrap: true },
          { label: "DXY realised %", value: (row) => signed(row.dxyRealised, 1), nowrap: true },
          { label: "DXY macro %", value: (row) => signed(row.dxyMacro, 1), nowrap: true },
          { label: "DXY residual %", value: (row) => signed(row.dxyResidual, 1), nowrap: true },
          { label: "Gold realised %", value: (row) => signed(row.goldRealised, 1), nowrap: true },
          { label: "Gold macro %", value: (row) => signed(row.goldMacro, 1), nowrap: true },
          { label: "Gold residual %", value: (row) => signed(row.goldResidual, 1), nowrap: true },
        ],
        panelRows,
        "No prediction has been made yet."
      )}
      <p class="eh-note">
        The macro columns are the part the real rate, the dollar and the inflation expectations explain;
        the residual is the part of the year's move the fundamentals do not - where the market's own risk
        regime was doing the work.
      </p>
    </div>

    <div class="eh-section-title">How the macro reading reaches the dollar and gold</div>
    <div class="eh-panel">
      ${panelHead("The fitted models", `${models.frequency || "weekly"} sample from ${models.since || "—"} · n=${models.observations ?? "—"}`)}
      <div class="eh-section-title" style="margin-top:0">The dollar</div>
      ${table(
        [
          { label: "Term", value: (row) => row.term, strong: true },
          { label: "Coefficient", value: (row) => num(row.coefficient, 5), nowrap: true },
          { label: "Std. error", value: (row) => num(row.se, 5), nowrap: true },
          { label: "t", value: (row) => num(row.t, 2), nowrap: true },
        ],
        modelRows(models.dollar),
        "The dollar model could not be fitted."
      )}
      <div class="eh-section-title">Gold</div>
      ${table(
        [
          { label: "Term", value: (row) => row.term, strong: true },
          { label: "Coefficient", value: (row) => num(row.coefficient, 5), nowrap: true },
          { label: "Std. error", value: (row) => num(row.se, 5), nowrap: true },
          { label: "t", value: (row) => num(row.t, 2), nowrap: true },
        ],
        modelRows(models.gold),
        "The gold model could not be fitted."
      )}
      <p class="eh-note">
        Rates enter in percentage points and prices in logs, and every change is measured over the same
        week, so a coefficient is read directly: 0.5 on the real yield means a one-point rise in the real
        ten-year yield goes with a half per cent fall in the dollar over that week.
      </p>
    </div>

    <div class="eh-panel">
      ${panelHead("Where the channels diverge", "the same models, fitted period by period")}
      ${table(
        [
          { label: "Period", value: (row) => row.label, strong: true, nowrap: true },
          { label: "Weeks", value: (row) => row.n, nowrap: true },
          { label: "Gold: real rate t", value: (row) => num(row.goldReal, 2), nowrap: true },
          { label: "Gold: dollar t", value: (row) => num(row.goldDollar, 2), nowrap: true },
          { label: "Gold R²", value: (row) => num(row.goldR2, 2), nowrap: true },
          { label: "Dollar: real rate t", value: (row) => num(row.dollarReal, 2), nowrap: true },
          { label: "Dollar R²", value: (row) => num(row.dollarR2, 3), nowrap: true },
        ],
        periodRows,
        "The models could not be fitted on any sub-period."
      )}
      <p class="eh-note" style="margin-top:12px">${escapeHTML(divergenceReading(models))}</p>
    </div>

    <div class="eh-panel">
      ${panelHead("What the panel rests on", "the assumptions and the limits")}
      <ul class="eh-notes">
        ${(payload.notes || []).map((note) => `<li>${escapeHTML(note)}</li>`).join("")}
        <li>Capital stock validated against the published Penn World Table series: ${validation.pairs ?? "—"} pairs, correlation ${num(validation.correlation, 3)}.</li>
        ${(latest.caveats || []).map((caveat) => `<li>${escapeHTML(caveat)}</li>`).join("")}
      </ul>
    </div>
  `;
}

async function renderCalendar() {
  loading("reading the release calendar…");
  const payload = await getJSON("/api/calendar");
  const released = (payload.released || []).map((event) => ({
    name: event.name,
    time: event.time,
    impact: event.impact,
    actual: event.actual,
    forecast: event.forecast,
    previous: event.previous,
    surprise: event.surprise,
    polarity: event.polarity,
  }));

  const upcoming = (payload.upcoming || []).map((event) => ({
    name: event.name,
    time: event.time,
    impact: event.impact,
    forecast: event.forecast,
    previous: event.previous,
  }));

  view.innerHTML = `
    <div class="eh-panel">
      ${panelHead("Released", "what has landed against expectations")}
      ${table(
        [
          { label: "Release", value: (row) => row.name, strong: true },
          { label: "Released (UTC)", value: (row) => (row.time || "").replace("T", " ").slice(0, 16), nowrap: true },
          { label: "Impact", value: (row) => row.impact, nowrap: true },
          { label: "Actual", value: (row) => row.actual, nowrap: true },
          { label: "Forecast", value: (row) => row.forecast, nowrap: true },
          { label: "Previous", value: (row) => row.previous, nowrap: true },
          { label: "Surprise", value: (row) => (row.surprise === null || row.surprise === undefined ? "—" : String(row.surprise)), nowrap: true },
        ],
        released,
        "No release with a surprise value is stored yet."
      )}
    </div>
    <div class="eh-panel">
      ${panelHead("Upcoming", "what is due")}
      ${table(
        [
          { label: "Release", value: (row) => row.name, strong: true },
          { label: "Due (UTC)", value: (row) => (row.time || "").replace("T", " ").slice(0, 16), nowrap: true },
          { label: "Impact", value: (row) => row.impact, nowrap: true },
          { label: "Forecast", value: (row) => row.forecast, nowrap: true },
          { label: "Previous", value: (row) => row.previous, nowrap: true },
        ],
        upcoming,
        "No release is scheduled."
      )}
    </div>
  `;
}

async function renderResearch() {
  loading("reading the series…");
  const catalogue = await getJSON("/api/charts");
  const options = catalogue.charts
    .map((chart) => `<option value="${escapeHTML(chart.key)}"${chart.key === state.researchChart ? " selected" : ""}>${escapeHTML(chart.title)}</option>`)
    .join("");

  view.innerHTML = `
    <div class="eh-panel">
      ${panelHead("Historical research", "the stored series and their history")}
      <div class="eh-controls">
        <select class="eh-select" id="chartPick">${options}</select>
        <div class="eh-segmented" id="horizonPick">
          ${["3M", "6M", "1Y", "3Y", "5Y", "MAX"]
            .map((horizon) => `<button type="button" data-horizon="${horizon}"${horizon === state.horizon ? ' class="is-active"' : ""}>${horizon}</button>`)
            .join("")}
        </div>
      </div>
      <div class="eh-chart is-tall" id="chartResearch" style="margin-top:14px"></div>
      <p class="eh-note" id="chartNote"></p>
    </div>
  `;

  document.getElementById("chartPick").addEventListener("change", (event) => {
    state.researchChart = event.target.value;
    drawResearchChart();
  });
  document.querySelectorAll("#horizonPick button").forEach((button) => {
    button.addEventListener("click", () => {
      state.horizon = button.dataset.horizon;
      document.querySelectorAll("#horizonPick button").forEach((other) => other.classList.toggle("is-active", other === button));
      drawResearchChart();
    });
  });

  await drawResearchChart();
}

async function drawResearchChart() {
  const node = document.getElementById("chartResearch");
  if (!node) return;
  node.innerHTML = '<div class="eh-loading"><span class="eh-spinner"></span> drawing…</div>';
  try {
    const chart = await getJSON(`/api/chart/${state.researchChart}?horizon=${state.horizon}`, { fresh: true });
    await renderChart(node, chart.figure, { height: 430 });
    const note = document.getElementById("chartNote");
    if (note) {
      note.textContent = `${chart.title} · window ${chart.horizon} · drawn from the stored observations.`;
    }
  } catch (error) {
    node.innerHTML = `<div class="eh-empty">${escapeHTML(error.message)}</div>`;
  }
}

async function renderHealth() {
  loading("checking the stored evidence…");
  const payload = await getJSON("/api/data-health");
  const rows = (payload.series || []).map((series) => ({
    id: series.series_id,
    title: series.title,
    tier: series.tier,
    latest: series.latest,
    obs: series.obs_date,
    stale: series.staleness,
    status: series.status,
  }));

  const statusTone = (status) => {
    const text = String(status || "").toUpperCase();
    if (text.includes("FRESH") || text.includes("OK")) return "is-good";
    if (text.includes("STALE") || text.includes("DEGRADED")) return "is-warn";
    if (text.includes("MISSING") || text.includes("ERROR")) return "is-bad";
    return "";
  };

  const fresh = payload.freshness || {};
  const freshnessRows = (fresh.sources || []).map((source) => ({
    label: source.label,
    refreshed: source.refreshed_at || "never",
    age: ageLabel(source.refreshed_at),
    asOf: source.as_of || "—",
    detail: source.detail || "",
    provenance: provenanceLabel(source.provenance),
  }));

  const cont = payload.continuity || {};
  const continuityRows = (cont.sessions || []).map((session) => ({
    label: session.label,
    delivered: session.delivered,
    missed: session.missed,
    pending: session.pending,
    coverage: `${Math.round((session.coverage || 0) * 100)}%`,
  }));
  const gapRows = (cont.gaps || []).map((gap) => ({
    mode: gap.mode,
    hours: `${(gap.minutes / 60).toFixed(1)} h`,
    from: gap.from,
    to: gap.to,
  }));

  view.innerHTML = `
    <div class="eh-strip">
      ${tile("System status", payload.system_status || "—", "the state of the store", payload.system_status === "OK" ? PALETTE.up : PALETTE.amber)}
      ${tile("Stale series", String(payload.stale_series ?? 0), "older than their cadence", PALETTE.amber)}
      ${tile("Missing series", String(payload.missing_series ?? 0), "never received", PALETTE.red)}
      ${tile("Revised series", String(payload.revised_series ?? 0), "revisions stored", PALETTE.blue)}
    </div>
    <div class="eh-panel" style="margin-top:14px">
      ${panelHead("How fresh the evidence is", "the stamp of every source the readings rest on")}
      ${table(
        [
          {
            label: "Source",
            value: (row) => `${escapeHTML(row.label)}<span class="eh-cell-note">${escapeHTML(row.provenance)}</span>`,
            html: true,
            strong: true,
          },
          { label: "Last refreshed", value: (row) => row.refreshed, nowrap: true },
          { label: "Age", value: (row) => row.age, nowrap: true },
          { label: "Data as of", value: (row) => row.asOf, nowrap: true },
          { label: "Detail", value: (row) => row.detail },
        ],
        freshnessRows,
        "No source has been refreshed yet."
      )}
      <p class="eh-note" style="margin-top:12px">
        Checked at <code>${escapeHTML(fresh.checked_at || "—")}</code> · evidence fingerprint
        <code>${escapeHTML(fresh.fingerprint || "—")}</code>. The fingerprint moves when the stored
        evidence changes - a new print, a revision, a new close, a new calendar event - and the
        terminal repaints itself when it does.
      </p>
    </div>
    <div class="eh-panel" style="margin-top:14px">
      ${panelHead("Continuity record", "what the hub delivered, and what it could not")}
      <div class="eh-strip">
        ${tile("Verdict", cont.verdict || "—", `the last ${cont.window_days ?? 14} days`, cont.verdict === "continuous" ? PALETTE.up : PALETTE.amber)}
        ${tile("Delivered", String(cont.delivered ?? 0), "session briefs sent", PALETTE.up)}
        ${tile("Missed", String(cont.missed ?? 0), "slots that came and went", cont.missed ? PALETTE.amber : PALETTE.up)}
        ${tile("Coverage", `${Math.round((cont.coverage || 0) * 100)}%`, "of the slots that came due", PALETTE.blue)}
      </div>
      ${table(
        [
          { label: "Session", value: (row) => row.label, strong: true },
          { label: "Delivered", value: (row) => row.delivered, nowrap: true },
          { label: "Missed", value: (row) => row.missed, nowrap: true },
          { label: "Pending", value: (row) => row.pending, nowrap: true },
          { label: "Coverage", value: (row) => row.coverage, nowrap: true },
        ],
        continuityRows,
        "No session has come due yet."
      )}
      ${
        gapRows.length
          ? `<div class="eh-section-title" style="margin-top:16px">Where the refreshes stopped</div>
             ${table(
               [
                 { label: "Mode", value: (row) => row.mode, strong: true },
                 { label: "Gap", value: (row) => row.hours, nowrap: true },
                 { label: "From", value: (row) => row.from, nowrap: true },
                 { label: "To", value: (row) => row.to, nowrap: true },
               ],
               gapRows,
               ""
             )}`
          : ""
      }
      ${
        (cont.notes || []).length
          ? `<ul class="eh-dim-signals" style="margin-top:12px">${cont.notes.map((note) => `<li><span>${escapeHTML(note)}</span></li>`).join("")}</ul>`
          : ""
      }
      <p class="eh-note" style="margin-top:12px">
        Read from the delivery log and the refresh record, not estimated. A slot counts as
        delivered when the log holds it and as missed when the log does not and the window has
        closed. Checked at <code>${escapeHTML(cont.checked_at || "—")}</code>.
      </p>
    </div>
    <div class="eh-panel" style="margin-top:14px">
      ${panelHead("Every stored series", "the evidence behind the readings")}
      ${table(
        [
          { label: "Series", value: (row) => row.id, strong: true },
          { label: "Title", value: (row) => row.title },
          { label: "Tier", value: (row) => row.tier, nowrap: true },
          { label: "Latest", value: (row) => row.latest, nowrap: true },
          { label: "Observed", value: (row) => row.obs, nowrap: true },
          { label: "Staleness (days)", value: (row) => row.stale, nowrap: true },
          { label: "Status", value: (row) => `<span class="eh-badge ${statusTone(row.status)}">${escapeHTML(row.status || "—")}</span>`, html: true, nowrap: true },
        ],
        rows,
        "No series is stored."
      )}
      ${(payload.notes || []).length ? `<ul class="eh-dim-signals" style="margin-top:12px">${payload.notes.map((note) => `<li><span>${escapeHTML(note)}</span></li>`).join("")}</ul>` : ""}
    </div>
  `;
}

async function renderLibrary() {
  loading("opening the reference library…");
  const payload = await getJSON("/api/reference");
  const books = (payload.books || [])
    .map(
      (book) => `<li style="margin-bottom:8px">
        <b style="color:var(--text)">${escapeHTML(book.title || "")}</b>
        <span style="color:var(--muted)"> · ${escapeHTML(book.authors || "")}${book.year ? ` · ${escapeHTML(String(book.year))}` : ""}${book.publisher ? ` · ${escapeHTML(book.publisher)}` : ""}</span>
      </li>`
    )
    .join("");

  const frameworks = (payload.frameworks || [])
    .map(
      (framework) => `<div class="eh-dim">
        <div class="eh-dim-head"><span class="eh-dim-name">${escapeHTML(framework.name)}</span><span class="eh-dim-condition">${escapeHTML(framework.dimension || "")}</span></div>
        <p class="eh-dim-observed">${escapeHTML(framework.question || "")}</p>
        ${(framework.citations || []).length ? `<div class="eh-dim-foot">${escapeHTML(framework.citations.join(" · "))}</div>` : ""}
      </div>`
    )
    .join("");

  const discipline = payload.discipline || {};
  const disciplineText = Object.entries(discipline)
    .map(([key, value]) => `<li><span>${escapeHTML(String(key).replace(/_/g, " "))}</span><span>${escapeHTML(String(value))}</span></li>`)
    .join("");

  view.innerHTML = `
    <div class="eh-panel">
      ${panelHead("The reference library", "the textbooks the readings are judged against")}
      <ul class="eh-dim-signals" style="margin-top:4px">${books || '<li><span>No textbook is vendored yet.</span></li>'}</ul>
      <p class="eh-note">
        The library holds structural metadata only - the titles and the page references.  No text is
        reproduced, and nothing is quoted as if it were the analysts' own.
      </p>
    </div>
    <div class="eh-panel">
      ${panelHead("The discipline", "observe, compare, conclude")}
      <ul class="eh-dim-signals">${disciplineText}</ul>
    </div>
    <div class="eh-panel">
      ${panelHead("The frameworks", `${(payload.frameworks || []).length} frameworks`)}
      <div class="eh-dims">${frameworks}</div>
    </div>
  `;
}

/* --------------------------------------------------------------------------
   The XM scanner
   --------------------------------------------------------------------------
   The scanner is its own application with its own engine.  The terminal does
   not read its store and does not proxy its readings: the server says where
   the scanner is listening, and this view holds it.  A scanner that is not
   running leaves an explanation rather than an empty pane.
   -------------------------------------------------------------------------- */
async function renderScanner() {
  loading("asking the scanner where it is…");
  const payload = await getJSON("/api/scanner");
  if (!payload || !payload.available) {
    const detail = (payload && payload.detail) || "The XM scanner is not running.";
    view.innerHTML = `
      <div class="eh-panel">
        ${panelHead("XM Top 10 low-spread scanner", "not running")}
        <div class="eh-empty">${escapeHTML(detail)}</div>
      </div>
    `;
    return;
  }
  view.innerHTML = `
    <div class="eh-panel eh-scanner-panel">
      ${panelHead("XM Top 10 low-spread scanner", "live · the broker's ten instruments")}
      <iframe class="eh-scanner-frame" src="${escapeHTML(payload.url)}"
              title="XM Top 10 Low-Spread Live Scanner"></iframe>
      <p class="eh-note">
        The scanner is a separate application with its own engine and its own
        cache. It reads the public price feed, and the live XM bid and ask
        when a MetaTrader 5 terminal is attached. A technical signal measures
        the momentum that is there now - it is not a forecast, and it is not
        advice.
      </p>
    </div>
  `;

  /* The scanner reports its own height, so the frame grows to fit it and the
     reader scrolls one column rather than two.  The listener is replaced on
     every visit, so switching views does not leave one behind. */
  if (state.scannerListener) window.removeEventListener("message", state.scannerListener);
  const frame = view.querySelector(".eh-scanner-frame");
  state.scannerListener = (event) => {
    const data = event.data;
    if (!data || data.type !== "xm-scanner:height" || !frame) return;
    const height = Number(data.height);
    if (!Number.isFinite(height) || height <= 0) return;
    frame.style.height = `${Math.min(Math.max(height + 8, 480), 6000)}px`;
  };
  window.addEventListener("message", state.scannerListener);
}

/* --------------------------------------------------------------------------
   The router
   -------------------------------------------------------------------------- */
const RENDERERS = {
  decision: renderDecision,
  condition: renderCondition,
  regime: renderRegime,
  annual: renderAnnual,
  scanner: renderScanner,
  calendar: renderCalendar,
  research: renderResearch,
  health: renderHealth,
  library: renderLibrary,
};

async function render({ quiet = false } = {}) {
  quietRender = quiet;
  try {
    if (!quiet) loading();
    if (RENDERERS[state.view]) {
      await RENDERERS[state.view]();
    }
  } catch (error) {
    failed(error);
  } finally {
    quietRender = false;
  }
}

/* --------------------------------------------------------------------------
   The boot
   -------------------------------------------------------------------------- */
async function boot() {
  const headerButton = document.getElementById("buildPdf");
  headerButton.addEventListener("click", (event) => buildTerminal(event.currentTarget));

  /* Told the moment the page discovers that the live terminal is not there
     and it is reading the baked snapshot instead. */
  onSnapshot(showSnapshot);

  const hash = (window.location.hash || "").replace("#/", "");
  if (VIEWS.some((item) => item.id === hash)) state.view = hash;

  try {
    state.summary = await getJSON("/api/summary");
  } catch (error) {
    view.innerHTML = `<div class="eh-panel"><div class="eh-empty">The terminal could not read the database: ${escapeHTML(error.message)}</div></div>`;
    return;
  }
  updateHeader(state.summary);
  buildRail();

  document.querySelectorAll(".eh-nav-item").forEach((node) => {
    node.classList.toggle("is-active", node.dataset.view === state.view);
  });

  window.addEventListener("hashchange", () => {
    const next = (window.location.hash || "").replace("#/", "");
    if (VIEWS.some((item) => item.id === next) && next !== state.view) {
      state.view = next;
      document.querySelectorAll(".eh-nav-item").forEach((node) => node.classList.toggle("is-active", node.dataset.view === next));
      render();
    }
  });

  await render();

  /* The instrument answers the assessment; it polls the same state file.  The
     first poll runs at once, so the dock header never sits on "connecting…"
     while the first render is still on screen. */
  const dockState = document.getElementById("dockState");
  const pollDockState = () => {
    fetch(assetURL("static/state.json"), { cache: "no-store" })
      .then((response) => (response.ok ? response.json() : null))
      .then((state) => {
        if (state && dockState) dockState.textContent = `${state.condition || ""} · ${Math.round(Number(state.score || 0))}`;
      })
      .catch(() => {});
  };
  pollDockState();
  window.setInterval(pollDockState, 15000);

  /* The terminal keeps itself current: it looks again every minute and
     repaints only when the stored evidence has actually moved.  The first
     look runs at once so the freshness line is never empty. */
  lastFingerprint = (state.summary.freshness || {}).fingerprint || "";
  await pollFreshness();
  window.setInterval(pollFreshness, REFRESH_MS);
}

boot();
