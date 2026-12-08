// Decision 203: the Portfolio Construction Lab's pure helpers (Node-tested). No DOM, no network. R3: no helper returns
// "null", "undefined" or "NaN"; a missing value reads "—".

import { fmtSigned } from "./format.js";
const fin = (x) => typeof x === "number" && Number.isFinite(x);
const pct = (x, d = 2) => (fin(x) ? `${x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(d)}%` : "—");
const num = (x, d = 2) => (fin(x) ? `${x < 0 ? "−" : ""}${Math.abs(x).toFixed(d)}` : "—");

export const SOURCE_LABELS = { futures: "Futures and DXY", equity: "Equity Lab stocks", "built-in": "Manager Attribution",
  import: "Imported", portfolio: "Saved portfolios", factor: "Factors (long-short and trend)" };

/** The configuration the API takes, from the page's state. */
export function configFrom(st) {
  const cfg = { inputs: [...st.inputs], rule: st.rule, rebalance: st.rebalance, cost_bp: Number(st.cost_bp),
    gross: Number(st.gross) };
  if (st.rule === "fixed") cfg.weights = Object.fromEntries(st.inputs.map((k) => [k, Number(st.weights[k] ?? 0)]));
  if (st.rule === "invvol" && st.lookback_rows) cfg.lookback_rows = Number(st.lookback_rows);
  if (st.rule === "tsmom") {                                   // 207(2): each setting only when typed (else the default)
    for (const k of ["tsmom_k", "tsmom_vol", "tsmom_com", "tsmom_warmup", "tsmom_cap"]) {
      if (st[k] !== undefined && st[k] !== "" && st[k] !== null) cfg[k] = Number(st[k]);
    }
  }
  for (const k of ["lookback_from", "lookback_to", "holdout_from", "holdout_to"]) if (st[k]) cfg[k] = st[k];
  return cfg;
}

/** What is wrong with the state before a request, or "" (every refusal says how to fix it). */
export function stateProblem(st, max = 1000) {
  if (!st.inputs.length) return "Choose at least one input from the list.";
  if (st.inputs.length > max) return `At most ${max} inputs (the setting portfolio_inputs): remove ${st.inputs.length - max}.`;
  if (st.rule === "fixed" && st.inputs.some((k) => !fin(Number(st.weights[k])))) return "Fixed weights: type a number for every input.";
  if ((st.holdout_from && !st.holdout_to) || (!st.holdout_from && st.holdout_to)) return "A holdout needs both a start and an end date.";
  if (!fin(Number(st.cost_bp)) || Number(st.cost_bp) < 0) return "The trading cost must be zero or more basis points.";
  return "";
}

/** The summary table's rows (label, value). */
export function summaryRows(s, deflated) {
  if (!s) return [];
  const rows = [["Period", `${s.first} to ${s.last} (${s.n} ${s.periods_per_year === 12 ? "months" : "days"})`],
    ["CAGR", pct(s.cagr)], ["Volatility (annualised)", pct(s.volatility)], ["Sharpe ratio (annualised)", num(s.sharpe)]];
  if (deflated) rows.push([deflated.kind === "dsr" ? "Deflated Sharpe ratio" : "Probabilistic Sharpe ratio", pct(deflated.value, 1)]);
  rows.push(["Sortino ratio", num(s.sortino)], ["Maximum drawdown", pct(s.max_drawdown)], ["Calmar ratio", num(s.calmar)],
    ["Worst period", `${pct(s.worst_period)} (${s.worst_date})`], ["Turnover per year", num(s.turnover_per_year)],
    ["Trading costs, total", pct(s.costs_total, 3)]);
  return rows;
}

/** Growth of 100 and its drawdown, as points in a w × h box (oldest left). */
export function growth(returns) {
  const out = [100];
  for (const r of returns || []) out.push(out[out.length - 1] * (1 + r));
  return out;
}

