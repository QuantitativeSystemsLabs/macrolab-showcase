// Lab 3, L3-1 (decision 116): pure helpers for /factors: the page state (window, frequency, the CL switch, the
// exclusion ranges, the regime selectors), its address encoding, the API query, and number formatting with the
// signed-zero rule (85(3)). No DOM, no network: tested in Node (tests/js/factors_core.test.mjs).

export const WINDOWS = [30, 60, 252, 756];
export const LOOKBACKS = [1, 5, 21, 63];
export const RANKS = ["1y", "3y", "5y", "10y", "full"];
export const FAMILIES = ["ES", "NQ", "CL", "GC", "6E", "6B", "ZT", "ZF", "ZN", "TN", "ZB", "UB"];
export const SERIES = [...FAMILIES, "DXY"];                       // the matrix picker (118(5))
export const MATRIX_KINDS = ["corr", "cov"];
export const DEFAULTS = Object.freeze({ window: 252, freq: "daily", cl: true, ranges: [], lookback: 21, rank: "5y",
  series: SERIES, matrix: "corr", from: "", to: "",     // from/to: a date-range window (132(4))
  asof: "", rfrom: "", rto: "", hfrom: "", hto: "",                     // 134(4): the regime's reading and ranking
  pair: [] });                                                          // 172(3): the covariance pair (two series)
export const SPAN = /^c(\d{1,5})([dmy])$/;                            // 134(4): N days/months/years, calendar time

/** 134(4): a ranking value: a preset, "full", "c<N><d|m|y>" or "range". */
export function validRank(r) {
  return RANKS.includes(r) || r === "range" || (SPAN.test(r || "") && Number(SPAN.exec(r)[1]) >= 1);
}
const MINUS = "−";
const ISO = /^\d{4}-\d{2}-\d{2}$/;

/** A copy of the defaults (ranges a new array). */
export function defaults() {
  return { ...DEFAULTS, ranges: [], series: [...SERIES], pair: [] };
}

/** 172(3): tick or untick `k` in the pair; at most two, a third tick unticks the earlier of the two. */
export function tickPair(pair, k) {
  if (pair.includes(k)) return pair.filter((x) => x !== k);
  return [...pair, k].slice(-2);
}

/** True when every series is ticked (the default). */
export function allSeries(list) {
  return SERIES.every((k) => list.includes(k));
}

/** Clean any stored or decoded state; unknown or bad values fall back to the defaults. */
export function sanitize(s) {
  const d = defaults();
  if (!s || typeof s !== "object") return d;
  const w = Number(s.window);
  if (Number.isInteger(w) && w >= 2 && w <= 20000) d.window = w;
  if (s.freq === "daily" || s.freq === "weekly") d.freq = s.freq;
  if (typeof s.cl === "boolean") d.cl = s.cl;
  if (Array.isArray(s.series)) d.series = SERIES.filter((k) => s.series.includes(k));   // fixed order, no duplicates
  if (MATRIX_KINDS.includes(s.matrix)) d.matrix = s.matrix;
  if (Array.isArray(s.pair)) d.pair = [...new Set(s.pair.filter((k) => SERIES.includes(k)))].slice(-2);   // 172(3)
  const lb = Number(s.lookback);
  if (LOOKBACKS.includes(lb) || (Number.isInteger(lb) && lb >= 2 && lb <= 20000)) d.lookback = lb;
  if (validRank(s.rank)) d.rank = s.rank;
  if (ISO.test(s.asof || "")) d.asof = s.asof;
  if (ISO.test(s.rfrom || "")) { d.rfrom = s.rfrom; if (ISO.test(s.rto || "") && s.rto >= s.rfrom) d.rto = s.rto; }
  if (d.rank === "range") {
    if (ISO.test(s.hfrom || "")) { d.hfrom = s.hfrom; if (ISO.test(s.hto || "") && s.hto >= s.hfrom) d.hto = s.hto; }
    else d.rank = DEFAULTS.rank;                                      // a range needs its From date
  }
  if (Array.isArray(s.ranges)) d.ranges = s.ranges.map(validRange).filter(Boolean);
  // 132(4): a date-range window needs a valid From; To is optional (the latest common date) and never before From.
  if (ISO.test(s.from || "")) {
    d.from = s.from;
    if (ISO.test(s.to || "") && s.to >= s.from) d.to = s.to;
  }
  return d;
}

