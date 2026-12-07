// Decision 136 (B3–B6): the Regression model (exposures) section's equations, symbol key, coefficient rows and charts.
// Every number comes from /api/factors/exposure (Lab 1's engine on the server); nothing here recomputes a statistic.
// Pure helpers (no DOM) are tested in Node (tests/js/factors_fit.test.mjs); the chart functions write SVG strings with
// Lab 1's classes (sq, sq-sst, sq-ssr, sq-sse, pt, fit, ybar, grid, tick, axis-label, rg-bar) so both Labs look alike.

const MINUS = "−";
export const TERMS_PER_LINE = 4;                       // B3: more than 4 terms break onto a further aligned line
export const SQUARES_MAX_POINTS = 300;                 // Lab 1's rule (Milestone 5 decision 9)

const finite = (x) => typeof x === "number" && Number.isFinite(x);

/** A factor symbol ("EQ", "\\Delta RY") as TeX: \mathrm{EQ}, \Delta\mathrm{RY}. */
export function texBase(symbol) {
  const m = /^\\Delta\s*(.+)$/.exec(symbol || "");
  return m ? `\\Delta\\mathrm{${m[1]}}` : `\\mathrm{${symbol}}`;
}

/** A coefficient's symbol from the API ("EQ_t", "\\Delta RY_{t-1}") split into its TeX variable and β subscript. */
export function texTerm(sym) {
  const m = /^(.*?)_(\{t-1\}|t)$/.exec(sym || "");
  const base = m ? m[1] : sym;
  const lag = !!(m && m[2] === "{t-1}");
  const b = texBase(base);
  return { variable: `${b}_{${lag ? "t-1" : "t"}}`, beta: `\\beta_{${b}${lag ? ",1" : ""}}`,
    betaHat: `\\hat{\\beta}_{${b}${lag ? ",1" : ""}}` };
}

function fixed(x, d) {
  const t = Math.abs(x).toFixed(d);
  return Number(t) === 0 ? (0).toFixed(d) : t;
}

/** The stated model with the chosen terms (population symbols, no numbers). */
export function statedTex(coefficients, perLine = 0) {
  const terms = (coefficients || []).map((c) => { const t = texTerm(c.symbol); return `+ ${t.beta}\\,${t.variable}`; });
  terms.push("+ \\varepsilon_t");
  if (!perLine) return `r_t = \\alpha ${terms.join(" ")}`;
  // narrow screens: `perLine` terms a line, aligned under the first
  const lines = [`r_t &= \\alpha`];
  for (let i = 0; i < terms.length; i += perLine) lines.push(`&\\quad ${terms.slice(i, i + perLine).join(" ")}`);
  return `\\begin{aligned}${lines.join(" \\\\ ")}\\end{aligned}`;
}

// 145(3): the stated model names its parts with \underbrace labels in plain words. Narrow screens stack the terms one a
// line with each label split onto short lines, so nothing scrolls sideways at 390 px.
export const PART_LABELS = Object.freeze({
  r: (inst) => `${inst}'s return, % (excess)`,
  alpha: "intercept: the average return no factor explains",
  term: "exposure × factor move",
  eps: "residual: what the factors leave unexplained that day",
});
export const NARROW_LABEL_CHARS = 18;

/** A label as TeX text: % escaped; with `wrap`, split at word boundaries into lines of at most `wrap` characters. */
export function labelTex(text, wrap = 0) {
  const esc = (t) => `\\text{${t.replace(/\\/g, "").replace(/([%&#$_{}])/g, "\\$1")}}`;
  if (!wrap) return esc(text);
  const lines = [];
  let cur = "";
  for (const w of text.split(" ")) {
    if (cur && (cur + " " + w).length > wrap) { lines.push(cur); cur = w; } else cur = cur ? `${cur} ${w}` : w;
  }
  if (cur) lines.push(cur);
  return lines.length > 1 ? `\\substack{${lines.map(esc).join(" \\\\ ")}}` : esc(lines[0]);
}

/** The labelled stated model: r_t = α + Σ β_k F_k,t + ε_t with each part under an \underbrace label. `narrow`: one
 *  term a line, labels wrapped. */
