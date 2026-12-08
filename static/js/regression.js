// Regression lab (Milestone 5a, spec Sections 6 and 8C). Rendering only: every number comes from
// the Python endpoint /api/returns/series/{slug}/regression (statsmodels). After a cell edit the page
// POSTs the edited returns and re-renders (Milestone 5 decision 6).

import { yBounds } from "./chart_controls.js";
import { plotClip, chevronsFor } from "./bounds_svg.js";
import { escapeHtml } from "./format.js";
import { formulaBlock } from "./math.js";
import { fittedTex, fittedWhere, MEAN_TEX, meanWhere, tableRows } from "./decomposition.js";
import { stabilityHtml, STABILITY_METHOD } from "./stability.js";
import { modelButtons, trendUnavailable, aqrUnavailable, aqrNote, etfNote, trendCorrHtml, TREND_ID, AQR_ID } from "./trend_lab1.js";
import { rollOptions, rollTitle } from "./fund_roll.js";
import { togglesHtml } from "./factor_toggles.js";
import { decorateFactorSet, decorateTickers } from "./hovercard.js";

const MINUS = "−";

function num(x, d = 3) {
  if (x === null || x === undefined || !Number.isFinite(x)) return "n/a";
  const t = Math.abs(x).toFixed(d);
  return x < 0 && Number(t) !== 0 ? MINUS + t : t;
}

function pctText(x, d = 2) {
  return x === null || x === undefined || !Number.isFinite(x) ? "n/a" : `${num(x * 100, d)}%`;
}

function ci(pair, scale, d) {
  return `[${num(pair[0] * scale, d)}, ${num(pair[1] * scale, d)}]`;
}

function ciCell(pair, scale, d, crosses) {
  return `<td class="${crosses ? "cz" : ""}" data-card-head="95% confidence interval" data-card-body="${crosses ? "The 95% interval crosses zero." : "The 95% interval excludes zero."}">${ci(pair, scale, d)}${crosses ? '<span class="cz-mark">0</span>' : ""}</td>`;
}

/** A text as a sentence: one full stop at its end (187: the ETF note already ends with one). */
function endStop(t) {
  const s = String(t || "");
  return s.endsWith(".") ? s : `${s}.`;
}

function digitsFor(units) {
  return units === "% per %" ? 3 : units === "per unit of x²" ? 3 : 4;
}

// ---------------------------------------------------------------------------
// Controls
// ---------------------------------------------------------------------------

export function renderControls(root, catalog, ui, view, models = null, industry = null) {
  root.querySelector("#rg-model").innerHTML = modelButtons(catalog, ui, view);  // 156(2), 158(2): the Trend presets
  // 192(8): AQR's monthly-only sentence under the AQR model only (its not-imported sentence stays shown everywhere)
  const off = [trendUnavailable(catalog), aqrNote(catalog, ui, view), etfNote(catalog, ui, view)].filter(Boolean);   // 156(6), 158(2), 186(3), 193(0)
  const note = root.querySelector("#rg-trend-note");
  if (note) { note.hidden = !off.length; note.innerHTML = off.map((t) => `<span>${escapeHtml(t)}</span>`).join("<br>"); }
  const dimsonWrap = root.querySelector("#rg-dimson-wrap");
  dimsonWrap.hidden = view !== "daily";
  root.querySelector("#rg-dimson").checked = ui.dimson;
  const etfBox = root.querySelector("#rg-etf");                         // 186(3): the ETF preset's optional tick
  if (etfBox) {
    const e = catalog.find((f) => f.id === "etf_presets");
    etfBox.hidden = ui.model !== "etf" || !e;
    // 192(1): the preset's factors are toggles now (#rg-toggles); this box keeps only the optional semiconductors tick
    if (e) etfBox.innerHTML = e.factors.filter((f) => f.optional).map((f) =>
      `<label class="check" data-card-factor="${escapeHtml(f.id)}"><input type="checkbox" data-etf="${f.id}" ${ui.etfSemis ? "checked" : ""}> Add ${escapeHtml(f.name)}</label>`).join("");
  }
  const tg = root.querySelector("#rg-toggles");                       // 192(1): the chosen model's factors as toggles
  if (tg) {
    const html = models ? togglesHtml(models, ui, industry) : "";
    tg.hidden = !html;
    tg.innerHTML = html;
    decorateTickers(tg);                                            // 193(3): ticker cards inside the factor cards
  }
  const box = root.querySelector("#rg-factors");
  box.hidden = ui.model !== "macro";
  box.innerHTML = catalog.filter((f) => f.kind !== "presets").map((f) => {      // 164: presets are not tick boxes
    const aqrOff = f.id === AQR_ID ? aqrUnavailable(catalog, view) : "";
    const dis = (f.id === TREND_ID && f.available === false) || Boolean(aqrOff);
    const title = dis ? (aqrOff || f.unavailable) : `${f.description} (${f.first_date} to ${f.last_date})`;
    const card = dis ? `data-card-head="${escapeHtml(f.name)}" data-card-body="${escapeHtml(title)}"`
      : `data-card-factor="${escapeHtml(f.id)}"`;
    return `<label class="check${dis ? " disabled" : ""}" ${card}>
      <input type="checkbox" data-factor="${f.id}" ${ui.factors.includes(f.id) && !dis ? "checked" : ""}${dis ? " disabled" : ""}> ${escapeHtml(f.name)}
      <span class="rg-unit">${escapeHtml(f.units)}</span></label>`;
  }).join("");
}

// ---------------------------------------------------------------------------
// Results
// ---------------------------------------------------------------------------