/** A range {start, end, scope, label} if valid, else null (116(3)). */
export function validRange(r) {
  if (!r || !ISO.test(r.start || "") || !ISO.test(r.end || "") || r.end < r.start) return null;
  const scope = r.scope === "all" || FAMILIES.includes(r.scope) || r.scope === "DXY" ? r.scope : null;
  if (!scope) return null;
  return { start: r.start, end: r.end, scope, label: String(r.label || "excluded range").slice(0, 80) };
}

export function rangeParam(r) {
  return `${r.start},${r.end},${r.scope},${r.label}`;
}

/** The API query for these settings (exclusions applied server-side before the panel). */
export function apiQuery(s, { regime = false } = {}) {
  const p = new URLSearchParams();
  p.set("window", String(s.window));
  if (s.from) { p.set("from", s.from); if (s.to) p.set("to", s.to); }        // 132(4): the range wins over the days
  p.set("freq", s.freq);
  p.set("cl", s.cl ? "true" : "false");
  for (const r of s.ranges) p.append("excl", rangeParam(r));
  if (regime) {
    p.set("lookback", String(s.lookback)); p.set("rank", s.rank);
    if (s.rfrom) { p.set("rfrom", s.rfrom); if (s.rto) p.set("rto", s.rto); } else if (s.asof) p.set("asof", s.asof);
    if (s.rank === "range") { p.set("hfrom", s.hfrom); if (s.hto) p.set("hto", s.hto); }
    if (!allSeries(s.series)) {                           // absent = all 13; `none` = nothing ticked
      if (s.series.length) for (const k of s.series) p.append("series", k); else p.set("series", "none");
    }
    if (s.matrix !== DEFAULTS.matrix) p.set("matrix", s.matrix);
    if (s.pair.length === 2) p.set("pair", s.pair.join(","));          // 172(3)
  }
  return p.toString();
}

/** The address (only non-defaults; 90(1)). Ranges travel in the address only when the user copies the link with them
 *  (116(3)), so `withRanges` is false for the address the page keeps. */
export function encodeState(s, { withRanges = false } = {}) {
  const p = new URLSearchParams();
  if (s.window !== DEFAULTS.window) p.set("window", String(s.window));
  if (s.from) { p.set("from", s.from); if (s.to) p.set("to", s.to); }
  if (s.freq !== DEFAULTS.freq) p.set("freq", s.freq);
  if (s.cl !== DEFAULTS.cl) p.set("cl", s.cl ? "1" : "0");
  if (s.lookback !== DEFAULTS.lookback) p.set("lookback", String(s.lookback));
  if (s.rank !== DEFAULTS.rank) p.set("rank", s.rank);
  for (const k of ["asof", "rfrom", "rto"]) if (s[k]) p.set(k, s[k]);
  if (s.rank === "range") for (const k of ["hfrom", "hto"]) if (s[k]) p.set(k, s[k]);
  if (!allSeries(s.series)) p.set("ser", s.series.length ? s.series.join(",") : "none");
  if (s.matrix !== DEFAULTS.matrix) p.set("mx", s.matrix);
  if (s.pair.length) p.set("pr", s.pair.join(","));                   // 172(3)
  if (withRanges) for (const r of s.ranges) p.append("excl", rangeParam(r));
  return p.toString();
}

/** Decode the address; null when it holds none of the page's keys (then the browser's saved state applies, 91(1)). */
export function decodeState(search) {
  const p = new URLSearchParams(search || "");
  const keys = ["window", "freq", "cl", "lookback", "rank", "excl", "ser", "mx", "from", "to", "asof", "rfrom",
    "rto", "hfrom", "hto", "pr"];
  if (!keys.some((k) => p.has(k))) return null;
  const s = {
    window: p.has("window") ? Number(p.get("window")) : DEFAULTS.window,
    freq: p.get("freq") || DEFAULTS.freq,
    cl: p.has("cl") ? p.get("cl") === "1" : DEFAULTS.cl,
    series: p.has("ser") ? (p.get("ser") === "none" ? [] : p.get("ser").split(",")) : [...SERIES],
    matrix: p.get("mx") || DEFAULTS.matrix,
    pair: p.has("pr") ? p.get("pr").split(",") : [],
    lookback: p.has("lookback") ? Number(p.get("lookback")) : DEFAULTS.lookback,
    rank: p.get("rank") || DEFAULTS.rank,
    from: p.get("from") || "", to: p.get("to") || "",
    asof: p.get("asof") || "", rfrom: p.get("rfrom") || "", rto: p.get("rto") || "",
    hfrom: p.get("hfrom") || "", hto: p.get("hto") || "",
    ranges: p.getAll("excl").map((x) => {
      const [start, end, scope, ...rest] = x.split(",");
      return { start, end, scope, label: rest.join(",") };
    }),
  };
  return sanitize(s);
}