export function labelledTex(coefficients, inst, narrow = false) {
  const wrap = narrow ? NARROW_LABEL_CHARS : 0;
  const ub = (body, label) => `\\underbrace{${body}}_{${labelTex(label, wrap)}}`;
  const lhs = ub("r_t", PART_LABELS.r(inst || "the instrument"));
  const alpha = ub("\\alpha", PART_LABELS.alpha);
  const terms = (coefficients || []).map((c) => { const t = texTerm(c.symbol); return ub(`${t.beta}\\,${t.variable}`, PART_LABELS.term); });
  const eps = ub("\\varepsilon_t", PART_LABELS.eps);
  if (!narrow) return `${lhs} = ${alpha} ${[...terms, eps].map((t) => `+ ${t}`).join(" ")}`;
  const lines = [`${lhs} &= ${alpha}`, ...[...terms, eps].map((t) => `&\\quad + ${t}`)];
  return `\\begin{aligned}${lines.join(" \\\\[4pt] ")}\\end{aligned}`;
}

/** One fitted term: "+ \\underset{(0.0575)}{0.9099}\\,\\mathrm{USD}_t", a negative coefficient written "− …". */
function fittedTerm(est, se, variable, first) {
  const sign = est < 0 && Number(fixed(est, 4)) !== 0 ? "-" : "+";       // TeX's "-" sets a true minus sign
  const body = `\\underset{(${fixed(se, 4)})}{${fixed(est, 4)}}${variable ? `\\,${variable}` : ""}`;
  if (first) return sign === "-" ? `-${body}` : body;
  return `${sign} ${body}`;
}

/** The fitted equation r̂_t = α̂ + Σ β̂_k F_k,t with the numbers (4 decimals) and the Newey–West standard errors in
 *  parentheses under each coefficient. `perLine` terms (after the intercept) per line: more break onto further aligned
 *  lines; 1 gives one term per line (phone width). */
export function fittedTex(j, perLine = TERMS_PER_LINE) {
  if (!j || !finite(j.alpha)) return "";
  const parts = [fittedTerm(j.alpha, j.alpha_se_nw, "", true)];
  for (const c of j.coefficients || []) parts.push(fittedTerm(c.beta, c.se_nw, texTerm(c.symbol).variable, false));
  const lines = [];
  const head = parts[0];
  const rest = parts.slice(1);
  const n = Math.max(1, perLine);
  if (rest.length <= n && perLine >= TERMS_PER_LINE) return `\\hat{r}_t = ${[head, ...rest].join(" ")}`;
  lines.push(`\\hat{r}_t &= ${head}${perLine === 1 ? "" : " " + rest.slice(0, n).join(" ")}`);
  const tail = perLine === 1 ? rest : rest.slice(n);
  for (let i = 0; i < tail.length; i += n) lines.push(`&\\quad ${tail.slice(i, i + n).join(" ")}`);
  return `\\begin{aligned}${lines.join(" \\\\ ")}\\end{aligned}`;
}

/** The fit line under the equation: R², adjusted R², N, s_e, Newey–West lags. */
export function fitLine(j) {
  if (!j || !finite(j.r2)) return "";
  const plain = (x, d) => (x < 0 && Number(fixed(x, d)) !== 0 ? MINUS : "") + fixed(x, d);   // 138(5): adjusted R² can be negative
  return `\\(R^2\\) ${plain(j.r2, 3)} · adjusted \\(R^2\\) ${plain(j.r2_adj, 3)} · N = ${j.n} · \\(s_e\\) ${fixed(j.resid_sd, 4)}% · ` +
    `Newey–West lags ${j.nw_lags} · standard errors (Newey–West) in parentheses`;
}

const signed = (x, d) => (finite(x) ? (x < 0 && Number(fixed(x, d)) !== 0 ? MINUS : Number(fixed(x, d)) === 0 ? "" : "+") + fixed(x, d) : "—");

