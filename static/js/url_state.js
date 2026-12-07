// Decision 89(4), L2-8 step 7: the shareable state of /curves in the address. The pure encoding is in chart_core.js
// (encodeState / decodeState, Node-tested). Here: the state read once from the address on load (it wins over
// localStorage for the items it names), the getters each module registers, and the address kept current with
// history.replaceState (no new history entries; the #anchor is kept). The "Copy link" button copies the address.

import { encodeState, decodeState, isLinkState } from "./chart_core.js";

/** The state named in the address on load ({} when none); each module applies its own items at start-up. */
export const urlState = typeof location !== "undefined" ? decodeState(location.search) : {};
/** Decision 91(1): the address names at least one setting, so unnamed settings take their defaults (not localStorage). */
export const isLink = typeof location !== "undefined" ? isLinkState(location.search) : false;

const getters = {};
let started = false;

/** A module registers how to read its current value for one URL item (date, pins, cmp, ov, pinov, hide, basis, pairs). */
export function provide(name, getter) { getters[name] = getter; }

/** Begin writing the address (after every module has applied the address state). */
export function startUrlSync() {
  started = true;
  syncUrl();
}

/** Rewrite the address from the current state (replaceState: no new history entry; the hash is kept). */
export function syncUrl() {
  if (!started || typeof history === "undefined") return;
  const st = {};
  for (const [k, fn] of Object.entries(getters)) {
    try { st[k] = fn(); } catch { /* leave the item out */ }
  }
  const url = location.pathname + encodeState(st) + location.hash;
  if (url !== location.pathname + location.search + location.hash) history.replaceState(history.state, "", url);
}

/** The "Copy link" button: the Clipboard API, else a selected text field to copy by hand (no alert or prompt). */
export function initCopyLink(button, status, field) {
  if (!button) return;
  button.addEventListener("click", async () => {
    syncUrl();
    const href = location.href;
    field.hidden = true;
    try {
      if (!navigator.clipboard || !navigator.clipboard.writeText) throw new Error("no clipboard");
      await navigator.clipboard.writeText(href);
      status.textContent = "Copied";
    } catch {
      field.value = href;
      field.hidden = false;
      field.focus();
      field.select();
      status.textContent = "Press Ctrl+C to copy";
    }
    clearTimeout(initCopyLink.timer);
    initCopyLink.timer = setTimeout(() => { status.textContent = ""; }, 4000);
  });
}
