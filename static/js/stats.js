// JavaScript copy of the Section 5 formulas in macrolab/stats.py (Milestone 3b).
//
// Python stays the source of truth. These functions exist so the page can recompute instantly
// after a cell edit and fill the popups with intermediate numbers. tests/js/parity.test.mjs checks
// every output against fixtures written by Python (tolerance 1e-10 + 1e-9·|py|, spec Section 3).
// Plain ES module with no browser APIs, so Node.js can import it directly.
//
// Inputs are per-period simple returns as decimals. P = periods per year.
// A result that Python cannot produce (too few observations, division by zero) is NaN here.

const DAY_MS = 86400000;

export function sum(a) {
  let s = 0;
  for (let i = 0; i < a.length; i++) s += a[i];
  return s;
}

export function mean(a) {
  return a.length ? sum(a) / a.length : NaN;
}

/** ∏(1 + r_t) − 1. Always compounded, never summed. */
export function cumulativeReturn(r) {
  let w = 1;
  for (let i = 0; i < r.length; i++) w *= 1 + r[i];
  return w - 1;
}

/** (∏(1 + r_t))^(P/N) − 1. */
export function cagr(r, P) {
  return (cumulativeReturn(r) + 1) ** (P / r.length) - 1;
}

/** Sum of squared deviations from the mean, Σ(r_t − r̄)². */
export function sumSquaredDeviations(r) {
  const m = mean(r);
  let s = 0;
  for (let i = 0; i < r.length; i++) s += (r[i] - m) ** 2;
  return s;
}

/** Sample standard deviation s = √(Σ(r_t − r̄)² / (N − 1)). */
export function volatility(r) {
  return r.length < 2 ? NaN : Math.sqrt(sumSquaredDeviations(r) / (r.length - 1));
}

export function excessReturns(r, rf) {
  return r.map((v, i) => v - rf[i]);
}

/** √((1/N) Σ min(x_t, 0)²) over ALL N periods. */
export function downsideDeviation(x) {
  let s = 0;
  for (let i = 0; i < x.length; i++) s += Math.min(x[i], 0) ** 2;
  return Math.sqrt(s / x.length);
}

function isoToMs(iso) {
  const [y, m, d] = iso.split("-").map(Number);
  return Date.UTC(y, m - 1, d);
}

/** Wealth from 100, high-water mark, drawdowns, maximum drawdown and underwater spells. */
export function drawdowns(r, dates = null) {
  const n = r.length;
  const wealth = new Array(n + 1);
  const hwm = new Array(n + 1);
  wealth[0] = 100;
  hwm[0] = 100;
  let c = 1;
  for (let t = 0; t < n; t++) {
    c *= 1 + r[t];
    wealth[t + 1] = 100 * c;
    hwm[t + 1] = Math.max(hwm[t], wealth[t + 1]);
  }
  const dd = new Array(n);
  let mddIndex = 0;
  for (let t = 0; t < n; t++) {
    dd[t] = wealth[t + 1] / hwm[t + 1] - 1;
    if (dd[t] < dd[mddIndex]) mddIndex = t;
  }
  const spells = [];
  let t = 0;
  while (t < n) {
    if (dd[t] < 0) {
      const s = t;
      let trough = dd[t];
      while (t < n && dd[t] < 0) { trough = Math.min(trough, dd[t]); t += 1; }
      const e = t - 1;
      const ongoing = e === n - 1;
      let days = null;
      if (dates) {
        const peak = s > 0 ? dates[s - 1] : dates[0];
        const end = ongoing ? dates[e] : dates[e + 1];
        days = Math.round((isoToMs(end) - isoToMs(peak)) / DAY_MS);
      }
      spells.push({ start: s, end: e, periods: e - s + 1, ongoing, trough, days });
    } else {
      t += 1;
    }
  }
  let longest = null;
  for (const sp of spells) if (!longest || sp.periods > longest.periods) longest = sp;
  // The peak behind the maximum drawdown: the last wealth point at the high-water mark before the trough.
  const peakValue = hwm[mddIndex + 1];
  let peakIndex = 0;
  for (let p = 0; p <= mddIndex + 1; p++) if (wealth[p] === peakValue) peakIndex = p;
  const mddSpell = spells.find((sp) => sp.start <= mddIndex && mddIndex <= sp.end) || null;
  return {
    wealth, hwm, drawdown: dd, maxDrawdown: dd[mddIndex], mddIndex, peakIndex, peakValue,
    spells, longest, mddOngoing: mddSpell ? mddSpell.ongoing : false,
  };
}