/** B4: the symbol key rows [symbol (TeX), meaning, unit and source, values]. `method` = factor_set.methodology(). */
export function symbolKey(j, method) {
  if (!j || !Array.isArray(j.coefficients)) return [];
  const byKey = Object.fromEntries((method || []).map((m) => [m.key, m]));
  const rows = [["r_t", `${j.key}'s return`, `% per period, excess return (${(j.target && j.target.excess) || "excess return"})`, ""]];
  for (const c of j.coefficients) {
    const base = c.factor.replace(/_lag1$/, "");
    const m = byKey[base] || {};
    rows.push([texTerm(c.symbol).variable, c.name, `${m.unit_words || c.unit}; ${m.series || ""}`.replace(/; $/, ""),
      `mean ${signed(c.factor_mean, 4)}, s.d. ${fixed(c.factor_sd, 4)}`]);
  }
  rows.push(["\\hat{\\alpha}", "intercept", `% per period; annualised ×${j.periods_per_year}, arithmetic ×P (Section 5)`,
    `${signed(j.alpha, 4)}% per period = ${signed(j.alpha_annual, 2)}% a year`]);
  for (const c of j.coefficients) rows.push([texTerm(c.symbol).betaHat, `beta on ${c.name}`, c.unit, ""]);
  rows.push(["e_t = r_t - \\hat{r}_t", "residual", "% per period", `\\(s_e\\) ${fixed(j.resid_sd, 4)}%`]);
  return rows;
}

/** B5: the coefficient table's rows (α̂ first, then each coefficient): [symbol TeX, name, estimate, unit, std beta,
 *  s.e., t, VIF, one-factor β̂ (same rows) with its t (140(4))]; "—" where a column does not apply. */
export function coefficientRows(j) {
  if (!j || !Array.isArray(j.coefficients)) return [];
  const d = (x, k) => (finite(x) ? (x < 0 && Number(fixed(x, k)) !== 0 ? MINUS : "") + fixed(x, k) : "—");
  const out = [{ factor: "alpha", cells: ["\\hat{\\alpha}", "Intercept", d(j.alpha, 4), "% per period", "—", d(j.alpha_se_nw, 4),
    d(j.alpha_t, 2), "—", "—"] }];
  for (const c of j.coefficients) {
    out.push({ factor: c.factor, flag: c.vif_flag, cells: [texTerm(c.symbol).betaHat, c.name, d(c.beta, 4), c.unit,
      d(c.std_beta, 3), d(c.se_nw, 4), d(c.t, 2), c.vif == null ? "—" : d(c.vif, 2) + (c.vif_flag ? " (above 10)" : ""),
      finite(c.beta_uni) ? `${d(c.beta_uni, 4)} (t ${d(c.t_uni, 2)})` : "—"] });
  }
  return out;
}

/** Which chart(s) to draw (B6): one regressor → the scatter; two or more → actual vs fitted and the added-variable
 *  plot. */
export function chartKind(j) {
  const k = (j && j.coefficients || []).length;
  return k === 1 ? "scatter" : k >= 2 ? "fitted" : "none";
}

function step(span) {
  const raw = (span || 1) / 5;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const n = raw / mag;
  return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag;
}

