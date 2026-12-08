// Lab 3, L3-2a (decision 119): pure helpers for the Exposures, Hypothetical book, Book exposure and Stress sections of
// /factors: their state, its address encoding (only non-defaults) and the API queries. No DOM, no network: tested in
// Node (tests/js/factors_l32_core.test.mjs).

export const MACRO_KEYS = Object.freeze(["equity", "real_yield", "breakeven", "slope", "dollar", "oil", "gold"]);
export const MACRO_PRESETS = Object.freeze({ equity: -10, real_yield: 50, breakeven: -25, slope: 25, dollar: 3, oil: -20,
  gold: -5 });                                                     // 119(7); every number is the user's to change
// 198(1): the risk model's factors and presets (Macro by default); setRiskModel swaps them for the chosen model. They are
// live bindings, so every importer sees the active model's lists.
export let FACTOR_KEYS = [...MACRO_KEYS];
export let PRESETS = { ...MACRO_PRESETS };
export const MODEL_KEYS = ["macro", "ff3", "carhart", "ff5", "ff5mom", "etf", "sector"];
// The model the page's factor list belongs to (the chosen one, or the book's default as the server resolved it): every
// query but /api/factors/series names it, so an instrument's regression and the book's answers use the same model.
export let ACTIVE_MODEL = "macro";
/** 198(1): make `m` ({key, factors: [{key}], presets, page_default}) the page's model. */
export function setRiskModel(m) {
  ACTIVE_MODEL = (m && m.key) || "macro";
  if (!m || !m.key || m.key === "macro") {
    FACTOR_KEYS = [...MACRO_KEYS]; PRESETS = { ...MACRO_PRESETS }; PAGE_FS = Object.freeze(["equity"]);
    return;
  }
  FACTOR_KEYS = (m.factors || []).map((f) => f.key);
  PRESETS = { ...(m.presets || {}) };
  PAGE_FS = Object.freeze([...(m.page_default && m.page_default.length ? m.page_default : FACTOR_KEYS)]);
}
export const MODE3 = Object.freeze({ m: 1.5, lam: 0.5, rho: 0.8 });
export const HYP_LABEL = "hypothetical book, not your positions";
export const HSIZES = ["micro", "full"];                         // 128 B1: the Micro | Full-size toggle
export const DXY_OPTION = { code: "DXY", label: "DXY — index (not tradable)" };

/** 128 B2: the shocked factors with their sizes, in the factor order: "equity:-10,oil:-20". */
export function shockParam(s) {
  return FACTOR_KEYS.filter((k) => s.factors.includes(k)).map((k) => `${k}:${s.shocks[k]}`).join(",");
}

/** 128 B1: the contract codes of one size, in the table's order (read from the CONTRACTS table, never typed here),
 *  then DXY in both lists. `contracts` = {code: {family, size, ...}} from /api/factors/series. */
export function codesFor(contracts, size) {
  const out = Object.entries(contracts || {}).filter(([, c]) => c.size === size).map(([code]) => ({ code, label: code }));
  return [...out, DXY_OPTION];
}

/** The dropdown for one row: the toggle's list, with the row's own code kept when it is not in it (switching the
 *  toggle never changes a row). */
export function rowOptions(contracts, size, code) {
  const list = codesFor(contracts, size);
  return list.some((o) => o.code === code) || !code ? list : [{ code, label: code }, ...list];
}
const CODE = /^[A-Za-z0-9.-]{1,40}$/;

// 145(2): the page's default model is Equity alone (a deliberate change of 136(2)'s all-seven default): an address
// without `fs` now means Equity only; `fs=` in an address keeps working. The page always sends `fs` to the API, whose
// own default (no `fs`) stays all seven. FS_VERSION marks a saved state written under this default, so a factor set
// saved under the old one (all seven, never chosen) is not carried over.
export let PAGE_FS = Object.freeze(["equity"]);
export const FS_VERSION = 145;
// 145(5): Factor betas (2D) on standardised betas (default) or raw betas in their own units.
export const BETA_SCALES = ["std", "raw"];