/** Biased central moments m2, m3, m4 (divided by N), used by G1 and G2. */
export function centralMoments(r) {
  const n = r.length;
  const m = mean(r);
  let m2 = 0, m3 = 0, m4 = 0;
  for (let i = 0; i < n; i++) {
    const d = r[i] - m;
    const d2 = d * d;
    m2 += d2; m3 += d2 * d; m4 += d2 * d2;
  }
  return { m2: m2 / n, m3: m3 / n, m4: m4 / n };
}

/** Adjusted Fisher-Pearson skewness G1 = g1 · √(N(N − 1)) / (N − 2), g1 = m3 / m2^1.5. */
export function skewness(r) {
  const n = r.length;
  if (n < 3) return NaN;
  const { m2, m3 } = centralMoments(r);
  return (m3 / m2 ** 1.5) * Math.sqrt(n * (n - 1)) / (n - 2);
}

/** Bias-adjusted excess kurtosis G2 = ((N + 1) g2 + 6)(N − 1) / ((N − 2)(N − 3)), g2 = m4 / m2² − 3. */
export function excessKurtosis(r) {
  const n = r.length;
  if (n < 4) return NaN;
  const { m2, m4 } = centralMoments(r);
  const g2 = m4 / (m2 * m2) - 3;
  return ((n + 1) * g2 + 6) * (n - 1) / ((n - 2) * (n - 3));
}

/** Pearson correlation over the periods where both values exist (y may contain nulls). */
export function correlation(x, y) {
  const xs = [], ys = [];
  for (let i = 0; i < x.length; i++) {
    if (y[i] !== null && y[i] !== undefined && !Number.isNaN(y[i])) { xs.push(x[i]); ys.push(y[i]); }
  }
  const n = xs.length;
  const mx = mean(xs), my = mean(ys);
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) {
    const dx = xs[i] - mx, dy = ys[i] - my;
    sxy += dx * dy; sxx += dx * dx; syy += dy * dy;
  }
  const value = n >= 3 ? Math.max(-1, Math.min(1, sxy / Math.sqrt(sxx * syy))) : NaN;
  return { value, n, mx, my, sxy, sxx, syy };
}

/** ρ̂_1..ρ̂_q with the full-sample mean and denominator. NaN when q ≥ N. */
export function autocorrelations(r, q) {
  const n = r.length;
  if (q >= n) return new Array(q).fill(NaN);
  const m = mean(r);
  const d = r.map((v) => v - m);
  let denom = 0;
  for (let i = 0; i < n; i++) denom += d[i] * d[i];
  const out = [];
  for (let k = 1; k <= q; k++) {
    let s = 0;
    for (let t = k; t < n; t++) s += d[t] * d[t - k];
    out.push(s / denom);
  }
  return out;
}

/** Var = P · s² · [1 + 2 Σ_{k=1}^{q} (1 − k/P) ρ̂_k]. NaN when q ≥ P or q ≥ N. */
export function autocorrAdjustedAnnualVariance(r, P, q) {
  if (q >= P) return NaN;
  const rho = autocorrelations(r, q);
  let s = 0;
  for (let k = 1; k <= q; k++) s += (1 - k / P) * rho[k - 1];
  return P * volatility(r) ** 2 * (1 + 2 * s);
}

/**
 * Everything the tear sheet shows for one sample, plus the intermediate numbers the popups
 * substitute into the formulas. Input: { r, rf, spy, P, dates, q, tcrit }.
 */
