// /curves overlay toggles (decision 66(3)): Policy rate, CPI (with its as-known / revised mode) and Real yield are kept
// in this browser, so the page reopens as it was left. Pure functions over a storage object (localStorage in the page,
// a fake in the Node tests); every read and write is wrapped in try/catch, and anything unreadable means "off".

export const TOGGLE_KEYS = {
  policy: "macrolab.curves.policyOverlay",
  cpi: "macrolab.curves.cpiOverlay",
  real: "macrolab.curves.realOverlay",
};
export const CPI_MODE_KEY = "macrolab.curves.cpiMode";
export const CPI_MODES = ["as-known", "revised"];

/** The saved overlay state, or the defaults (all off; CPI as known) when nothing is saved or storage fails. */
export function loadToggles(storage) {
  const out = { policy: false, cpi: false, real: false, cpiMode: "as-known" };
  for (const [k, key] of Object.entries(TOGGLE_KEYS)) {
    try { out[k] = storage.getItem(key) === "1"; } catch { out[k] = false; }
  }
  try {
    const m = storage.getItem(CPI_MODE_KEY);
    if (CPI_MODES.includes(m)) out.cpiMode = m;
  } catch { /* keep the default */ }
  return out;
}

/** Save one toggle ("policy" | "cpi" | "real") or the CPI mode ("cpiMode"). Returns false when storage refused. */
export function saveToggle(storage, name, value) {
  try {
    if (name === "cpiMode") storage.setItem(CPI_MODE_KEY, CPI_MODES.includes(value) ? value : "as-known");
    else storage.setItem(TOGGLE_KEYS[name], value ? "1" : "0");
    return true;
  } catch {
    return false;
  }
}

// The Slopes section's choices (decision 68, A2-A3): basis, window W and the shown countries, kept the same way.
export const SLOPE_KEY = "macrolab.curves.slopes";
export const SLOPE_COUNTRIES = ["us", "uk", "de", "jp", "fr"];          // France: decision 101(9)
const SLOPE_COUNTRIES_L27 = ["us", "uk", "de", "jp"];                    // saved choices without known_countries
export const SLOPE_WINDOWS = [5, 20, 60, 120];

export function defaultSlopePrefs() {
  return { basis: "native", w: 20, countries: [...SLOPE_COUNTRIES] };
}

/** The saved Slopes choices, each one checked; anything unreadable falls back to its default. */
// L2-8 step 2 (decision 84(2)): country charts the reader has hidden, kept in this browser (guarded).
export const HIDDEN_KEY = "macrolab.curves.hidden";

export function loadHidden(store) {
  try {
    const v = JSON.parse(store.getItem(HIDDEN_KEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function saveHidden(store, list) {
  try { store.setItem(HIDDEN_KEY, JSON.stringify([...new Set(list)])); } catch { /* no storage: not remembered */ }
}

export function loadSlopePrefs(storage) {
  const d = defaultSlopePrefs();
  let raw = null;
  try { raw = JSON.parse(storage.getItem(SLOPE_KEY) || "null"); } catch { raw = null; }
  if (!raw || typeof raw !== "object") return d;
  const basis = ["native", "comparison"].includes(raw.basis) ? raw.basis : d.basis;
  const w = SLOPE_WINDOWS.includes(raw.w) ? raw.w : d.w;
  const known = Array.isArray(raw.known_countries) ? raw.known_countries : SLOPE_COUNTRIES_L27;
  // a country added since the choices were saved starts shown (decision 101(9), as 60(2) for calendar types)
  const countries = Array.isArray(raw.countries) && raw.countries.length
    && raw.countries.every((c) => SLOPE_COUNTRIES.includes(c))
    ? SLOPE_COUNTRIES.filter((c) => raw.countries.includes(c) || !known.includes(c)) : d.countries;
  return { basis, w, countries };
}

export function saveSlopePrefs(storage, prefs) {
  try { storage.setItem(SLOPE_KEY, JSON.stringify({ ...prefs, known_countries: [...SLOPE_COUNTRIES] })); return true; } catch { return false; }
}