/** A decimal as percent text; a value that rounds to zero prints without a sign (85(3)). */
export function fmtPct(x, digits = 2, { sign = false } = {}) {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const f = 10 ** digits;
  const n = Math.round(Number((Math.abs(x) * 100 * f).toPrecision(12)));
  const text = (n / f).toFixed(digits) + "%";
  if (n === 0) return text;
  return x < 0 ? MINUS + text : (sign ? "+" + text : text);
}

/** US dollars, whole, with thousands separators; signed-zero rule. */
export function fmtUsd(x) {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const n = Math.round(Math.abs(x));
  const text = "$" + n.toLocaleString("en-US");
  return n === 0 ? text : (x < 0 ? MINUS + text : text);
}

// 118(6): a diverging scale fixed from −1 to +1: deep blue at +1, white at 0, deep orange-red at −1, mixed in sRGB.
// Cell text is black or white, whichever contrasts more (at least 4.5:1 everywhere on the scale; tested). Separation
// of the two ends under deuteranopia: tools/colour_check.py's simulation (tests/test_decision118.py).
export const DIVERGING = Object.freeze({ pos: "#0B3D91", mid: "#FFFFFF", neg: "#C2410C" });
export const DIAG_BG = "#DDD8D2";                                 // the diagonal, greyed
export const MATRIX_SIZES = ["S", "M", "L"];
export const CELL_PX = { S: 34, M: 50 };                          // L: the full sheet width (cellPx)

function hexRgb(h) {
  const x = h.replace("#", "");
  return [0, 2, 4].map((i) => parseInt(x.slice(i, i + 2), 16));
}

function rgbHex(c) {
  return "#" + c.map((v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0").toUpperCase()).join("");
}

/** WCAG relative luminance and contrast ratio of two hex colours. */
export function luminance(h) {
  const [r, g, b] = hexRgb(h).map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrastRatio(a, b) {
  const la = luminance(a), lb = luminance(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/** {bg, fg} for t in [−1, 1] (values outside are clipped; null gives no colour). */
export function divergingColour(t) {
  if (t === null || t === undefined || Number.isNaN(t)) return { bg: "transparent", fg: "#000000" };
  const u = Math.max(-1, Math.min(1, t));
  const end = hexRgb(u >= 0 ? DIVERGING.pos : DIVERGING.neg);
  const bg = rgbHex(end.map((v) => 255 + (v - 255) * Math.abs(u)));
  const fg = contrastRatio(bg, "#FFFFFF") >= contrastRatio(bg, "#000000") ? "#FFFFFF" : "#000000";
  return { bg, fg };
}

/** The colour scale value of a matrix cell: a correlation as is; a covariance divided by the largest absolute
 *  off-diagonal value in view (118(6)). */
export function scaleValue(v, kind, scaleMax) {
  return kind === "cov" ? v / (scaleMax || 1) : v;
}

/** The cell size in px for S, M or L (L fills `widthPx` across the row label and k cells). */
export function cellPx(size, k, widthPx) {
  if (size === "L") return Math.max(CELL_PX.M, Math.floor((widthPx || 0) / Math.max(1, k + 1)));
  return CELL_PX[size] || CELL_PX.M;
}

/** The colour of the earlier heat cells, kept for callers: the new scale's background. */
export function corrColour(c) {
  return divergingColour(c).bg;
}

// 172(3): the pair table's formula and its Where-list.
export const PAIR_TEX = String.raw`\sigma_{ij} = \rho_{ij}\,\sigma_{i}\,\sigma_{j}`;

export function pairWhere(pr) {
  return [
    { tex: String.raw`\sigma_{i}`, meaning: `the annualised standard deviation of ${pr.a} (series i)`, unit: "%" },
    { tex: String.raw`\sigma_{j}`, meaning: `the annualised standard deviation of ${pr.b} (series j)`, unit: "%" },
    { tex: String.raw`\rho_{ij}`, meaning: "their sample correlation", unit: "dimensionless" },
    { tex: String.raw`\sigma_{ij}`, meaning: "their annualised sample covariance", unit: "%²" },
    { tex: "i", meaning: `series i, ${pr.a}`, unit: "a label" },
    { tex: "j", meaning: `series j, ${pr.b}; annualised as the matrix: daily ×252 (×√252 for σ), weekly ×52 (×√52)`, unit: "a label" },
  ];
}