// 146(3): the Regression model section opens on NQ, so the Equity-only default shows a fit (ES, Equity's own series,
// has no regressor under it); an address naming an instrument (`ex=`) still wins; Reset restores NQ.
export const DEFAULT_EX = "NQ";
// An instrument saved in this browser before 146 (ES, the old default) is not carried over; one saved since is.
export const EX_VERSION = 146;

export function l32Defaults() {
  return { ex: DEFAULT_EX, hon: false, rows: [], hacct: null, mode: 1, factors: ["equity"], shocks: { ...PRESETS },
    m: MODE3.m, lam: MODE3.lam, rho: MODE3.rho, acct: null, hsize: "micro", fs: [...PAGE_FS], frows: "shared",
    fsv: FS_VERSION, exv: EX_VERSION, gb: "std", wd: null,
    // 198: the risk model (null: the default for the book), a named book, fractional shares, the beta basis, the
    // participation rate (%)
    rm: null, book: null, frac: false, blume: false, part: 20 };
}

/** 138(6): the rows a factor subset runs on: "shared" (default) or "all" (all available for the chosen factors). */
export const FROWS = ["shared", "all"];
export const FROWS_LABEL = { shared: "shared by all factors", all: "all available for the chosen factors" };

/** 136(2): the page-level factor set, in the factor order; empty or unknown keys fall back to the page default,
 *  Equity alone (145(2)). */
export function sanitizeFs(list) {
  const ok = Array.isArray(list) ? FACTOR_KEYS.filter((k) => list.includes(k)) : [];
  return ok.length ? ok : [...PAGE_FS];
}

/** "Model: all 7 factors" or "Model: k of 7 factors" (the server's model_label, for the controls before an answer);
 *  138(6): ", all available rows" for a subset on that option (with all seven the two options are identical). */
export function modelLabel(fs, frows = "shared") {
  const k = (fs || FACTOR_KEYS).length;
  if (k === FACTOR_KEYS.length) return `Model: all ${k} factors`;
  return `Model: ${k} of ${FACTOR_KEYS.length} factors` + (frows === "all" ? ", all available rows" : "");
}

const isDefaultFs = (fs) => !fs || fs.join(",") === PAGE_FS.join(",");

/** The `fs` query part: always sent (145(2): the API's own default is all seven); 138(6): `rows=all` when on. */
function fsQuery(s, p) {
  p.set("fs", (s.fs && s.fs.length ? s.fs : PAGE_FS).join(","));
  if (s.frows === "all") p.set("rows", "all");
}

/** A hypothetical row {code, kind: "c" | "usd", side, size} if valid, else null (119(9): any size, no cap). */
export function validRow(r) {
  if (!r || !CODE.test(r.code || "") || !["c", "usd", "sh"].includes(r.kind) || !["long", "short"].includes(r.side)) return null;
  const n = Number(r.size);
  if (!Number.isFinite(n) || n <= 0) return null;
  if (r.kind === "c" && !Number.isInteger(n)) return null;
  return { code: r.code, kind: r.kind, side: r.side, size: n };
}

function posNum(v) {
  const n = Number(v);
  return v !== null && v !== "" && Number.isFinite(n) && n > 0 ? n : null;
}

