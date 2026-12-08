// Decision 205: Lab 5, the path simulator's pure helpers (Node-tested). No DOM, no network. R3: no helper returns
// "null", "undefined" or "NaN"; a missing value reads "—".

const fin = (x) => typeof x === "number" && Number.isFinite(x);
export const pct = (x, d = 1) => (fin(x) ? `${x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%` : "—");
export const num = (x, d = 1) => (fin(x) ? `${x < 0 ? "−" : ""}${Math.abs(x).toFixed(d)}` : "—");

// The settings the address carries, with the page's defaults (the server holds the same).
export const FIELDS = ["source", "key", "freq", "mu", "sigma", "tails", "nu", "block", "rf", "leverage", "paths",
  "years", "start", "dd", "ruin", "seed"];
export const DEFAULTS = { source: "series", key: "", freq: "daily", mu: "5", sigma: "10", tails: "normal", nu: "5",
  block: "", rf: "", leverage: "1", paths: "10000", years: "1", start: "100", dd: "20", ruin: "50", seed: "1" };

/** The query string for the API and the address: every non-default setting, and the source's own fields only. */
export function queryFrom(st) {
  const q = new URLSearchParams();
  const series = st.source !== "stated";
  for (const k of FIELDS) {
    const v = String(st[k] ?? "").trim();
    if (series && ["freq", "mu", "sigma", "tails", "nu"].includes(k)) continue;
    if (!series && ["key", "block"].includes(k)) continue;
    if (k === "nu" && st.tails !== "t") continue;
    if (v === "" || (k !== "source" && k !== "key" && v === DEFAULTS[k])) continue;
    q.set(k, v);
  }
  if (!series) q.set("source", "stated");
  else q.delete("source");
  return q.toString();
}

/** The page's state from an address's query (unknown keys ignored). */
export function stateFrom(search) {
  const q = new URLSearchParams(search);
  const st = { ...DEFAULTS };
  for (const k of FIELDS) if (q.has(k)) st[k] = q.get(k);
  if (!q.has("source") && !q.has("key") && q.has("mu")) st.source = "stated";
  return st;
}

/** What is wrong before a request (every refusal says how to fix it), or "". */
export function stateProblem(st) {
  if (st.source !== "stated" && !st.key) return "Choose a series or saved portfolio from the list, or a stated distribution.";
  if (st.source === "stated" && st.tails === "t" && !(Number(st.nu) > 2)) {
    return "Degrees of freedom ν must be above 2.";
  }
  const n = Number(st.paths), y = Number(st.years), L = Number(st.leverage);
  if (!(n >= 1 && n <= 100000)) return "Paths: between 1 and 100,000.";
  if (!(y > 0 && y <= 30)) return "Horizon: more than 0 and at most 30 years.";
  if (!(L > 0 && L <= 10)) return "Leverage: more than 0 and at most 10.";
  return "";
}

/** The fan chart's bands (5–95 and 25–75) and median as SVG point lists in a w × h box. */
export function fanShapes(fan, w, h, pad = 6) {
  const t = fan.years;
  const vals = Object.values(fan.pcts).flat();
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const span = hi - lo || 1;
  const X = (i) => pad + (i * (w - 2 * pad)) / Math.max(t.length - 1, 1);
  const Y = (v) => h - pad - ((v - lo) * (h - 2 * pad)) / span;
  const line = (arr) => arr.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`);
  const band = (a, b) => [...line(fan.pcts[a]), ...line(fan.pcts[b]).reverse()].join(" ");
  return { outer: band("5", "95"), inner: band("25", "75"), median: line(fan.pcts["50"]).join(" "), lo, hi,
    y: Y, x: X, sample: (arr) => line(arr).join(" ") };
}

/** A histogram's bars as {x, y, w, h} in a w × h box, and the marks' x positions. */
export function histBars(hist, w, h, pad = 6) {
  const n = hist.counts.length;
  const top = Math.max(...hist.counts, 1);
  const lo = hist.edges[0], hi = hist.edges[n];
  const X = (v) => pad + ((v - lo) * (w - 2 * pad)) / (hi - lo || 1);
  const bars = hist.counts.map((c, i) => ({ x: X(hist.edges[i]), w: Math.max(X(hist.edges[i + 1]) - X(hist.edges[i]) - 1, 0.5),
    y: h - pad - (c * (h - 2 * pad)) / top, h: (c * (h - 2 * pad)) / top }));
  return { bars, marks: { p5: X(hist.p5), median: X(hist.median), p95: X(hist.p95) } };
}

/** The probabilities table's rows: label, probability, its standard error, count. */
export function probRows(res) {
  const p = res.probabilities;
  const s = res.settings;
  const rows = [[`Ends below the start (${num(s.start, 0)})`, p.below_start],
    [`A drawdown deeper than ${pct(s.dd_level, 0)} at any point`, p.dd_past],
    [`Falls below ${pct(s.ruin_level, 0)} of the start at any point`, p.below_ruin]];
  return rows.map(([label, v]) => [label, pct(v.p, 1), pct(v.se, 2), `${v.count.toLocaleString("en-US")} of ${s.paths.toLocaleString("en-US")}`]);
}

/** The medians beside the series' own history (— for a stated distribution). */
export function medianRows(res) {
  const m = res.medians;
  const h = (res.source && res.source.history) || null;
  return [["CAGR", pct(m.cagr, 2), h ? pct(h.cagr, 2) : "—"],
    [`Account at the horizon (start ${num(res.settings.start, 0)})`, num(m.terminal, 1), "—"],
    ["Maximum drawdown", pct(m.maxdd, 1), h ? pct(h.maxdd, 1) : "—"]];
}