function summaryHtml(res) {
  const d = res.dropped;
  const parts = [];
  if (d.factor_history) parts.push(`${d.factor_history} missing factor history`);
  if (d.trend_no_row) parts.push(`${d.trend_no_row} with no TSMOM row`);
  if (d.aqr_after_last) parts.push(`${d.aqr_after_last} after AQR's last month`);
  if (d.ff_after_last) parts.push(`${d.ff_after_last} after French's last ${res.view === "daily" ? "day" : "month"}`);
  if (d.fred_gap) parts.push(`${d.fred_gap} FRED gap rule`);
  if (d.dimson_first_row) parts.push(`${d.dimson_first_row} first row (no lag)`);
  return `<span class="n">N = ${res.n}</span> of ${res.n_window} ${res.view === "daily" ? "daily" : "monthly"} rows` +
    (parts.length ? ` (dropped: ${parts.join(", ")})` : "") +
    ` · k = ${res.k} factor ${res.k === 1 ? "column" : "columns"} · T − k − 1 = ${res.dof} degrees of freedom · Newey-West lags L = ${res.nw_lags}` +
    (res.edited ? ' · <span class="edited-badge">Edited</span> returns as edited on this page' : "");
}

function tableHtml(res) {
  const head = `<thead><tr>
      <th>Term</th><th>Units</th><th>Estimate</th><th data-card-head="Std. β" data-card-body="Fund return per one-standard-deviation factor move">Std. β</th>
      <th>SE (OLS)</th><th>SE (NW)</th><th>t (OLS)</th><th>t (NW)</th><th>95% CI (OLS)</th><th>95% CI (NW)</th><th>VIF</th>
    </tr></thead>`;
  const a = res.alpha_annual;
  const alphaRow = `<tr class="alpha">
      <td><span class="sym">α̂</span> annualized (× ${res.periods_per_year})</td><td>% per year</td><td>${num(a.estimate * 100, 2)}</td><td></td>
      <td>${num(a.se_ols * 100, 2)}</td><td>${num(a.se_nw * 100, 2)}</td><td>${num(a.t_ols, 2)}</td><td>${num(a.t_nw, 2)}</td>
      ${ciCell(a.ci_ols, 100, 2, a.crosses_zero_ols)}${ciCell(a.ci_nw, 100, 2, a.crosses_zero_nw)}<td></td></tr>`;
  const rows = res.coefficients.map((c) => {
    const s = c.display_scale;
    const d = digitsFor(c.units);
    return `<tr class="${c.lag ? "lag" : ""}">
      <td><span class="sym">β̂</span> <span data-card-factor="${escapeHtml(c.factor || "")}" tabindex="0">${escapeHtml(c.name)}</span></td><td>${escapeHtml(c.units)}</td><td>${num(c.estimate * s, d)}</td>
      <td data-card-head="Std. β" data-card-body="β̂ × the factor's standard deviation: the fund's return for a one-standard-deviation factor move">${pctText(c.std_beta, 3)}</td>
      <td>${num(c.se_ols * s, d)}</td><td>${num(c.se_nw * s, d)}</td><td>${num(c.t_ols, 2)}</td><td>${num(c.t_nw, 2)}</td>
      ${ciCell(c.ci_ols, s, d, c.crosses_zero_ols)}${ciCell(c.ci_nw, s, d, c.crosses_zero_nw)}
      <td class="${c.vif_flag ? "vif-flag" : ""}"${c.vif_flag ? ' data-card-head="VIF above 5" data-card-body="This factor overlaps strongly with the others."' : ""}>${num(c.vif, 2)}</td></tr>`;
  }).join("");
  return head + `<tbody>${alphaRow}${rows}</tbody>`;
}

/** Decision 172(2): the fitted equation with its numbers, then the decomposition of the mean excess return. */
function decompositionHtml(res) {
  const dec = res.decomposition;
  if (!dec) return "";
  const head = `<thead><tr><th>Term</th><th>Coefficient</th><th>Mean of the column, x̄</th>
    <th>Contribution, % per period</th><th>×${dec.periods_per_year}: % per year, ${escapeHtml(dec.annual_header)}</th>
    <th>Share of ȳ${dec.shares_note ? ` <span class="note">(${escapeHtml(dec.shares_note)})</span>` : ""}</th></tr></thead>`;
  const body = tableRows(dec).map((r) => `<tr class="${r.cls}">${r.cells.map((c, i) =>
    `<td class="${i === 0 ? "" : "num"}${r.cls === "sub" ? " sub" : ""}">${escapeHtml(c)}</td>`).join("")}</tr>`).join("");
  return `<h3 class="rg-h3">The fitted equation</h3>
    ${formulaBlock({ tex: fittedTex(dec, dec.alpha.estimate * 100), where: fittedWhere(dec, res) })}
    <p class="caption rg-factor-set">${escapeHtml(res.factor_set || "")}</p>
    ${res.model_note ? `<p class="note rg-model-note">${escapeHtml(res.model_note)}</p>` : ""}
    <h3 class="rg-h3">Where the mean excess return comes from</h3>
    ${formulaBlock({ tex: MEAN_TEX, where: meanWhere(dec) })}
    <div class="matrix-scroll"><table class="rg-table small rg-decomp">${head}<tbody>${body}</tbody></table></div>
    <p class="caption">${escapeHtml(dec.residual_sentence)} Annualised ×${dec.periods_per_year}, arithmetic, not compound.</p>
    <p class="caption rg-factor-set">${escapeHtml(res.factor_set || "")}</p>`;
}

