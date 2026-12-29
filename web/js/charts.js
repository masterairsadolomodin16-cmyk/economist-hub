/**
 * The charts.
 *
 * The figures are the terminal's own - the server sends the Plotly figure the
 * printed document carries - so the screen and the paper show the same series.
 * This module only dresses them for the screen: the house colours, the
 * responsive behaviour, and the empty state when a figure carries nothing.
 */

const PALETTE = {
  grid: "rgba(148,163,184,0.12)",
  axis: "#64748b",
  text: "#e6edf6",
  muted: "#93a3b8",
  up: "#22c55e",
  down: "#ef4444",
  amber: "#f59e0b",
  blue: "#38bdf8",
  violet: "#a78bfa",
  pink: "#f472b6",
  teal: "#2dd4bf",
};

export { PALETTE };

/**
 * Draw one figure into a node.
 *
 * @param {HTMLElement} node the container
 * @param {object} figure the Plotly figure, as JSON
 * @param {{height?: number}} options
 */
export async function renderChart(node, figure, options = {}) {
  if (!node) return;
  if (!figure || !figure.data || !figure.data.length) {
    node.innerHTML = '<div class="eh-empty">This chart carries no stored series yet.</div>';
    return;
  }
  const layout = Object.assign({}, figure.layout || {});
  layout.paper_bgcolor = "rgba(0,0,0,0)";
  layout.plot_bgcolor = "rgba(0,0,0,0)";
  layout.margin = layout.margin || { l: 64, r: 26, t: 92, b: 52 };
  layout.font = Object.assign({ family: "Inter, Segoe UI, system-ui, sans-serif", size: 11.5, color: PALETTE.text }, layout.font || {});
  layout.hoverlabel = Object.assign(
    { bgcolor: "#0d1524", bordercolor: "rgba(148,163,184,0.3)", font: { color: PALETTE.text, size: 11.5 } },
    layout.hoverlabel || {}
  );
  layout.legend = Object.assign(
    { orientation: "h", y: 1.11, x: 0, yanchor: "bottom", font: { size: 11, color: PALETTE.muted } },
    layout.legend || {}
  );
  if (options.height) {
    layout.height = options.height;
    layout.autosize = true;
  }

  await window.Plotly.react(node, figure.data, layout, {
    displayModeBar: false,
    responsive: true,
    scrollZoom: false,
    doubleClick: false,
    showTips: false,
  });
}

/**
 * The colour a score earns.
 *
 * The bands are the hub's own: 50 is neutral, so a reading is coloured by how
 * far it sits from it.
 */
export function scoreColour(score) {
  if (score === null || score === undefined || Number.isNaN(score)) return PALETTE.muted;
  if (score >= 60) return PALETTE.up;
  if (score >= 45) return PALETTE.blue;
  if (score >= 35) return PALETTE.amber;
  return PALETTE.down;
}

/** The colour a reading of the dollar earns. */
export function biasColour(bias) {
  const text = String(bias || "").toUpperCase();
  if (text.includes("BULLISH")) return PALETTE.up;
  if (text.includes("BEARISH")) return PALETTE.down;
  return PALETTE.muted;
}

/** A number, or an em dash when it is missing. */
export function num(value, decimals = 1, suffix = "") {
  if (value === null || value === undefined || value === "" || Number.isNaN(Number(value))) return "—";
  return `${Number(value).toFixed(decimals)}${suffix}`;
}

/** A signed number, or an em dash. */
export function signed(value, decimals = 1, suffix = "") {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
  const number = Number(value);
  return `${number >= 0 ? "+" : ""}${number.toFixed(decimals)}${suffix}`;
}

/** An escape hatch for text that goes into the page. */
export function escapeHTML(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** The eight dimensions, in the order the terminal shows them. */
export const DIMENSIONS = [
  { key: "growth", label: "Growth", colour: "#38bdf8" },
  { key: "labor", label: "Labor", colour: "#f59e0b" },
  { key: "inflation", label: "Inflation", colour: "#2dd4bf" },
  { key: "consumer", label: "Consumer", colour: "#a78bfa" },
  { key: "business", label: "Business", colour: "#f472b6" },
  { key: "monetary", label: "Monetary", colour: "#22c55e" },
  { key: "fiscal_trade", label: "Fiscal Trade", colour: "#ef4444" },
  { key: "stability", label: "Stability", colour: "#60a5fa" },
];
