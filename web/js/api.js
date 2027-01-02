/**
 * The terminal's API client.
 *
 * A thin wrapper over fetch: one place that knows how a payload is asked for,
 * how a failure is reported, and how the answer is cached for the life of the
 * session.
 *
 * The client has two sources.  The first is the live API of the terminal.  The
 * second is the snapshot - the baked copy of the very same payloads, written by
 * ``scripts/export_static.py`` - and it is used only when the live API is not
 * there.  A payload read from the snapshot is never passed off as a live
 * reading: the page marks itself as a snapshot and names the hour it was
 * taken.
 *
 * The root of the site is read from where this module actually lives rather
 * than written down, so the same tree serves at the root of a host and inside
 * a directory of its own.
 */

const memo = new Map();

/** The root of the site, derived from this module's own address. */
export const ROOT = new URL("../../", import.meta.url);

/**
 * What the reader is looking at.
 *
 * `active` turns true once a payload has had to come from the snapshot.
 */
export const snapshot = {
  active: false,
  exportedAt: null,
  note: "",
};

const listeners = new Set();
let announced = false;

/**
 * The address of a file on this site.
 *
 * @param {string} path the path, with or without a leading slash
 */
export function assetURL(path) {
  return new URL(String(path).replace(/^\/+/, ""), ROOT).href;
}

/** Register a listener told when the page discovers it is reading a snapshot. */
export function onSnapshot(listener) {
  listeners.add(listener);
}

/** The manifest of the snapshot, read once. */
let manifest = null;

async function loadManifest() {
  if (manifest) return manifest;
  try {
    const response = await fetch(new URL("export.json", ROOT), { cache: "no-store" });
    if (!response.ok) return null;
    manifest = await response.json();
    return manifest;
  } catch (error) {
    return null;
  }
}

/**
 * The baked copy of a payload, or null when there is none.
 *
 * The manifest maps the route the front end asked for to the file that holds
 * it, so the two sides never have to agree on a naming rule - the front end
 * only has to ask for the route it wanted.
 */
async function readSnapshot(path) {
  const baked = await loadManifest();
  if (!baked || !baked.files) return null;
  const file = baked.files[path];
  if (!file) return null;
  try {
    const response = await fetch(new URL(file, ROOT), { cache: "no-store" });
    if (!response.ok) return null;
    return { response, baked };
  } catch (error) {
    return null;
  }
}

function markSnapshot(baked) {
  snapshot.active = true;
  snapshot.exportedAt = baked.exported_at || null;
  snapshot.note = baked.note || "";
  if (announced) return;
  announced = true;
  listeners.forEach((listener) => {
    try {
      listener(snapshot);
    } catch (error) {
      /* a listener must never break the page */
    }
  });
}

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
  let failure = null;
  try {
    const response = await fetch(assetURL(path), { headers: { Accept: "application/json" } });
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
  } catch (error) {
    failure = error;
  }
  const snapshotCopy = await readSnapshot(path);
  if (snapshotCopy) {
    const payload = await snapshotCopy.response.json();
    markSnapshot(snapshotCopy.baked);
    memo.set(path, payload);
    return payload;
  }
  throw failure;
}

/** Forget the memoised payloads - used after a sync or a rebuild. */
export function invalidate() {
  memo.clear();
}

/** Fetch a binary payload. */
export async function getBlob(path) {
  let failure = null;
  try {
    const response = await fetch(assetURL(path));
    if (!response.ok) {
      throw new Error(`${response.status} ${response.statusText}`);
    }
    return await response.blob();
  } catch (error) {
    failure = error;
  }
  const snapshotCopy = await readSnapshot(path);
  if (snapshotCopy) {
    markSnapshot(snapshotCopy.baked);
    return await snapshotCopy.response.blob();
  }
  throw failure;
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
