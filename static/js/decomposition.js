// Decision 172(2): the fitted equation with its numbers written in, and the decomposition of the mean excess return
// (every /fund model). Display only: every number comes from the API's `decomposition` block (regression.py), computed
// from the same design matrix and rows as the fit. Pure functions, tested in Node (tests/js/decision172.test.mjs).

const MINUS = "−";

/** A number with sign to 4 significant figures, as TeX ("1.234\times10^{-5}" for small magnitudes). */
export function sig4(x) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "\\text{n/a}";
  if (x === 0) return "0";
  const a = Math.abs(x);
  let s = a.toPrecision(4);
  if (s.includes("e")) {
    const [m, e] = s.split("e");
    s = `${m}\\times10^{${Number(e)}}`;
  }
  return s;
}

/** The displayed coefficient of a column: % per % (prices, timing HM), % per bp or per point (FRED), % per %² (TM). */
export function betaDisplay(row) {
  if (row.xbar_kind === "timing_tm") return { value: row.beta / 100, units: "% per %²" };
  return { value: row.beta * row.beta_display_scale, units: row.beta_units };
}

/** The displayed mean of a column in its own unit. */
export function xbarDisplay(row) {
  switch (row.xbar_kind) {
    case "price": case "timing_hm": return { value: row.xbar * 100, units: "%" };
    case "timing_tm": return { value: row.xbar * 1e4, units: "%²" };
    case "bp": return { value: row.xbar, units: "bp" };
    default: return { value: row.xbar, units: "points" };
  }
}

const UNIT_WORDS = { price: "% per period (a return)", timing_hm: "%, max(0, x) of the market's excess return",
  timing_tm: "%², the square of the market's excess return in %", bp: "basis points (a change)", pts: "points (a change)" };

/** The fitted equation's TeX: y_t = α̂ + Σ β̂ₖ xₖ,ₜ + e_t with the numbers, three terms a line. */
export function fittedTex(dec, alphaPct) {
  const terms = dec.rows.map((r) => {
    const b = betaDisplay(r).value;
    return `${b < 0 ? "-" : "+"} ${sig4(b)}\\,${r.symbol}`;
  });
  const head = `y_{t} &= ${alphaPct < 0 ? "-" : ""}${sig4(alphaPct)}`;
  const lines = [];
  for (let i = 0; i < terms.length; i += 3) lines.push(terms.slice(i, i + 3).join(" "));
  const body = lines.length ? [`${head} ${lines[0]}`, ...lines.slice(1).map((l) => `&\\quad ${l}`)] : [head];
  body[body.length - 1] += " + e_{t}";
  return `\\begin{aligned}${body.join(" \\\\ ")}\\end{aligned}`;
}

/** The fitted equation's Where-list (172(6)): every symbol with its meaning and unit. */
export function fittedWhere(dec, res) {
  const rf = res.ff_rf ? "the preset's own French one-month T-bill rate" : "the DTB3 3-month T-bill rate (Section 5)";
  const w = [
    { tex: "y_{t}", meaning: `the series' excess return in period t, its return minus ${rf}`, unit: "% per period" },
    { tex: "e_{t}", meaning: "the residual in period t, what the fitted terms leave unexplained", unit: "% per period" },
    { tex: "t", meaning: `the period index, over the N = ${dec.n} rows the model was fitted on`, unit: "a count" },
  ];
  for (const r of dec.rows) {
    const bd = betaDisplay(r);
    w.push({ tex: r.symbol, meaning: `${r.name}${r.lag ? ", one period earlier (the Dimson lag)" : ""}; its coefficient is ${bd.units}`,
             unit: UNIT_WORDS[r.xbar_kind] || "its own unit" });
  }
  return w;
}

export const MEAN_TEX = "\\bar{y} = \\hat\\alpha + \\sum_{k=1}^{K} \\hat\\beta_k\\, \\bar{x}_k, \\qquad \\bar{e} = 0";

export function meanWhere(dec) {
  return [
    { tex: "\\bar{y}", meaning: "the mean excess return over the fitted rows", unit: "% per period" },
    { tex: "\\hat\\alpha", meaning: "the fitted intercept", unit: "% per period" },
    { tex: "\\hat\\beta_k", meaning: "the fitted coefficient of column k", unit: "in its stated unit (% per %, % per bp, % per point or % per %²)" },
    { tex: "\\bar{x}_k", meaning: "the mean of column k over the same rows", unit: "in its own unit (%, bp, points or %²)" },
    { tex: "k", meaning: "the column index, 1 to K", unit: "a count" },
    { tex: "K", meaning: `the number of regressor columns (${dec.rows.length} here; a lag and a timing term each one column)`, unit: "a count" },
    { tex: "\\bar{e}", meaning: "the mean residual: zero for ordinary least squares with an intercept", unit: "% per period" },
  ];
}

function num(x, d) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "—";
  const t = Math.abs(x).toFixed(d);
  return x < 0 && Number(t) !== 0 ? MINUS + t : t;
}

/** Rows of the decomposition table: [cells…] with a class, in display units. */
export function tableRows(dec) {
  const out = [];
  const share = (s) => (s === null || s === undefined ? "—" : `${num(s * 100, 1)}%`);
  for (const r of dec.rows) {
    const b = betaDisplay(r);
    const x = xbarDisplay(r);
    out.push({ cls: r.lag ? "lag" : "", cells: [r.name, `${num(b.value, 4)} ${b.units}`, `${num(x.value, 4)} ${x.units}`,
      num(r.contribution * 100, 4), num(r.contribution_annual * 100, 2), share(r.share)] });
    const sub = dec.subtotals.find((s) => s.factor === r.factor && r.lag);
    if (sub) out.push({ cls: "sub", cells: [`${sub.name}: same day + lag`, "", "", num(sub.contribution * 100, 4),
      num(sub.contribution_annual * 100, 2), share(sub.share)] });
  }
  out.push({ cls: "alpha", cells: ["α̂ (intercept)", "", "", num(dec.alpha.estimate * 100, 4), num(dec.alpha.annual * 100, 2),
    share(dec.alpha.share)] });
  const e = dec.residual.mean * 100;
  out.push({ cls: "resid", cells: [`Residual (mean ${e === 0 ? "0" : e.toPrecision(2)}%, zero for OLS with an intercept)`, "", "",
    "0", "0", `— (variance share SSE / SST ${num((dec.residual.sse_over_sst || 0) * 100, 1)}%)`] });
  out.push({ cls: "total", cells: ["Total, α̂ + Σ β̂ₖ x̄ₖ", "", "", num(dec.total * 100, 4), num(dec.total_annual * 100, 2),
    share(dec.ybar ? dec.total / dec.ybar : null)] });
  out.push({ cls: "ybar", cells: ["Mean excess return ȳ, computed directly", "", "", num(dec.ybar * 100, 4),
    num(dec.ybar_annual * 100, 2), "100.0%"] });
  return out;
}