export function computeAll({ r, rf, spy = null, P, dates = null, q = 5, tcrit = NaN }) {
  const n = r.length;
  const sqrtP = Math.sqrt(P);
  const m = mean(r);
  const sd = volatility(r);
  const annVol = sd * sqrtP;
  const annMean = m * P;
  const growth = cagr(r, P);

  const x = excessReturns(r, rf);
  const meanExcess = mean(x);
  const sdExcess = volatility(x);
  const sharpe = (meanExcess * P) / (sdExcess * sqrtP);
  const downside = downsideDeviation(x);
  const annDownside = downside * sqrtP;
  const sortino = annDownside > 0 ? (meanExcess * P) / annDownside : NaN;
  let downPeriods = 0;
  for (const v of x) if (v < 0) downPeriods += 1;

  const dd = drawdowns(r, dates);
  const calmar = dd.maxDrawdown < 0 ? growth / Math.abs(dd.maxDrawdown) : NaN;
  const moments = centralMoments(r);
  const corr = spy ? correlation(r, spy) : { value: NaN, n: 0 };
  const rho = autocorrelations(r, q);
  const adjVar = autocorrAdjustedAnnualVariance(r, P, q);
  const se = sd / Math.sqrt(n);

  return {
    n,
    cumulative: cumulativeReturn(r),
    cagr: growth,
    mean: m,
    annMean,
    sumSqDev: sumSquaredDeviations(r),
    sd,
    annVol,
    halfVariance: 0.5 * annVol * annVol,
    approxGeometric: annMean - 0.5 * annVol * annVol,
    dragGap: annMean - growth,
    se,
    ciLow: m - tcrit * se,
    ciHigh: m + tcrit * se,
    meanExcess,
    sdExcess,
    annMeanExcess: meanExcess * P,
    annVolExcess: sdExcess * sqrtP,
    sharpe,
    sumSqDown: downside * downside * n,
    downside,
    annDownside,
    sortino,
    downPeriods,
    adjustedSortino: sortino / Math.SQRT2,
    wealth: dd.wealth,
    drawdown: dd.drawdown,
    maxDrawdown: dd.maxDrawdown,
    mddIndex: dd.mddIndex,
    peakIndex: dd.peakIndex,
    peakValue: dd.peakValue,
    troughValue: dd.wealth[dd.mddIndex + 1],
    mddOngoing: dd.mddOngoing,
    longestPeriods: dd.longest ? dd.longest.periods : 0,
    longestDays: dd.longest ? dd.longest.days : 0,
    longestOngoing: dd.longest ? dd.longest.ongoing : false,
    calmar,
    m2: moments.m2,
    m3: moments.m3,
    m4: moments.m4,
    skewness: skewness(r),
    excessKurtosis: excessKurtosis(r),
    corr: corr.value,
    corrN: corr.n,
    corrSxy: corr.sxy,
    corrSxx: corr.sxx,
    corrSyy: corr.syy,
    autocorrs: rho,
    adjVar,
    adjVol: Math.sqrt(adjVar),
  };
}

// ---------------------------------------------------------------------------
// Study modules A and B (Milestone 4)
// ---------------------------------------------------------------------------

export const BIN_WIDTHS = { daily: [0.001, 0.0025, 0.005, 0.01], monthly: [0.005, 0.01, 0.02, 0.05] };
export const MAX_BINS = 40;

/** Area_g = (P / (N − 1)) Σ_{t∈g} (r_t − r̄)², groups in order of first appearance. */
export function varianceSquareAreas(r, P, groups) {
  const n = r.length;
  const m = mean(r);
  const scale = P / (n - 1);
  const out = new Map();
  for (let i = 0; i < n; i++) {
    const g = groups[i];
    out.set(g, (out.has(g) ? out.get(g) : 0) + scale * (r[i] - m) ** 2);
  }
  return out;
}

/** Percentile with linear interpolation between order statistics (numpy's default). */
export function percentile(r, p) {
  const a = r.slice().sort((x, y) => x - y);
  const h = (a.length - 1) * p;
  const lo = Math.floor(h);
  const hi = Math.min(lo + 1, a.length - 1);
  return a[lo] + (h - lo) * (a[hi] - a[lo]);
}

export function median(r) {
  const a = r.slice().sort((x, y) => x - y);
  const n = a.length;
  return n % 2 ? a[(n - 1) / 2] : (a[n / 2 - 1] + a[n / 2]) / 2;
}

/** Historical VaR (the level percentile) and CVaR (mean of returns at or below VaR). */
export function varCvar(r, level = 0.05) {
  const v = percentile(r, level);
  const tail = r.filter((x) => x <= v);
  return { var: v, cvar: mean(tail), cvarCount: tail.length };
}

export const BIN_EDGE_SNAP = 1e-9; // in units of one bin width

/** Bin k covers [k·w, (k + 1)·w). A value within 1e-9 bin widths below the next edge up belongs to
 * that bin (binary rounding puts −0.07 / 0.01 at −7.000000000000001). Same rule as stats.bin_index. */
export function binIndex(value, width) {
  const x = value / width;
  let k = Math.floor(x);
  if ((k + 1) - x < BIN_EDGE_SNAP) k += 1;
  return k;
}

export function chooseBinWidth(r, frequency) {
  const widths = BIN_WIDTHS[frequency === "daily" ? "daily" : "monthly"];
  let lo = Infinity, hi = -Infinity;
  for (const v of r) { if (v < lo) lo = v; if (v > hi) hi = v; }
  for (const w of widths) if (binIndex(hi, w) - binIndex(lo, w) + 1 <= MAX_BINS) return w;
  return widths[widths.length - 1];
}

export function histogram(r, width) {
  const ks = r.map((v) => binIndex(v, width));
  const k0 = Math.min(...ks);
  const counts = new Array(Math.max(...ks) - k0 + 1).fill(0);
  for (const k of ks) counts[k - k0] += 1;
  return { k0, counts };
}