export function sanitizeL32(s) {
  const d = l32Defaults();
  if (!s || typeof s !== "object") return d;
  if (typeof s.ex === "string" && CODE.test(s.ex) && (s.exv === EX_VERSION || s.fromLink)) d.ex = s.ex;
  if (typeof s.hon === "boolean") d.hon = s.hon;
  if (Array.isArray(s.rows)) d.rows = s.rows.map(validRow).filter(Boolean);
  d.hacct = posNum(s.hacct);
  d.acct = posNum(s.acct);
  if ([1, 2, 3].includes(Number(s.mode))) d.mode = Number(s.mode);
  // 128 B2: several shocked factors (an older saved `factor` reads as a list of one).
  const fl = Array.isArray(s.factors) ? s.factors : (typeof s.factor === "string" ? [s.factor] : null);
  // 132(3): zero shocked factors is allowed (an explicit empty list); anything else keeps only known factors.
  if (fl) { const ok = FACTOR_KEYS.filter((k) => fl.includes(k)); if (ok.length || fl.length === 0) d.factors = ok; }
  if (HSIZES.includes(s.hsize)) d.hsize = s.hsize;
  // 145(2): a saved factor set counts only when it was saved under the Equity default (an address always counts)
  if (Array.isArray(s.fs) && (s.fsv === FS_VERSION || s.fromLink)) d.fs = sanitizeFs(s.fs);
  if (BETA_SCALES.includes(s.gb)) d.gb = s.gb;
  if (FROWS.includes(s.frows)) d.frows = s.frows;
  if (typeof s.wd === "string" && /^\d{4}-\d{2}-\d{2}$/.test(s.wd)) d.wd = s.wd;   // 151(1)(c): the worked day (null: the last)
  if (MODEL_KEYS.includes(s.rm)) d.rm = s.rm;
  if (typeof s.book === "string" && /^[a-z0-9-]{1,40}$/.test(s.book)) d.book = s.book;
  d.frac = s.frac === true; d.blume = s.blume === true;
  const part = Number(s.part);
  if (s.part != null && Number.isFinite(part) && part > 0 && part <= 100) d.part = part;
  d.factors = d.factors.filter((k) => d.fs.includes(k));            // 136: only factors in the model are shocked
  if (s.shocks && typeof s.shocks === "object") {
    for (const k of FACTOR_KEYS) if (Number.isFinite(Number(s.shocks[k])) && s.shocks[k] !== null && s.shocks[k] !== "") d.shocks[k] = Number(s.shocks[k]);
  }
  const m = Number(s.m), lam = Number(s.lam), rho = Number(s.rho);
  if (Number.isFinite(m) && m > 0) d.m = m;
  if (Number.isFinite(lam) && lam >= 0 && lam <= 1) d.lam = lam;
  if (Number.isFinite(rho) && rho >= -1 && rho <= 1) d.rho = rho;
  return d;
}

export function rowParam(r) {
  return `${r.code}:${r.kind}:${r.side}:${r.size}`;
}

/** The hypothetical part of an API query (only when the switch is on and rows exist); 198: the risk model and the
 *  fractional-shares setting. */
function hypQuery(s, p, series = false) {
  if (s.hon && s.rows.length) {
    p.set("hyp", s.rows.map(rowParam).join(","));
    if (s.hacct) p.set("hacct", String(s.hacct));
    if (s.frac) p.set("frac", "1");
  }
  if (series) { if (s.rm) p.set("model", s.rm); } else modelPart(s, p);
}

/** 198(1): the model the page shows (the reader's choice, else the book's default as resolved); Macro is not named,
 *  so a Macro query is exactly today's. */
export function modelPart(s, p) {
  const m = s.rm || ACTIVE_MODEL;
  if (m && m !== "macro") p.set("model", m);
  else if (s.rm === "macro") p.set("model", "macro");
}

/** 198(3): the Book section's query: the book, its measures' settings. */
export function bookQuery(base, s) {
  const p = new URLSearchParams(base);
  hypQuery(s, p);
  if (s.blume) p.set("blume", "1");
  if (s.part !== 20) p.set("part", String(s.part));
  return p.toString();
}

/** 198(1): /api/factors/series' query: the book's rows (for the default model) and the chosen model. */
export function seriesQuery(s) {
  const p = new URLSearchParams();
  hypQuery(s, p, true);
  return p.toString();
}