function dimsonHtml(res) {
  if (!res.dimson_sums.length) return "";
  const rows = res.dimson_sums.map((x) => {
    const d = digitsFor(x.units);
    return `<tr><td>${escapeHtml(x.name)}</td><td>${escapeHtml(x.units)}</td><td>${num(x.estimate * x.display_scale, d)}</td>
      <td>${num(x.se_ols * x.display_scale, d)}</td><td>${num(x.se_nw * x.display_scale, d)}</td><td>${num(x.t_nw, 2)}</td>
      ${ciCell(x.ci_nw, x.display_scale, d, x.crosses_zero_nw)}</tr>`;
  }).join("");
  return `<h3 class="rg-h3">Dimson summed betas (same day + 1 day lag)</h3>
    <div class="matrix-scroll"><table class="rg-table small"><thead><tr><th>Factor</th><th>Units</th><th>b₀ + b₁</th>
    <th>SE (OLS)</th><th>SE (NW)</th><th>t (NW)</th><th>95% CI (NW)</th></tr></thead><tbody>${rows}</tbody></table></div>
    <p class="caption">SE of the sum = √(Var b₀ + Var b₁ + 2 Cov(b₀, b₁)), from each covariance matrix.</p>`;
}

function fitHtml(res) {
  const ssrPct = (res.ssr / res.sst) * 100;
  return `<h3 class="rg-h3">Fit</h3>
    <dl class="dist-stats">
      <div><dt>R² = SSR / SST</dt><dd>${num(res.r2, 3)}</dd></div>
      <div><dt>Adjusted R²</dt><dd>${num(res.adj_r2, 3)}</dd></div>
      <div><dt>SST = Σ(y − ȳ)² (total)</dt><dd>${num(res.sst * 1e4, 4)} %²</dd></div>
      <div><dt>SSR = Σ(ŷ − ȳ)² (regression, explained)</dt><dd>${num(res.ssr * 1e4, 4)} %²</dd></div>
      <div><dt>SSE = Σe² (error, residual)</dt><dd>${num(res.sse * 1e4, 4)} %²</dd></div>
    </dl>
    <div class="rg-bar" data-card-head="Sums of squares" data-card-body="SST = SSR + SSE">
      <span class="rg-ssr" style="width:${ssrPct.toFixed(3)}%">SSR ${ssrPct.toFixed(1)}%</span>
      <span class="rg-sse" style="width:${(100 - ssrPct).toFixed(3)}%">SSE ${(100 - ssrPct).toFixed(1)}%</span>
    </div>
    <p class="caption">SST = SSR + SSE: ${num(res.sst * 1e4, 4)} = ${num(res.ssr * 1e4, 4)} + ${num(res.sse * 1e4, 4)} (%²).
    Some textbooks use "SSR" for the residual sum; here SSR is always the explained part.
    This Fit is the full model's and stays the same whichever regressor the added-variable plot shows.</p>
    ${res.stability ? `<div id="rg-stability">${stabilityHtml(res.stability, res.influence, 3)}</div>` : ""}`;
}

function methodologyHtml(res) {
  const m = res.methodology;
  const factors = m.factors.map((f) => `<li><strong>${escapeHtml(f.name)}</strong> (${escapeHtml(f.units)}):
      ${escapeHtml(f.construction)}. <span class="muted">Source: ${escapeHtml(f.source)}; history ${escapeHtml(f.history)}.</span></li>`).join("");
  return `<dl class="rg-method">
      <div><dt>Sample</dt><dd>${escapeHtml(m.sample.text)}.</dd></div>
      <div><dt>Fund (y)</dt><dd>${escapeHtml(m.dependent.name)}: ${escapeHtml(m.dependent.construction)}.
        <span class="muted">Source: ${escapeHtml(m.dependent.source)} (provenance: ${escapeHtml(m.dependent.provenance)}).</span></dd></div>
      <div><dt>Risk-free rate</dt><dd>${escapeHtml(m.risk_free)}.</dd></div>
      <div><dt>Factors (x)</dt><dd><ul>${factors}</ul></dd></div>
      <div><dt>Alignment</dt><dd>${escapeHtml(m.alignment)}.</dd></div>
      <div><dt>Dropped rows</dt><dd>${escapeHtml(m.drops)}.</dd></div>
      <div><dt>Estimation</dt><dd>${escapeHtml(m.estimation)}.</dd></div>
      <div><dt>Dimson</dt><dd>${escapeHtml(m.dimson)}.</dd></div>
      <div><dt>Model</dt><dd>${escapeHtml(endStop(m.model))}</dd></div>
      ${m.trend ? `<div><dt>Trend factor</dt><dd>${escapeHtml(m.trend)}.</dd></div>` : ""}
      ${m.aqr ? `<div><dt>AQR TSMOM</dt><dd>${escapeHtml(m.aqr)}.</dd></div>` : ""}
      ${m.ff ? `<div><dt>Fama–French</dt><dd>${escapeHtml(m.ff)}.</dd></div>` : ""}
      <div><dt>Added-variable plot</dt><dd>${escapeHtml(m.added_variable)}.</dd></div>
      <div><dt>Rolling beta</dt><dd>${escapeHtml(endStop(m.rolling))}</dd></div>
      <div><dt>Diagnostics</dt><dd>${escapeHtml(m.diagnostics)}.</dd></div>
      ${res.stability ? `<div><dt>Stability</dt><dd>${escapeHtml(STABILITY_METHOD)}</dd></div>` : ""}
    </dl>`;
}