export function winLoss(r) {
  let up = 0, down = 0, flat = 0;
  for (const v of r) { if (v > 0) up += 1; else if (v < 0) down += 1; else flat += 1; }
  return { up, down, flat };
}

const GROUPINGS = { daily: ["day", "week", "month"], monthly: ["month", "quarter", "year"] };
const DEFAULT_GROUPING = { daily: "month", monthly: "year" };

/** Each group's square area and its run of periods [start, stop), groups in order of first appearance. */
export function groupRows(r, P, labels) {
  const counts = new Map();
  for (const g of labels) counts.set(g, (counts.get(g) || 0) + 1);
  const rows = [];
  let start = 0;
  for (const [label, area] of varianceSquareAreas(r, P, labels)) {
    const stop = start + counts.get(label);
    rows.push({ label, area, start, stop });
    start = stop;
  }
  return rows;
}

/** The modules block, same shape as the API's "modules". groupings: { name: one label per period }. */
export function computeModules({ r, P, groupings, frequency, q = 5 }) {
  const n = r.length;
  const freq = frequency === "daily" ? "daily" : "monthly";
  const periodAreas = Array.from(varianceSquareAreas(r, P, r.map((_, i) => i)).values());
  const rows = {};
  for (const [name, labels] of Object.entries(groupings)) rows[name] = groupRows(r, P, labels);
  const def = DEFAULT_GROUPING[freq];
  const tail = varCvar(r);
  const width = chooseBinWidth(r, frequency);
  const hist = histogram(r, width);
  return {
    variance: {
      period_areas: periodAreas,
      groups: rows[def],
      group_unit: def,
      groupings: rows,
      grouping_order: GROUPINGS[freq],
      default_grouping: def,
      annual_var: P * volatility(r) ** 2,
      adjusted_var: autocorrAdjustedAnnualVariance(r, P, q),
    },
    distribution: {
      width, k0: hist.k0, counts: hist.counts,
      mean: mean(r), median: median(r), sd: volatility(r),
      var: tail.var, cvar: tail.cvar, cvar_count: tail.cvarCount,
      ...winLoss(r),
      small_sample: n < 36,
    },
  };
}

// ---------------------------------------------------------------------------
// Rolling 12-month returns (decision 181, roadmap item 27); parity with stats.rolling_compound / rolling_summary
// ---------------------------------------------------------------------------

const monthIndex = (m) => { const [y, mo] = m.split("-").map(Number); return y * 12 + mo - 1; };
const monthLabel = (i) => `${String(Math.floor(i / 12)).padStart(4, "0")}-${String((i % 12) + 1).padStart(2, "0")}`;

/** Every window of k consecutive complete months: ∏(1 + r_i) − 1; a missing or incomplete month (null) breaks it. */
export function rollingCompound(months, r, k = 12) {
  const by = new Map();
  months.forEach((m, i) => by.set(monthIndex(m), r[i] === null || r[i] === undefined || !Number.isFinite(r[i]) ? null : r[i]));
  const out = [];
  for (const end of [...by.keys()].sort((a, b) => a - b)) {
    let w = 1, ok = true;
    for (let i = end - k + 1; i <= end; i += 1) {
      const v = by.get(i);
      if (v === null || v === undefined) { ok = false; break; }
      w *= 1 + v;
    }
    if (ok) out.push({ start: monthLabel(end - k + 1), end: monthLabel(end), value: w - 1 });
  }
  return out;
}

/** Decision 182(1): a window holding a month of `estimatedPeriods` is marked, with those months. */
export function markEstimated(windows, estimatedPeriods) {
  const est = [...new Set(estimatedPeriods || [])].sort();
  return windows.map((w) => {
    const a = monthIndex(w.start), b = monthIndex(w.end);
    const months = est.filter((m) => a <= monthIndex(m) && monthIndex(m) <= b);
    return { ...w, estimated: months.length > 0, estimated_months: months };
  });
}

export function rollingSummary(windows) {
  const n = windows.length;
  if (!n) return { n: 0, worst: null, best: null, median: null, latest: null, share_positive: null };
  const v = windows.map((w) => w.value);
  let lo = 0, hi = 0;
  v.forEach((x, i) => { if (x < v[lo]) lo = i; if (x > v[hi]) hi = i; });
  const at = (i) => {
    const e = { value: v[i], end: windows[i].end };
    if (windows[i].estimated_months) e.estimated_months = [...windows[i].estimated_months];
    return e;
  };
  return { n, worst: at(lo), best: at(hi), median: { value: median(v) }, latest: at(n - 1),
           share_positive: v.filter((x) => x > 0).length / n };
}