/** 198(5): the historical episodes' query. */
export function episodesQuery(base, s, custom = null) {
  const p = new URLSearchParams(base);
  p.delete("freq");
  hypQuery(s, p);
  fsQuery(s, p);
  if (custom && custom.from && custom.to) { p.set("efrom", custom.from); p.set("eto", custom.to); }
  return p.toString();
}

export function exposureQuery(base, s, av = null) {
  const p = new URLSearchParams(base);
  p.set("series", s.ex);
  fsQuery(s, p);
  modelPart(s, p);
  if (av) p.set("av", av);                                         // 136 B6: the added-variable regressor
  return p.toString();
}

export function bookExposureQuery(base, s) {
  const p = new URLSearchParams(base);
  hypQuery(s, p);
  if (s.acct) p.set("acct", String(s.acct));                       // 135(4): the page-level account value
  fsQuery(s, p);
  return p.toString();
}

/** 151(7)(e): VaR and expected shortfall run on the active book: the hypothetical book's rows when its box is ticked. */
export function varQuery(base, s) {
  const p = new URLSearchParams(base);
  hypQuery(s, p);
  return p.toString();
}

/** 151(3), 152(5): the collapsed model bar's one row, "Model: NQ · 1 of 7 · 252d daily" (with a date range:
 *  "… · 2025-12-01 to 2026-11-27 weekly"; an empty To reads "latest"). `st` = the page settings (window, from, to, freq). */
export function modelSummary(ex, fs, st = null, marker = EXCL_MARKER) {
  const head = `Model: ${ex} · ${(fs || PAGE_FS).length} of ${FACTOR_KEYS.length}`;
  if (!st) return head;
  const win = st.from ? `${st.from} to ${st.to || "latest"}` : `${st.window}d`;
  return `${head} · ${win} ${st.freq === "weekly" ? "weekly" : "daily"}` + (sampleChanged(st) ? ` · ${marker}` : "");
}

/** 153(1): the sample differs from the page's default: the CL switch off, or any exclusion range active. */
export function sampleChanged(st) {
  return !!st && (st.cl === false || (Array.isArray(st.ranges) && st.ranges.length > 0));
}
export const EXCL_MARKER = "exclusions changed";

export function stressQuery(base, s) {
  const p = new URLSearchParams(base);
  p.set("mode", String(s.mode));
  if (s.mode !== 3) p.set("shocks", shockParam(s) || "none");       // 132(3): "none" = no factor shocked
  if (s.mode === 3) { p.set("m", String(s.m)); p.set("lam", String(s.lam)); p.set("rho", String(s.rho)); }
  hypQuery(s, p);
  if (s.acct) p.set("acct", String(s.acct));
  fsQuery(s, p);                                                   // 136: also carried into the geometry query
  return p.toString();
}

/** The address part (only non-defaults). */
export function encodeL32(s, p = new URLSearchParams()) {
  const d = l32Defaults();
  if (s.ex !== d.ex) p.set("ex", s.ex);
  if (s.hon) p.set("hon", "1");
  if (s.book) p.set("book", s.book);                               // 198(2)(4): a named book opens by identifier
  else if (s.rows.length) p.set("hyp", s.rows.map(rowParam).join(","));
  if (s.rm) p.set("rm", s.rm);
  if (s.frac) p.set("frac", "1");
  if (s.blume) p.set("bb", "1");
  if (s.part !== 20) p.set("part", String(s.part));
  if (s.hacct) p.set("hacct", String(s.hacct));
  if (s.mode !== d.mode) p.set("sm", String(s.mode));
  if (s.factors.join(",") !== d.factors.join(",")) p.set("sf", s.factors.length ? s.factors.join(",") : "none");
  const changed = FACTOR_KEYS.filter((k) => s.shocks[k] !== PRESETS[k]);
  if (changed.length) p.set("sk", changed.map((k) => `${k}:${s.shocks[k]}`).join(","));
  if (s.m !== d.m) p.set("m", String(s.m));
  if (s.lam !== d.lam) p.set("lam", String(s.lam));
  if (s.rho !== d.rho) p.set("rho", String(s.rho));
  if (s.acct) p.set("acct", String(s.acct));
  if (s.hsize !== d.hsize) p.set("hsz", s.hsize);
  if (!isDefaultFs(s.fs)) p.set("fs", s.fs.join(","));               // 145(2): absent = Equity only
  if (s.frows === "all") p.set("rows", "all");                     // 138(6): absent = shared
  if (s.gb === "raw") p.set("gb", "raw");                          // 145(5): absent = standardised
  if (s.wd) p.set("wd", s.wd);                                     // 151(1)(c): absent = the last date of the rows
  return p;
}