export function drawdowns(wealth) {
  let peak = -Infinity;
  return wealth.map((v) => { peak = Math.max(peak, v); return v / peak - 1; });
}

export function polyline(values, w, h, pad = 4, lo = null, hi = null) {
  if (!values || values.length < 2) return "";
  const a = lo ?? Math.min(...values), b = hi ?? Math.max(...values);
  const span = b - a || 1;
  return values.map((v, i) => `${(pad + (i * (w - 2 * pad)) / (values.length - 1)).toFixed(1)},` +
    `${(h - pad - ((v - a) * (h - 2 * pad)) / span).toFixed(1)}`).join(" ");
}

/** Stacked weights through time: for each input, its band's polygon points (positive weights stacked from 0; at most
 *  `n` samples, evenly spaced). */
export function stackedBands(weights, w, h, n = 200, pad = 4) {
  if (!weights || weights.length < 2) return [];
  const step = Math.max(1, Math.floor(weights.length / n));
  const rows = weights.filter((_, i) => i % step === 0);
  const K = rows[0].length;
  const tot = rows.map((r) => r.reduce((s, x) => s + Math.max(0, x), 0));
  const top = Math.max(1, ...tot);
  const x = (i) => pad + (i * (w - 2 * pad)) / (rows.length - 1);
  const y = (v) => h - pad - (v * (h - 2 * pad)) / top;
  const bands = [];
  const base = rows.map(() => 0);
  for (let k = 0; k < K; k++) {
    const upper = rows.map((r, i) => base[i] + Math.max(0, r[k]));
    const pts = [...upper.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`),
      ...base.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).reverse()];
    bands.push(pts.join(" "));
    upper.forEach((v, i) => { base[i] = v; });
  }
  return bands;
}

/** 208(1): the weights chart with shorts. Longs stack upward from 0 and shorts downward from 0, each input in its own
 *  colour on both sides; the axis spans the lowest net-short stack (never above 0) to the highest long stack (never
 *  below 1). A book with no short gives exactly stackedBands' polygons and no zero line. Returns {bands: [{k, side,
 *  pts}], zero (the zero line's y, or null), top, bottom, rows (the sampled row indices), x (row position → x)}. */
export function signedBands(weights, w, h, n = 200, pad = 4) {
  if (!weights || weights.length < 2) return { bands: [], zero: null, top: 1, bottom: 0, rows: [], x: [] };
  const step = Math.max(1, Math.floor(weights.length / n));
  const idx = weights.map((_, i) => i).filter((i) => i % step === 0);
  const rows = idx.map((i) => weights[i]);
  const K = rows[0].length;
  const pos = rows.map((r) => r.reduce((s, v) => s + Math.max(0, v), 0));
  const neg = rows.map((r) => r.reduce((s, v) => s + Math.min(0, v), 0));
  const top = Math.max(1, ...pos);
  const bottom = Math.min(0, ...neg);
  const xs = idx.map((_, i) => pad + (i * (w - 2 * pad)) / (rows.length - 1));
  const y = (v) => h - pad - ((v - bottom) * (h - 2 * pad)) / (top - bottom);
  const poly = (upper, lower) => [...upper.map((v, i) => `${xs[i].toFixed(1)},${y(v).toFixed(1)}`),
    ...lower.map((v, i) => `${xs[i].toFixed(1)},${y(v).toFixed(1)}`).reverse()].join(" ");
  const bands = [];
  const up = rows.map(() => 0);
  const down = rows.map(() => 0);
  for (let k = 0; k < K; k++) {
    const hi = rows.map((r, i) => up[i] + Math.max(0, r[k]));
    bands.push({ k, side: "long", pts: poly(hi, up) });
    hi.forEach((v, i) => { up[i] = v; });
  }
  if (bottom < 0) {
    for (let k = 0; k < K; k++) {
      if (!rows.some((r) => r[k] < 0)) continue;
      const lo = rows.map((r, i) => down[i] + Math.min(0, r[k]));
      bands.push({ k, side: "short", pts: poly(down, lo) });
      lo.forEach((v, i) => { down[i] = v; });
    }
  }
  return { bands, zero: bottom < 0 ? y(0) : null, top, bottom, rows: idx, x: xs };
}

/** 208(1): the weights chart's hover card for row i: every input's signed weight, then gross (Σ|w|) and net (Σw). */
export function weightsCard(dates, weights, i, names) {
  const r = weights[i];
  const pct = (v) => fmtSigned(v * 100, 1, "%").replace(" %", "%");
  const gross = r.reduce((s, v) => s + Math.abs(v), 0);
  const net = r.reduce((s, v) => s + v, 0);
  return { date: dates[i], rows: [...r.map((v, k) => [names[k], pct(v)]), ["Gross (sum of |w|)", (gross * 100).toFixed(1) + "%"],
    ["Net (sum of w)", pct(net)]] };
}

/** The trials table's rows. */
export function trialRows(trials) {
  return (trials || []).map((t, i) => ({ key: t.hash, cells: [String(i + 1), t.settings.inputs.join(", "),
    t.settings.rule, t.settings.rebalance, `${t.settings.cost_bp} bp`,
    t.settings.holdout_from ? `${t.settings.holdout_from} to ${t.settings.holdout_to}` : "none",
    num(t.sharpe), (t.time || "").replace("T", " ").replace("Z", " UTC")] }));
}

/** 206(2): the Path Simulator's address for a saved portfolio. */
export function simulateHref(slug) {
  return `/research/paths?key=${encodeURIComponent(slug)}`;
}

export const PALETTE = ["#844C4C", "#0B3D91", "#456B52", "#AB7E3E", "#5E5280", "#2E6E6A", "#C2410C", "#6A6259"];

/** 210(3): above 30 inputs (and unless "Show all"), the weights chart draws the 25 largest inputs by average |weight|
 *  and folds the rest into two bands, "Other longs" and "Other shorts". Returns {keys, names, weights} for the chart; at
 *  30 inputs or fewer (or showAll) the weights unchanged. */
export function topWeights(j, names, showAll = false, top = 25, full = 30) {
  const keys = j.config.inputs;
  if (showAll || keys.length <= full || !j.weight_order) return { keys, names: keys.map((k, i) => names[i]), weights: j.weights, folded: 0 };
  const keep = j.weight_order.slice(0, top);
  const idx = keep.map((k) => keys.indexOf(k));
  const rest = keys.map((_, i) => i).filter((i) => !idx.includes(i));
  const weights = j.weights.map((r) => [...idx.map((i) => r[i]),
    rest.reduce((s, i) => s + Math.max(0, r[i]), 0), rest.reduce((s, i) => s + Math.min(0, r[i]), 0)]);
  return { keys: [...keep, "_other_long", "_other_short"],
    names: [...idx.map((i) => names[i]), `Other longs (${rest.length} inputs)`, `Other shorts (${rest.length} inputs)`],
    weights, folded: rest.length };
}

/** 210(3): the contributions table's rows: above 30 inputs (unless showAll) the 25 largest by average |weight|. */
export function topContributions(rows, order, showAll = false, top = 25, full = 30) {
  if (showAll || !rows || rows.length <= full || !order) return { rows: rows || [], hidden: 0 };
  const rank = new Map(order.map((k, i) => [k, i]));
  const sorted = rows.slice().sort((a, b) => (rank.get(a.key) ?? 1e9) - (rank.get(b.key) ?? 1e9));
  return { rows: sorted.slice(0, top), hidden: sorted.length - top };
}

/** 210(3): the inputs whose first date is after `date` (to drop). `firsts` maps key → first date (YYYY-MM-DD). */
export function inputsStartingAfter(inputs, firsts, date) {
  if (!date) return [];
  return inputs.filter((k) => firsts[k] && firsts[k] > date);
}