const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** One fit chart as an SVG string. spec: xs, ys, fitted (ŷ per point), line {kind: "line", a, b} (y = a + b x),
 *  ybar, squares ("none" | "sst" | "ssr" | "sse"), squaresAll, xLabel, yLabel, label (a caption drawn at the top
 *  right), diag (draw the 45° line: actual vs fitted), dates, width, height. Squares: SST from y to ȳ, SSR from ŷ to
 *  ȳ, SSE from y to ŷ (Lab 1's convention), at the y-axis scale. */
export function fitSvg(spec) {
  const width = Math.max(300, spec.width || 600), height = spec.height || 340;
  const pad = { top: 16, right: 14, bottom: 36, left: 54 };
  const pw = width - pad.left - pad.right, ph = height - pad.top - pad.bottom;
  const xs = spec.xs, ys = spec.ys, fh = spec.fitted;
  const xlo = Math.min(...xs), xhi = Math.max(...xs);
  const allY = [...ys, ...fh, spec.ybar];
  const ylo = Math.min(...allY), yhi = Math.max(...allY);
  const xp = (v) => pad.left + ((v - xlo) / ((xhi - xlo) || 1)) * pw;
  const yp = (v) => pad.top + (1 - (v - ylo) / ((yhi - ylo) || 1)) * ph;
  const ppu = ph / ((yhi - ylo) || 1);
  let sq = "";
  const mode = spec.squares || "none";
  if (mode !== "none" && spec.squaresAll) {
    for (let i = 0; i < xs.length; i++) {
      const [a, b] = mode === "sst" ? [ys[i], spec.ybar] : mode === "ssr" ? [fh[i], spec.ybar] : [ys[i], fh[i]];
      const side = Math.abs(a - b) * ppu;
      sq += `<rect class="sq sq-${mode}" x="${xp(xs[i]).toFixed(2)}" y="${yp(Math.max(a, b)).toFixed(2)}" width="${side.toFixed(2)}" height="${side.toFixed(2)}"/>`;
    }
  }
  const sx = step(xhi - xlo), sy = step(yhi - ylo);
  const dx = sx < 1 ? 2 : 1, dy = sy < 1 ? 2 : 1;
  const ticks = [];
  for (let v = Math.ceil(xlo / sx) * sx; v <= xhi + 1e-12; v += sx) {
    ticks.push(`<text class="tick" x="${xp(v).toFixed(1)}" y="${height - 18}" text-anchor="middle">${signed(v, dx).replace("+", "")}</text>`);
  }
  for (let v = Math.ceil(ylo / sy) * sy; v <= yhi + 1e-12; v += sy) {
    ticks.push(`<line class="grid" x1="${pad.left}" x2="${pad.left + pw}" y1="${yp(v).toFixed(1)}" y2="${yp(v).toFixed(1)}"/>` +
      `<text class="tick" x="${pad.left - 6}" y="${yp(v).toFixed(1)}" dy="0.32em" text-anchor="end">${signed(v, dy).replace("+", "")}</text>`);
  }
  const L = spec.line;
  const ly = (x) => L.a + L.b * x;
  const fit = `<line class="fit" x1="${xp(xlo).toFixed(2)}" y1="${yp(ly(xlo)).toFixed(2)}" x2="${xp(xhi).toFixed(2)}" y2="${yp(ly(xhi)).toFixed(2)}"/>`;
  const dates = spec.dates || [];
  const pts = xs.map((x, i) => `<circle class="pt" data-i="${i}" cx="${xp(x).toFixed(2)}" cy="${yp(ys[i]).toFixed(2)}" r="2.3"><title>${esc(dates[i] || "")}: x ${signed(x, 3)}, y ${signed(ys[i], 3)}</title></circle>`).join("");
  return `<svg class="fx-fit-svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(spec.aria || spec.yLabel)}">` +
    `<defs><clipPath id="${spec.id || "fx-fit"}-clip"><rect x="${pad.left}" y="${pad.top}" width="${pw}" height="${ph}"/></clipPath></defs>` +
    `${ticks.join("")}<g clip-path="url(#${spec.id || "fx-fit"}-clip)">${sq}` +
    `<line class="ybar" x1="${pad.left}" x2="${pad.left + pw}" y1="${yp(spec.ybar).toFixed(2)}" y2="${yp(spec.ybar).toFixed(2)}"/>${fit}${pts}</g>` +
    (spec.label ? `<text class="slope-label" x="${pad.left + pw - 6}" y="${pad.top + 14}" text-anchor="end">${esc(spec.label)}</text>` : "") +
    `<text class="axis-label" x="${pad.left + pw / 2}" y="${height - 2}" text-anchor="middle">${esc(spec.xLabel)}</text>` +
    `<text class="axis-label" transform="translate(12 ${pad.top + ph / 2}) rotate(-90)" text-anchor="middle">${esc(spec.yLabel)}</text></svg>`;
}

/** The SST = SSR + SSE bar (Lab 1's rg-bar) with the numbers; partial sums for the added-variable plot. */
export function sumsBar(sst, ssr, sse, partial = false) {
  if (!finite(sst) || sst <= 0) return "";
  const share = (ssr / sst) * 100;
  const p = partial ? " partial" : "";
  return `<div class="rg-bar" title="SST${p} = SSR${p} + SSE">` +
    `<span class="rg-ssr" style="width:${share.toFixed(3)}%">SSR${p} ${share.toFixed(1)}%</span>` +
    `<span class="rg-sse" style="width:${(100 - share).toFixed(3)}%">SSE ${(100 - share).toFixed(1)}%</span></div>` +
    `<p class="caption fx-prose">SST${p} (total) ${sst.toFixed(4)} = SSR${p} (regression, explained) ${ssr.toFixed(4)} + ` +
    `SSE (error, residual) ${sse.toFixed(4)} (%²).</p>`;
}

// ---- 151(1): the four blocks of the Regression model section ---------------------------------------------------------

const dN = (x, k) => (finite(x) ? (x < 0 && Number(fixed(x, k)) !== 0 ? MINUS : "") + fixed(x, k) : "—");
const d4 = (x) => dN(x, 4);
/** A coefficient as TeX in the fitted model: a negative one in parentheses, "(−0.1318)" (151(1)(b)'s example). */
const coefTex = (x) => (x < 0 && Number(fixed(x, 4)) !== 0 ? `(-${fixed(x, 4)})` : fixed(x, 4));

/** 151(1)(b): the fitted model with its residual, r_t = α̂ + β̂₁·F₁ₜ + … + e_t, the numbers with their Newey–West
 *  standard errors in parentheses underneath; `perLine` terms a line (1 at phone width). eₜ is always written. */
export function fittedModelTex(j, perLine = TERMS_PER_LINE) {
  if (!j || !finite(j.alpha)) return "";
  const under = (est, se) => `\\underset{(${fixed(se, 4)})}{${coefTex(est)}}`;
  const terms = (j.coefficients || []).map((c) => `+ ${under(c.beta, c.se_nw)}\\cdot ${texTerm(c.symbol).variable}`);
  terms.push("+ e_t");
  const head = `r_t = ${under(j.alpha, j.alpha_se_nw)}`;
  if (terms.length <= perLine + 1 && perLine >= TERMS_PER_LINE) return `${head} ${terms.join(" ")}`;
  const n = Math.max(1, perLine);
  const lines = [`r_t &= ${under(j.alpha, j.alpha_se_nw)}`];
  for (let i = 0; i < terms.length; i += n) lines.push(`&\\quad ${terms.slice(i, i + n).join(" ")}`);
  return `\\begin{aligned}${lines.join(" \\\\ ")}\\end{aligned}`;
}

/** The worked day's date: `wd` when it is one of the rows' dates (weekly: a week-end Friday), else the last date. */
export function workedDate(j, wd) {
  const dates = (j && j.points && j.points.dates) || [];
  if (!dates.length) return null;
  const weekly = j.settings && j.settings.freq === "weekly";
  const ok = (d) => dates.includes(d) && (!weekly || new Date(`${d}T12:00:00Z`).getUTCDay() === 5);
  return wd && ok(wd) ? wd : dates[dates.length - 1];
}

/** 151(1)(c): one date's numbers: r_D, α̂, each β̂_k × F_k,D, the subtotal r̂_D and e_D, plus the computed check
 *  r_D − (α̂ + Σ β̂·F_D) − e_D (0 to rounding). Every number from the API's answer. */
export function workedDay(j, wd) {
  const date = workedDate(j, wd);
  if (!date) return null;
  const p = j.points;
  const i = p.dates.indexOf(date);
  const terms = (j.coefficients || []).map((c) => ({ factor: c.factor, name: c.name, symbol: c.symbol, beta: c.beta,
    x: p.x[c.factor][i], product: c.beta * p.x[c.factor][i] }));
  const rhat = j.alpha + terms.reduce((a, t) => a + t.product, 0);
  const r = p.y[i];
  const e = r - rhat;
  return { date, index: i, r, alpha: j.alpha, terms, rhat, e, e_api: p.e[i], check: r - rhat - p.e[i] };
}

/** The worked day as TeX: r_D = α̂ + Σ β̂ₖ × Fₖ,D + e_D with every number, each part labelled. */
export const DAY_TERMS_PER_LINE = 3;                  // the worked day wraps after 3 factor terms a line

export function workedDayTex(w, inst, perLine = DAY_TERMS_PER_LINE) {
  if (!w) return "";
  const ub = (body, label) => `\\underbrace{${body}}_{${labelTex(label, perLine === 1 ? NARROW_LABEL_CHARS : 0)}}`;
  const parts = w.terms.map((t) => ub(`${coefTex(t.beta)} \\times ${coefTex(t.x)}`, `${t.name}: beta × its value that day`));
  const lhs = ub(d4(w.r).replace(MINUS, "-"), `${inst}'s return that day`);
  const tail = [...parts, ub(coefTex(w.e), "residual that day")].map((x) => `+ ${x}`);
  const head = ub(coefTex(w.alpha), "intercept");
  if (tail.length <= perLine + 1 && perLine > 1) return `${lhs} = ${head} ${tail.join(" ")}`;
  const n = Math.max(1, perLine);
  const lines = [`${lhs} &= ${head}`];
  for (let i = 0; i < tail.length; i += n) lines.push(`&\\quad ${tail.slice(i, i + n).join(" ")}`);
  return `\\begin{aligned}${lines.join(" \\\\[6pt] ")}\\end{aligned}`;
}

/** The worked day's subtotal and check lines (plain text, the numbers to 4 decimals). */
export function workedDayLines(w) {
  if (!w) return [];
  const sum = [d4(w.alpha), ...w.terms.map((t) => d4(t.product))].join(" + ").replace(/\+ −/g, "− ");
  return [`Fitted value that day, r̂ = α̂ + Σ β̂ × factor: ${sum} = ${d4(w.rhat)}%`,
    `Check: r − r̂ = ${d4(w.r)} − ${d4(w.rhat).replace(MINUS, "(−") + (w.rhat < 0 && Number(fixed(w.rhat, 4)) !== 0 ? ")" : "")} = ${d4(w.e)}% = e (the residual); ` +
      `computed difference ${Math.abs(w.check) < 1e-12 ? "below 10⁻¹²" : w.check.toExponential(2)}`];
}

const mean = (a) => a.reduce((s, x) => s + x, 0) / a.length;
const sdev = (a) => { const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); };