export const L32_KEYS = ["ex", "hon", "hyp", "hacct", "sm", "sf", "sk", "m", "lam", "rho", "acct", "hsz", "fs", "rows", "gb", "wd",
  "rm", "book", "frac", "bb", "part"];

/** Decode the address part; null when it holds none of these keys. */
export function decodeL32(search) {
  const p = new URLSearchParams(search || "");
  if (!L32_KEYS.some((k) => p.has(k))) return null;
  const shocks = { ...PRESETS };
  for (const part of (p.get("sk") || "").split(",").filter(Boolean)) {
    const [k, v] = part.split(":");
    if (FACTOR_KEYS.includes(k)) shocks[k] = Number(v);
  }
  const rows = (p.get("hyp") || "").split(",").filter(Boolean).map((x) => {
    const [code, kind, side, size] = x.split(":");
    return { code, kind, side, size: Number(size) };
  });
  return sanitizeL32({ ex: p.get("ex") || DEFAULT_EX, hon: p.get("hon") === "1", rows, hacct: p.get("hacct"),
    mode: Number(p.get("sm") || 1), factors: p.get("sf") === "none" ? [] : (p.get("sf") || "equity").split(","), shocks, hsize: p.get("hsz") || "micro",
    m: p.has("m") ? Number(p.get("m")) : MODE3.m, lam: p.has("lam") ? Number(p.get("lam")) : MODE3.lam,
    rho: p.has("rho") ? Number(p.get("rho")) : MODE3.rho, acct: p.get("acct"),
    fs: p.has("fs") ? p.get("fs").split(",") : [...PAGE_FS], frows: p.get("rows") === "all" ? "all" : "shared",
    fromLink: true, gb: p.get("gb") === "raw" ? "raw" : "std", wd: p.get("wd"), rm: p.get("rm"), book: p.get("book"),
    frac: p.get("frac") === "1", blume: p.get("bb") === "1", part: p.has("part") ? Number(p.get("part")) : 20 });
}

/** A beta's unit text from the factor's unit. */
export function betaUnit(unit) {
  return unit === "Δ bp" ? "% per bp" : "% per %";
}

/** 145(2): the line each dependent section shows, "Model: k of 7 factors", followed by a "(change)" link. */
export function modelLine(fs, frows = "shared") {
  return { text: modelLabel(fs, frows), link: "change" };
}

/** 145(2): with the default model (Equity alone) an instrument that is a factor's own series (ES for Equity) has no
 *  regressor left; the page shows the server's refusal sentence without sending a request that would only be
 *  refused (no console error on the default page). `factors` = {key: {name, series}} from /api/factors/series. */
export function localRefusal(ex, fs, factors) {
  const own = Object.entries(factors || {}).find(([, f]) => f && f.series === ex);
  if (!own) return null;
  const [key, f] = own;
  if (!(fs || []).includes(key) || (fs || []).some((k) => k !== key)) return null;
  return `${ex}: no factors left after leaving out its own factor (${f.name}); choose at least one other factor; ` +
    `tick another factor to fit ${ex}`;
}
