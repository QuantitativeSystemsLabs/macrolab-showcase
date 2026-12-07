// L2-8 step 1 (decision 83, roadmap item 13 feature 6): every source, convention and methodology block sits behind a
// "Source" or "Methodology" disclosure, closed by default. Opening one is remembered per section in this browser only
// (localStorage, guarded: the page works without storage). Status lines (freshness, "estimated", "SYNTHETIC") are not
// wrapped. Pure helpers are tested in Node (tests/js/disclosure.test.mjs).

export const STORE_KEY = "macrolab.disclosures";

/** The sections open in this browser: {sectionId: true}. Any storage error reads as "none open". */
export function readOpen(store) {
  try {
    const v = JSON.parse(store.getItem(STORE_KEY) || "{}");
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch {
    return {};
  }
}

export function saveOpen(store, id, open) {
  try {
    const s = readOpen(store);
    if (open) s[id] = true;
    else delete s[id];
    store.setItem(STORE_KEY, JSON.stringify(s));
  } catch { /* no storage: nothing remembered */ }
}

// Decisions 127 A1 and 129 C1: /factors and /curves open with every drawer closed and remember nothing between visits;
// such a page calls forgetOpenState() before drawing, and every later disclosure() is closed and unremembered.
let remember = true;
export function forgetOpenState() { remember = false; }

function defaultStore() {
  if (!remember) return null;
  try { return typeof window !== "undefined" ? window.localStorage : null; } catch { return null; }
}

/** HTML for one disclosure. `id` names the section (shared by every card of that section), `label` is "Source" or
 *  "Methodology", `inner` is the unchanged content. Closed unless this browser opened the section before. */
export function disclosure(id, label, inner, store = defaultStore()) {
  const open = store ? Boolean(readOpen(store)[id]) : false;
  return `<details class="how disc" data-disc="${id}"${open ? " open" : ""}><summary>${label}</summary>${inner}</details>`;
}

/** Decision 107(4), V4: a "Source" disclosure whose summary carries a coloured freshness dot (filled by
 *  curves_refresh.applyFreshness from the source `freshKey`) and whose first line, when open, is the freshness line. */
export function sourceDisclosure(id, freshKey, inner, store = defaultStore()) {
  const dot = `<span class="fresh-dot fresh-grey" data-fresh-dot="${freshKey}" role="img" aria-label="freshness not loaded"></span>`;
  return disclosure(id, `Source ${dot}`, `<p class="cv-fresh" data-fresh="${freshKey}"></p>${inner}`, store);
}

/** Restore the open state of disclosures written in the page itself, and remember every later toggle. */
export function initDisclosures(doc = document, store = defaultStore()) {
  const s = store ? readOpen(store) : {};
  for (const d of doc.querySelectorAll("details[data-disc]")) if (s[d.dataset.disc]) d.open = true;
  doc.addEventListener("toggle", (e) => {
    const d = e.target;
    if (store && d && d.matches && d.matches("details[data-disc]")) saveOpen(store, d.dataset.disc, d.open);
  }, true);
}
