/**
 * The terminal's API client.
 *
 * A thin wrapper over fetch: one place that knows how a payload is asked for,
 * how a failure is reported, and how the answer is cached for the life of the
 * session.
 */

const memo = new Map();

/**
 * Fetch a JSON payload.
 *
 * @param {string} path the path under the API root
 * @param {{fresh?: boolean}} options `fresh` skips the memo
 */
export async function getJSON(path, { fresh = false } = {}) {
  if (!fresh && memo.has(path)) {
    return memo.get(path);
  }
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (body && body.error) detail = body.error;
    } catch (error) {
      /* the body was not JSON - the status line is the detail */
    }
    throw new Error(detail);
  }
  const payload = await response.json();
  memo.set(path, payload);
  return payload;
}

/** Forget the memoised payloads - used after a sync or a rebuild. */
export function invalidate() {
  memo.clear();
}

/** Fetch a binary payload. */
export async function getBlob(path) {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error(`${response.status} ${response.statusText}`);
  }
  return response.blob();
}

/* --------------------------------------------------------------------------
   The toast
   -------------------------------------------------------------------------- */
let toastTimer = null;

/**
 * Say something on screen.
 *
 * @param {string} message the text
 * @param {"good"|"bad"|"info"} kind the tone
 */
export function toast(message, kind = "info") {
  const node = document.getElementById("toast");
  if (!node) return;
  node.textContent = message;
  node.className = `eh-toast is-shown ${kind === "good" ? "is-good" : kind === "bad" ? "is-bad" : ""}`;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    node.className = "eh-toast";
  }, 6000);
}