export function renderResults(root, res) {
  root.querySelector("#rg-summary").innerHTML = summaryHtml(res);
  const w = root.querySelector("#rg-warnings");
  w.innerHTML = res.warnings.map((x) => `<p>${escapeHtml(x)}</p>`).join("");
  w.hidden = !res.warnings.length;
  const own = root.querySelector("#rg-own-note");                      // 163(2): the series itself, left out
  if (own) { own.textContent = res.own_note || ""; own.hidden = !res.own_note; }
  const fset = root.querySelector("#rg-factor-set");                   // 186(3.6): the factor set, named
  if (fset) fset.textContent = res.factor_set || "";
  root.querySelector("#rg-table").innerHTML = tableHtml(res);
  decorateTickers(root.querySelector("#rg-table"));                   // 193(3)
  root.querySelector("#rg-dimson-sums").innerHTML = dimsonHtml(res);
  const dec = root.querySelector("#rg-decomp");                       // 172(2)
  if (dec) dec.innerHTML = decompositionHtml(res);
  const corr = root.querySelector("#rg-trend-corr");
  if (corr) corr.innerHTML = trendCorrHtml(res) + trendCorrHtml(res, "aqr_correlations");   // 156(5), 158(2)
  root.querySelector("#rg-fit").innerHTML = fitHtml(res);
  root.querySelector("#rg-method").innerHTML = methodologyHtml(res);
  const timing = root.querySelector("#rg-timing");
  timing.hidden = !res.timing;
  timing.innerHTML = res.timing ? timingHtml(res) : "";
  root.querySelector("#rg-diag").innerHTML = diagnosticsHtml(res.diagnostics);
  root.querySelectorAll(".rg-factor-set").forEach((el) => decorateFactorSet(el, res.factors));   // 193(1): factor and ticker cards
}

function timingHtml(res) {
  const tm = res.timing;
  let body = "";
  if (tm.kind === "hm") {
    const d = tm.down_beta, u = tm.up_beta;
    const summed = d.terms.length > 1;
    const downLabel = summed ? "b₀ + b₁" : "β̂";
    const upLabel = summed ? "b₀ + b₁ + γ̂" : "β̂ + γ̂";
    const row = (label, x) => `<div><dt>${label}</dt><dd>${num(x.estimate, 3)} <span class="muted">SE ${num(x.se_ols, 3)} | ${num(x.se_nw, 3)} (OLS | NW); 95% CI (NW) ${ci(x.ci_nw, 1, 3)}</span>${x.crosses_zero_nw ? '<span class="cz-mark">0</span>' : ""}</dd></div>`;
    body = `<p class="caption">Basis: ${escapeHtml(tm.basis)}.</p>
      <dl class="dist-stats rg-wide">
        ${row(`Down-market beta ${downLabel} (x ≤ 0)`, d)}
        ${row(`Up-market beta ${upLabel} (x > 0)`, u)}
      </dl>
      <p class="caption">Each SE is √(a′Σa) with a the 0/1 vector selecting the terms summed: every variance and every pairwise covariance from the full covariance matrix (OLS and Newey-West). Units: % per %.</p>`;
  } else {
    const rows = tm.contributions.map((c) => `<div><dt>γ̂ x² at x = ${c.at} (${pctText(c.x, 2)})</dt>
        <dd>${pctText(c.estimate, 3)} <span class="muted">95% CI (NW) [${pctText(c.ci_nw[0], 3)}, ${pctText(c.ci_nw[1], 3)}]</span>${c.crosses_zero_nw ? '<span class="cz-mark">0</span>' : ""}</dd></div>`).join("");
    body = `<dl class="dist-stats">
        <div><dt>γ̂ (per unit of x², x in decimals)</dt><dd>${num(tm.gamma, 3)}</dd></div>
        <div><dt>s<sub>x</sub> (SPY excess, per period)</dt><dd>${pctText(tm.s_x, 3)}</dd></div>${rows}
      </dl>
      <p class="caption">The curvature term's contribution to the fund's excess return when the market's excess return is one or two standard deviations from zero: γ̂·(s<sub>x</sub>)² and γ̂·(2 s<sub>x</sub>)².</p>`;
  }
  return `<h3 class="rg-h3">Market timing (${tm.kind === "hm" ? "Henriksson-Merton" : "Treynor-Mazuy"})</h3>${body}
    <p class="rg-interpret"><strong>Interpretation, not a finding.</strong> ${escapeHtml(tm.note.replace(/ This is an interpretation of the coefficient, not a finding\.$/, ""))}</p>`;
}

function diagnosticsHtml(d) {
  if (!d) return "";
  const bars = d.autocorrelations.map((v, i) => {
    const h = Math.min(1, Math.abs(v) / 0.3) * 28;
    return `<span class="rg-acf" data-card-head="Lag ${i + 1}" data-card-body="Residual autocorrelation ${num(v, 3)}"><span class="rg-acf-bar ${v < 0 ? "neg" : ""}" style="height:${h.toFixed(1)}px"></span><span class="rg-acf-lag">${i + 1}</span></span>`;
  }).join("");
  const lb = d.ljung_box, jb = d.jarque_bera;
  return `<h3 class="rg-h3">Residual diagnostics</h3>
    <dl class="dist-stats">
      <div><dt>Ljung-Box Q (lag ${lb.lag})</dt><dd>${num(lb.stat, 2)} <span class="muted">p = ${num(lb.p_value, 3)}</span></dd></div>
      <div><dt>Residual autocorrelation, lags 1–5</dt><dd class="rg-acf-row">${bars}</dd></div>
      <div><dt>Jarque-Bera</dt><dd>${num(jb.stat, 2)} <span class="muted">p = ${num(jb.p_value, 3)}</span></dd></div>
      <div><dt>Residual skewness / excess kurtosis (G1 / G2)</dt><dd>${num(d.skewness, 2)} / ${num(d.excess_kurtosis, 2)}</dd></div>
    </dl>
    <p class="caption">${escapeHtml(d.notes.ljung_box)} ${escapeHtml(d.notes.jarque_bera)}</p>`;
}

// ---------------------------------------------------------------------------
// Added-variable plot and rolling beta (Milestone 5b)
// ---------------------------------------------------------------------------

function niceStep(span) {
  const raw = span / 5;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const n = raw / mag;
  return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag;
}