/** 151(1)(d): the symbol key, one row per symbol, every cell filled: [symbol (TeX), meaning, unit, value]. */
export function symbolKeyRows(j, method) {
  if (!j || !Array.isArray(j.coefficients)) return [];
  const byKey = Object.fromEntries((method || []).map((m) => [m.key, m]));
  const p = j.points || {};
  const y = p.y || [], yhat = p.yhat || [];
  const rows = [["r_t", `${j.key}'s return`, `% per period (${(j.target && j.target.excess) || "excess return"})`,
    y.length ? `mean ${d4(mean(y))}, s.d. ${fixed(sdev(y), 4)}` : "—"]];
  for (const c of j.coefficients) {
    const m = byKey[c.factor.replace(/_lag1$/, "")] || {};
    rows.push([texTerm(c.symbol).variable, c.name, `${m.unit_words || c.unit}; ${m.series || "—"}`,
      `mean ${d4(c.factor_mean)}, s.d. ${fixed(c.factor_sd, 4)}`]);
  }
  rows.push(["\\hat{\\alpha}", "intercept", "% per period",
    `${d4(j.alpha)} (s.e. ${fixed(j.alpha_se_nw, 4)}, t ${dN(j.alpha_t, 2)}); per period ${d4(j.alpha)}% = ${dN(j.alpha_annual, 2)}% a year (×${j.periods_per_year})`]);
  for (const c of j.coefficients) {
    rows.push([texTerm(c.symbol).betaHat, `beta on ${c.name}`, c.unit,
      `${d4(c.beta)} (s.e. ${fixed(c.se_nw, 4)}, t ${dN(c.t, 2)}); per 1 s.d. of the factor ${dN(c.std_beta, 3)}`]);
  }
  rows.push(["\\hat{r}_t", "fitted value", "% per period",
    yhat.length ? `mean ${d4(mean(yhat))} (equals the mean of \\(r_t\\) by construction: the model has an intercept)` : "—"]);
  rows.push(["e_t = r_t - \\hat{r}_t", "residual", "% per period", `mean 0 (by construction), s.d. \\(s_e\\) ${fixed(j.resid_sd, 4)}`]);
  return rows;
}
