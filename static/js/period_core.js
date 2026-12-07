// Decision 92(4), roadmap item 14: Fund Lab period selection, the browser's pure helpers (Node-tested). The window
// itself is applied once, on the server (tearsheet.py, `from` / `to`), to the returns before any statistic, chart,
// module or regression is computed; the browser recomputes after an edit from the windowed series it receives, so the
// two agree by construction (and the parity fixtures include windowed cases).

import { encodeModel, decodeModel } from "./factor_toggles.js";

export const MIN_WINDOW_N = 12;
const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;
const DAY_RE = /^\d{4}-(0[1-9]|1[0-2])-\d{2}$/;

/** A period bound as the address and the server accept it: YYYY-MM or YYYY-MM-DD (a real date). */
export function isBound(s) {
  if (typeof s !== "string") return false;
  if (MONTH_RE.test(s)) return true;
  if (!DAY_RE.test(s)) return false;
  const [y, m, d] = s.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d));
  return t.getUTCMonth() === m - 1 && t.getUTCDate() === d;
}

/** A bound snapped to the view's frequency: monthly views use YYYY-MM; daily views keep a day (a month stays a month,
 *  which the server reads as its first or last day). */
export function snapBound(s, frequency) {
  if (!isBound(s)) return null;
  return frequency === "monthly" ? s.slice(0, 7) : s;
}

/** Decision 92(4), under a year: the cumulative return is the headline and every annualised figure says what it rests
 *  on, "annualised from N months" (or days), shown as secondary. */
export function subYear(n, periodsPerYear, view) {
  const unit = view === "daily" ? "days" : "months";
  const sub = n < periodsPerYear;
  return { sub, label: sub ? `annualised from ${n} ${unit}` : "", unit };
}

/** The matrix click state machine (decision 92(4)). A click on a year label (or a daily row's month label) or a
 *  shift-click on a month cell sets the start; the next one sets the end and gives the window (start and end swapped
 *  if the end is earlier). click: {kind: "year" | "month", value: "2009" | "2009-03"}. */
export function matrixClick(state, click) {
  const startOf = (c) => (c.kind === "year" ? `${c.value}-01` : c.value);
  const endOf = (c) => (c.kind === "year" ? `${c.value}-12` : c.value);
  if (!state || !state.pending) {
    return { state: { pending: click }, window: null,
      note: `Start ${startOf(click)} chosen. Click a year (or shift-click a month) for the end; Esc cancels.` };
  }
  const p = state.pending;
  let from = startOf(p), to = endOf(click);
  if (to < from) { from = startOf(click); to = endOf(p); }
  return { state: { pending: null }, window: { from, to }, note: "" };
}

/** The Fund Lab address: #fund=<slug>&view=…&window=… (a 252-day preset) or &from=…&to=… (a chosen period, which
 *  replaces the preset), and &y=<chart>:<min>,<max>;… for fixed y-axes (decision 92(5)); decision 192: &model=…,
 *  &off=… (the unticked factors) and &fac=… (the macro set) for the regression's model and its subset. */
export function encodeFundHash(st) {
  const p = new URLSearchParams();
  p.set("fund", st.slug);
  if (st.view) p.set("view", st.view);
  if (st.from || st.to) {
    if (st.from) p.set("from", st.from);
    if (st.to) p.set("to", st.to);
  } else if (st.window) {
    p.set("window", st.window);
  }
  if (st.reg) encodeModel(p, st.reg, st.macroDefault || []);
  const ys = Object.keys(st.y || {}).sort().map((k) => `${k}:${st.y[k].min},${st.y[k].max}`);
  if (ys.length) p.set("y", ys.join(";"));
  return `#${p.toString().replace(/%3A/g, ":").replace(/%2C/g, ",").replace(/%3B/g, ";")}`;
}

/** The address read back. A link with a series but no window or period means the full history (91(1) style). */
export function decodeFundHash(hash) {
  let p;
  try { p = new URLSearchParams((hash || "").replace(/^#/, "")); } catch { return {}; }
  const out = { slug: p.get("fund"), view: p.get("view") };
  const from = p.get("from"), to = p.get("to");
  if (isBound(from)) out.from = from;
  if (isBound(to)) out.to = to;
  out.window = out.from || out.to ? null : p.get("window") || (out.slug ? "full" : "latest");
  const y = {};
  for (const item of (p.get("y") || "").split(";")) {
    const [k, v] = item.split(":");
    if (!/^[a-z0-9][a-z0-9-]{0,31}$/.test(k || "") || !v) continue;
    const [a, b] = v.split(",").map(Number);
    if (Number.isFinite(a) && Number.isFinite(b) && a < b) y[k] = { min: a, max: b };
  }
  if (Object.keys(y).length) out.y = y;
  const reg = decodeModel(p);
  if (Object.keys(reg).length) out.reg = reg;
  return out;
}

/** "Jan 2009 – Dec 2011 · N = 36" for the popups and the provenance line. */
export function windowText(w, n) {
  if (!w) return `N = ${n}`;
  return `${w.start} to ${w.end} · N = ${n}`;
}