export function renderAddedVariable(root, res, ui) {
  const wrap = root.querySelector("#rg-av-wrap");
  const av = res.added_variable;
  wrap.hidden = !av;
  if (!av) return;
  const sq = ui.avSquares || "none";
  const sel = root.querySelector("#rg-av");
  sel.innerHTML = av.columns.map((c) => `<option value="${escapeHtml(c.column)}" ${c.column === av.column ? "selected" : ""}>${escapeHtml(c.name)}</option>`).join("");
  ui.av = av.column;
  const svg = root.querySelector("#rg-av-plot");
  const width = Math.max(320, svg.clientWidth || 800);
  const height = 320;
  const pad = { top: 14, right: 14, bottom: 34, left: 56 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const xs = av.x, ys = av.y.map((v) => v * 100);
  const avb = yBounds("fund-av");        // decision 92(5)
  const xlo = Math.min(...xs), xhi = Math.max(...xs);
  const ylo = avb ? avb.min : Math.min(...ys), yhi = avb ? avb.max : Math.max(...ys);
  const xp = (v) => pad.left + ((v - xlo) / (xhi - xlo || 1)) * plotW;
  const yp = (v) => pad.top + (1 - (v - ylo) / (yhi - ylo || 1)) * plotH;
  const line = (x) => av.slope * x * 100;
  // Error squares (decision 18, A4): SST from 0 (e_y has mean 0), SSR to the line, SSE as residuals;
  // all points when N ≤ 300, otherwise the chosen month only (decision 9).
  const months = [...new Set((av.dates || []).map((d) => d.slice(0, 7)))];
  const monthSel = root.querySelector("#rg-av-month");
  monthSel.hidden = av.squares_all || sq === "none" || !months.length;
  if (!av.squares_all && months.length) {
    if (!ui.avMonth || !months.includes(ui.avMonth)) ui.avMonth = months[months.length - 1];
    monthSel.innerHTML = months.map((m) => `<option value="${m}" ${m === ui.avMonth ? "selected" : ""}>${m}</option>`).join("");
  }
  const withSquare = (i) => av.squares_all || (av.dates[i] || "").slice(0, 7) === ui.avMonth;
  const ppu = plotH / ((yhi - ylo) || 1);
  let squares = "";
  if (sq !== "none") {
    for (let i = 0; i < xs.length; i++) {
      if (!withSquare(i)) continue;
      const fitted = line(xs[i]);
      const [a, b] = sq === "sst" ? [ys[i], 0] : sq === "ssr" ? [fitted, 0] : [ys[i], fitted];
      const side = Math.abs(a - b) * ppu;
      squares += `<rect class="sq sq-${sq}" x="${xp(xs[i]).toFixed(2)}" y="${yp(Math.max(a, b)).toFixed(2)}" width="${side.toFixed(2)}" height="${side.toFixed(2)}"/>`;
    }
  }
  const pts = xs.map((x, i) => `<circle class="pt${sq !== "none" && !withSquare(i) ? " dim" : ""}" cx="${xp(x).toFixed(2)}" cy="${yp(ys[i]).toFixed(2)}" r="2.2"/>`).join("");
  const sx = niceStep(xhi - xlo), sy = niceStep(yhi - ylo);
  const ticks = [];
  for (let v = Math.ceil(xlo / sx) * sx; v <= xhi; v += sx) ticks.push(`<text class="tick" x="${xp(v).toFixed(1)}" y="${height - 14}" text-anchor="middle">${num(v * av.display_scale * (av.display_scale === 1 ? 100 : 0.01), 2)}${av.display_scale === 1 ? "%" : ""}</text>`);
  for (let v = Math.ceil(ylo / sy) * sy; v <= yhi; v += sy) ticks.push(`<line class="grid" x1="${pad.left}" x2="${pad.left + plotW}" y1="${yp(v).toFixed(1)}" y2="${yp(v).toFixed(1)}"/><text class="tick" x="${pad.left - 6}" y="${yp(v).toFixed(1)}" dy="0.32em" text-anchor="end">${num(v, sy < 1 ? 2 : 1)}%</text>`);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const scale = av.display_scale;
  const avClip = plotClip(pad, plotW, plotH, avb);
  const avChev = chevronsFor(xs.map(xp), ys, avb, pad.top, pad.top + plotH, "#844C4C");
  svg.innerHTML = `${avClip.defs}${ticks.join("")}<g${avClip.attr}>${squares}
    <line class="ybar" x1="${pad.left}" x2="${pad.left + plotW}" y1="${yp(0).toFixed(2)}" y2="${yp(0).toFixed(2)}"/>${pts}
    <line class="fit" x1="${xp(xlo).toFixed(2)}" y1="${yp(line(xlo)).toFixed(2)}" x2="${xp(xhi).toFixed(2)}" y2="${yp(line(xhi)).toFixed(2)}"/></g>${avChev}
    <text class="slope-label" x="${pad.left + plotW - 6}" y="${pad.top + 14}" text-anchor="end">slope = β̂ = ${num(av.slope * scale, 4)}</text>
    <text class="axis-label" x="${pad.left + plotW / 2}" y="${height - 1}" text-anchor="middle">${escapeHtml(av.name)}, not explained by the other regressors</text>
    <text class="axis-label" transform="translate(12 ${pad.top + plotH / 2}) rotate(-90)" text-anchor="middle">Fund excess return, not explained by them</text>`;
  for (const b of root.querySelectorAll("#rg-av-squares button")) b.setAttribute("aria-pressed", String(b.dataset.squares === sq));
  const pct = (v) => `${num(v * 1e4, 4)} %²`;
  const share = av.ssr_partial / av.sst_partial * 100;
  root.querySelector("#rg-av-fit").innerHTML = `<dl class="dist-stats">
      <div><dt>SST partial = Σe<sub>y</sub>² (left unexplained by the others)</dt><dd>${pct(av.sst_partial)}</dd></div>
      <div><dt>SSR partial = β̂² Σe<sub>x</sub>² (what ${escapeHtml(av.name)} alone adds)</dt><dd>${pct(av.ssr_partial)}</dd></div>
      <div><dt>SSE = Σ(e<sub>y</sub> − β̂e<sub>x</sub>)² (= the full model's SSE)</dt><dd>${pct(av.sse)}</dd></div>
      <div><dt>Partial R² = SSR partial / SST partial</dt><dd>${num(av.partial_r2, 4)}</dd></div>
    </dl>
    <div class="rg-bar" data-card-head="Partial sums of squares" data-card-body="SST partial = SSR partial + SSE">
      <span class="rg-ssr" style="width:${share.toFixed(3)}%">SSR partial ${share.toFixed(1)}%</span>
      <span class="rg-sse" style="width:${(100 - share).toFixed(3)}%">SSE ${(100 - share).toFixed(1)}%</span>
    </div>
    <p class="caption">Partial sums for ${escapeHtml(av.name)} only. They change with the regressor picked; the full model's Fit above does not.</p>`;
  root.querySelector("#rg-av-note").textContent =
    `Added-variable plot: the part of the fund return not explained by the other factors, against the part of ${av.name} not explained by them. ` +
    `Its slope is ${av.name}'s β̂ in the full model: ${num(av.slope * scale, 4)} here, ${num(av.beta_full * scale, 4)} in the table` +
    ` (Frisch-Waugh-Lovell). Its residual sum of squares equals the full model's SSE.` +
    (sq === "none" ? "" : ` Squares: ${sq === "sst" ? "each e_y² measured from 0 (e_y has mean 0)" : sq === "ssr" ? "each fitted value's square from 0" : "each residual's square"}, at the y-axis scale` +
      (av.squares_all ? "." : `; drawn for ${ui.avMonth} only (more than 300 points).`));
}

export function renderRolling(root, res) {
  const wrap = root.querySelector("#rg-rolling-wrap");
  const ro = res.rolling;
  wrap.hidden = !ro;
  if (!ro) return;
  root.querySelector("#rg-rolling-title").textContent = rollTitle(res);     // 186(3.6), (4)
  const rw = root.querySelector("#rg-roll-wrap");                          // 186(4): the window menu, daily views only
  if (rw) {
    rw.hidden = !(ro.roll_choices && ro.roll_choices.length);
    if (!rw.hidden) {
      const sel = root.querySelector("#rg-roll");
      const o = rollOptions(ro);
      sel.innerHTML = o.options.map((x) => `<option value="${x.value}"${x.selected ? " selected" : ""}>${escapeHtml(x.label)}</option>`).join("");
      root.querySelector("#rg-roll-custom-wrap").hidden = !o.custom;
      if (o.custom) root.querySelector("#rg-roll-custom").value = String(ro.window);
    }
  }
  const caution = root.querySelector("#rg-roll-caution");
  if (caution) { caution.textContent = ro.caution || ""; caution.hidden = !ro.caution; }
  const svg = root.querySelector("#rg-rolling");
  const note = root.querySelector("#rg-rolling-note");
  if (!ro.beta.length) {
    svg.innerHTML = "";
    note.textContent = ro.refused || `Not enough usable rows for a ${ro.window}-row window.`;   // 186(4.3)
    return;
  }
  const s = ro.display_scale;
  const width = Math.max(320, svg.clientWidth || 800);
  const height = 240;
  const pad = { top: 12, right: 14, bottom: 28, left: 56 };
  const plotW = width - pad.left - pad.right, plotH = height - pad.top - pad.bottom;
  const toMs = (iso) => { const [y, m, d] = iso.split("-").map(Number); return Date.UTC(y, m - 1, d); };
  const ts = ro.dates.map(toMs);
  const rb = yBounds("fund-rolling");     // decision 92(5)
  const lo = rb ? rb.min : Math.min(...ro.band.map((b) => b[0]), ro.full_sample) * s;
  const hi = rb ? rb.max : Math.max(...ro.band.map((b) => b[1]), ro.full_sample) * s;
  const xp = (t) => pad.left + ((t - ts[0]) / ((ts[ts.length - 1] - ts[0]) || 1)) * plotW;
  const yp = (v) => pad.top + (1 - (v - lo) / ((hi - lo) || 1)) * plotH;
  let band = "";
  for (let i = 0; i < ts.length; i++) band += `${i ? "L" : "M"}${xp(ts[i]).toFixed(2)},${yp(ro.band[i][1] * s).toFixed(2)}`;
  for (let i = ts.length - 1; i >= 0; i--) band += `L${xp(ts[i]).toFixed(2)},${yp(ro.band[i][0] * s).toFixed(2)}`;
  let line = "";
  for (let i = 0; i < ts.length; i++) line += `${i ? "L" : "M"}${xp(ts[i]).toFixed(2)},${yp(ro.beta[i] * s).toFixed(2)}`;
  const sy = niceStep(hi - lo);
  const ticks = [];
  for (let v = Math.ceil(lo / sy) * sy; v <= hi; v += sy) ticks.push(`<line class="grid" x1="${pad.left}" x2="${pad.left + plotW}" y1="${yp(v).toFixed(1)}" y2="${yp(v).toFixed(1)}"/><text class="tick" x="${pad.left - 6}" y="${yp(v).toFixed(1)}" dy="0.32em" text-anchor="end">${num(v, sy < 0.1 ? 3 : 2)}</text>`);
  const y0 = new Date(ts[0]).getUTCFullYear(), y1 = new Date(ts[ts.length - 1]).getUTCFullYear();
  if (y1 > y0) {
    const every = Math.max(1, Math.ceil((y1 - y0) / Math.max(3, Math.floor(plotW / 70))));
    for (let y = y0 + 1; y <= y1; y += every) ticks.push(`<text class="tick" x="${xp(Date.UTC(y, 0, 1)).toFixed(1)}" y="${height - 8}" text-anchor="middle">${y}</text>`);
  }
  ticks.push(`<text class="tick" x="${pad.left}" y="${height - 8}" text-anchor="start">${ro.dates[0]}</text>`);
  ticks.push(`<text class="tick" x="${pad.left + plotW}" y="${height - 8}" text-anchor="end">${ro.dates[ro.dates.length - 1]}</text>`);
  const ref = yp(ro.full_sample * s).toFixed(2);
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const rc = plotClip(pad, plotW, plotH, rb);
  const rChev = chevronsFor(ts.map(xp), ro.beta.map((b) => b * s), rb, pad.top, pad.top + plotH, "#844C4C");
  svg.innerHTML = `${rc.defs}${ticks.join("")}<g${rc.attr}><path class="band" d="${band}Z"/><line class="ref" x1="${pad.left}" x2="${pad.left + plotW}" y1="${ref}" y2="${ref}"/><path class="line" d="${line}"/></g>${rChev}`;
  note.textContent = `${ro.beta.length} windows. Shaded: approximate 95% band (±1.96 × ordinary standard error per window; Newey-West is not used because ${ro.window} rows are too few for a stable estimate). ` +
    `Dashed: full-sample β̂ = ${num(ro.full_sample * s, 3)}.` +
    (ro.gap_windows ? ` ${ro.gap_windows} windows span more than 1.5 × the usual calendar length (dropped rows or missing history inside them).` : "") +
    (ro.skipped_windows ? ` ${ro.skipped_windows} windows skipped: a factor did not move enough in them for a stable estimate (singular or ill-conditioned design).` : "");
}

// ---------------------------------------------------------------------------
// Scatter with error squares (8C, Milestone 5 decision 9)
// ---------------------------------------------------------------------------

/** ui: { squares: "none"|"sst"|"ssr"|"sse", month: "YYYY-MM"|null }. */
export function renderScatter(root, res, ui) {
  const wrap = root.querySelector("#rg-scatter-wrap");
  const sc = res.scatter;
  wrap.hidden = !sc;
  const plainNote = root.querySelector("#rg-scatter-plain");
  if (!sc) {
    plainNote.hidden = true;
    plainNote.textContent = "";
    root.querySelector("#rg-scatter-note").textContent = "";
    return;
  }
  const svg = root.querySelector("#rg-scatter");
  const width = Math.max(320, svg.clientWidth || 800);
  const height = 360;
  const pad = { top: 14, right: 14, bottom: 34, left: 52 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const xs = sc.x.map((v) => v * 100);
  const ys = sc.y.map((v) => v * 100);
  const yh = sc.yhat.map((v) => v * 100);
  const ybar = sc.ybar * 100;
  const scb = yBounds("fund-scatter");   // decision 92(5)
  const xlo = Math.min(...xs), xhi = Math.max(...xs);
  const ylo = scb ? scb.min : Math.min(...ys, ...yh), yhi = scb ? scb.max : Math.max(...ys, ...yh);
  const xp = (v) => pad.left + ((v - xlo) / (xhi - xlo || 1)) * plotW;
  const yp = (v) => pad.top + (1 - (v - ylo) / (yhi - ylo || 1)) * plotH;
  const ppu = plotH / (yhi - ylo || 1); // pixels per percentage point on the y axis, used for square sides

  // Which points get squares: all when N ≤ 300, otherwise the highlighted month only.
  const months = [...new Set(sc.dates.map((d) => d.slice(0, 7)))];
  const monthSel = root.querySelector("#rg-month");
  monthSel.hidden = sc.squares_all || ui.squares === "none";
  if (!sc.squares_all) {
    if (!ui.month || !months.includes(ui.month)) ui.month = months[months.length - 1];
    monthSel.innerHTML = months.map((m) => `<option value="${m}" ${m === ui.month ? "selected" : ""}>${m}</option>`).join("");
  }
  const withSquare = (i) => sc.squares_all || sc.dates[i].slice(0, 7) === ui.month;

  let squares = "";
  let sum = 0;
  if (ui.squares !== "none") {
    for (let i = 0; i < xs.length; i++) {
      const [a, b] = ui.squares === "sst" ? [ys[i], ybar] : ui.squares === "ssr" ? [yh[i], ybar] : [ys[i], yh[i]];
      sum += ((a - b) / 100) ** 2;
      if (!withSquare(i)) continue;
      const side = Math.abs(a - b) * ppu;
      const top = yp(Math.max(a, b));
      squares += `<rect class="sq sq-${ui.squares}" x="${xp(xs[i]).toFixed(2)}" y="${top.toFixed(2)}" width="${side.toFixed(2)}" height="${side.toFixed(2)}"/>`;
    }
  }
  const pts = xs.map((x, i) => `<circle class="pt${ui.squares !== "none" && !withSquare(i) ? " dim" : ""}" cx="${xp(x).toFixed(2)}" cy="${yp(ys[i]).toFixed(2)}" r="2.4"><title>${sc.dates[i]}: market ${num(x, 2)}%, fund ${num(ys[i], 2)}%</title></circle>`).join("");
  const g = (x) => (sc.curve === "hm" ? Math.max(0, x) : sc.curve === "tm" ? x * x : 0);
  const lineY = (x) => (sc.alpha + sc.beta * (x / 100) + (sc.gamma || 0) * g(x / 100)) * 100;
  let curvePath = "";
  for (let i = 0; i <= 120; i++) {
    const xv = xlo + ((xhi - xlo) * i) / 120;
    curvePath += `${i ? "L" : "M"}${xp(xv).toFixed(2)},${yp(lineY(xv)).toFixed(2)}`;
  }
  const step = (span) => { const raw = span / 5; const mag = 10 ** Math.floor(Math.log10(raw)); const n = raw / mag; return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * mag; };
  const xt = [], yt = [];
  const sx = step(xhi - xlo), sy = step(yhi - ylo);
  for (let v = Math.ceil(xlo / sx) * sx; v <= xhi; v += sx) xt.push(`<text class="tick" x="${xp(v).toFixed(1)}" y="${height - 14}" text-anchor="middle">${num(v, sx < 1 ? 1 : 0)}%</text>`);
  for (let v = Math.ceil(ylo / sy) * sy; v <= yhi; v += sy) yt.push(`<line class="grid" x1="${pad.left}" x2="${pad.left + plotW}" y1="${yp(v).toFixed(1)}" y2="${yp(v).toFixed(1)}"/><text class="tick" x="${pad.left - 6}" y="${yp(v).toFixed(1)}" dy="0.32em" text-anchor="end">${num(v, sy < 1 ? 1 : 0)}%</text>`);

  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const sc2 = plotClip(pad, plotW, plotH, scb);
  const scChev = chevronsFor(xs.map(xp), ys, scb, pad.top, pad.top + plotH, "#844C4C");
  svg.innerHTML = `${sc2.defs}${yt.join("")}<g${sc2.attr}>${squares}
    <line class="ybar" x1="${pad.left}" x2="${pad.left + plotW}" y1="${yp(ybar).toFixed(2)}" y2="${yp(ybar).toFixed(2)}"/>
    <path class="fit" fill="none" d="${curvePath}"/>
    ${pts}</g>${scChev}${xt.join("")}
    <text class="axis-label" x="${pad.left + plotW / 2}" y="${height - 1}" text-anchor="middle">SPY excess return (x)</text>
    <text class="axis-label" transform="translate(12 ${pad.top + plotH / 2}) rotate(-90)" text-anchor="middle">Fund excess return (y)</text>`;

  for (const b of root.querySelectorAll("#rg-squares button")) b.setAttribute("aria-pressed", String(b.dataset.squares === ui.squares));
  const name = { sst: "SST = Σ(y − ȳ)²", ssr: "SSR = Σ(ŷ − ȳ)²", sse: "SSE = Σe²" }[ui.squares];
  // With Dimson on, the scatter shows the plain same-day fit; say so (Milestone 5 decision 14).
  plainNote.hidden = !sc.plain_line;
  plainNote.textContent = sc.plain_line
    ? `Plain same-day fit (β̂ = ${num(sc.beta, 3)}${sc.gamma !== null && sc.gamma !== undefined ? `, γ̂ = ${num(sc.gamma, 3)}` : ""}, R² = ${num(sc.r2, 3)}) on the same rows. The table above is the Dimson model; its R² and sums of squares differ.`
    : "";
  root.querySelector("#rg-scatter-note").textContent =
    (sc.curve === "line"
      ? `Line: ŷ = ${num(sc.alpha * 100, 3)}% ${sc.beta < 0 ? MINUS : "+"} ${num(Math.abs(sc.beta), 3)} × x (one-factor least squares${sc.plain_line ? ", without the lag term, on the same rows" : ""}); `
      : `Curve: ŷ = α̂ + β̂ x + γ̂ ${sc.curve === "hm" ? "max(0, x)" : "x²"} (${sc.curve === "hm" ? "a kinked line: slope β̂ below zero, β̂ + γ̂ above" : "a parabola"}${sc.plain_line ? ", same-day fit without the lag term" : ""}); `) +
    `dashed: ȳ = ${num(ybar, 3)}%. ` +
    (ui.squares === "none" ? "Choose SST, SSR or SSE to draw each point's square." :
      `Each square's side is that point's distance in y, drawn at the y-axis scale; ${name} over all ${xs.length} points = ${num(sum * 1e4, 4)} %²` +
      (sc.squares_all ? "." : `; squares drawn for ${ui.month} only (more than 300 points).`));
}

/** "How this is built" (KaTeX source strings, rendered by the caller). */
export function howParts(res) {
  return [
    { tex: String.raw`y_t = \alpha + \sum_j \beta_j x_{j,t} + e_t,\qquad \hat\beta = (X^\top X)^{-1}X^\top y,\qquad y_t = R_{p,t} - R_{f,t}`,
      text: "Ordinary least squares with an intercept: the estimates minimize the sum of squared residuals." },
    { tex: String.raw`\underbrace{\sum_t (y_t-\bar y)^2}_{\text{SST}} = \underbrace{\sum_t (\hat y_t-\bar y)^2}_{\text{SSR (explained)}} + \underbrace{\sum_t e_t^2}_{\text{SSE (residual)}},\qquad R^2 = \frac{\text{SSR}}{\text{SST}} = ${num(res.r2, 3)}`,
      text: "The identity holds because every model has an intercept." },
    { tex: String.raw`\widehat{V}_{NW} = \frac{T}{T-k-1}(X^\top X)^{-1}\Bigl[\sum_t e_t^2 x_t x_t^\top + \sum_{l=1}^{L}\Bigl(1-\tfrac{l}{L+1}\Bigr)\sum_t e_t e_{t-l}\bigl(x_t x_{t-l}^\top + x_{t-l}x_t^\top\bigr)\Bigr](X^\top X)^{-1},\quad L = \lfloor 4(T/100)^{2/9}\rfloor = ${res.nw_lags}`,
      text: "Newey-West standard errors allow for heteroskedasticity and autocorrelation in the residuals (Bartlett weights)." },
    { tex: String.raw`\text{VIF}_j = \frac{1}{1-R_j^2},\qquad \text{Var}(b_0+b_1) = \text{Var}\,b_0 + \text{Var}\,b_1 + 2\,\text{Cov}(b_0,b_1),\qquad t = \frac{\hat\beta}{\text{SE}},\ \ \text{CI} = \hat\beta \pm t_{0.975,\,T-k-1}\,\text{SE}`,
      text: "R²ⱼ comes from regressing factor j on the other factors (with an intercept); above 5 is flagged." },
  ];
}
