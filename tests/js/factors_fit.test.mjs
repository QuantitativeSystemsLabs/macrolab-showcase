// Decision 136 (B3–B6, B8): the Regression model section's equations, coefficient rows and charts
// (static/js/factors_fit.js), and the page-level factor set in the address and the queries (factors_l32_core.js).
// No statistic is recomputed in JavaScript: every number shown is the API's.

import { test } from "node:test";
import assert from "node:assert/strict";

import { texTerm, statedTex, fittedTex, fitLine, coefficientRows, chartKind, fitSvg, sumsBar, symbolKey }
  from "../../static/js/factors_fit.js";
import { l32Defaults, encodeL32, decodeL32, exposureQuery, stressQuery, bookExposureQuery, sanitizeL32, modelLabel }
  from "../../static/js/factors_l32_core.js";

// 6B on all seven factors (the 27 Nov values, rounded as the API gives them to 4 decimals here).
const SIX_B = {
  key: "6B", alpha: 0.0179, alpha_se_nw: 0.0107, alpha_t: 1.67, alpha_annual: 4.52, periods_per_year: 252,
  r2: 0.7385, r2_adj: 0.7304, n: 235, resid_sd: 0.1967, nw_lags: 4, target: { excess: "futures return" },
  coefficients: [
    { factor: "equity", symbol: "EQ_t", name: "Equity", beta: 0.0106, se_nw: 0.0181, t: 0.59, unit: "% per %", std_beta: 0.01, vif: 1.47, factor_mean: 0.05, factor_sd: 0.95 },
    { factor: "real_yield", symbol: "\\Delta RY_t", name: "Δ Real yield", beta: 0.002, se_nw: 0.004, t: 0.5, unit: "% per bp", std_beta: 0.008, vif: 1.19, factor_mean: -0.1, factor_sd: 3.7 },
    { factor: "breakeven", symbol: "\\Delta BE_t", name: "Δ Breakeven", beta: 0.0205, se_nw: 0.0067, t: 3.08, unit: "% per bp", std_beta: 0.042, vif: 1.54, factor_mean: 0, factor_sd: 2 },
    { factor: "slope", symbol: "\\Delta SL_t", name: "Δ 2s10s slope", beta: -0.0014, se_nw: 0.004, t: -0.34, unit: "% per bp", std_beta: -0.004, vif: 1.15, factor_mean: 0, factor_sd: 3 },
    { factor: "dollar", symbol: "USD_t", name: "Dollar", beta: -0.9099, se_nw: 0.0575, t: -15.82, unit: "% per %", std_beta: -0.313, vif: 1.38, factor_mean: 0, factor_sd: 0.34 },
    { factor: "oil", symbol: "OIL_t", name: "Oil", beta: -0.0127, se_nw: 0.005, t: -2.56, unit: "% per %", std_beta: -0.046, vif: 1.71, factor_mean: 0, factor_sd: 3.6 },
    { factor: "gold", symbol: "GOLD_t", name: "Gold", beta: 0.0102, se_nw: 0.0097, t: 1.06, unit: "% per %", std_beta: 0.019, vif: 1.24, factor_mean: 0, factor_sd: 1.9 },
  ],
};

test("symbols: TeX variables and beta subscripts, lag terms", () => {
  assert.deepEqual(texTerm("EQ_t"), { variable: "\\mathrm{EQ}_{t}", beta: "\\beta_{\\mathrm{EQ}}", betaHat: "\\hat{\\beta}_{\\mathrm{EQ}}" });
  assert.equal(texTerm("\\Delta RY_t").variable, "\\Delta\\mathrm{RY}_{t}");
  assert.deepEqual(texTerm("USD_{t-1}"), { variable: "\\mathrm{USD}_{t-1}", beta: "\\beta_{\\mathrm{USD},1}", betaHat: "\\hat{\\beta}_{\\mathrm{USD},1}" });
});

test("the stated and fitted equations: signs, parentheses, line breaks", () => {
  const two = { ...SIX_B, coefficients: [SIX_B.coefficients[0], SIX_B.coefficients[4]] };
  assert.equal(statedTex(two.coefficients),
    "r_t = \\alpha + \\beta_{\\mathrm{EQ}}\\,\\mathrm{EQ}_{t} + \\beta_{\\mathrm{USD}}\\,\\mathrm{USD}_{t} + \\varepsilon_t");
  // a negative coefficient is "- …" (a true minus in TeX), never "+ -"
  assert.equal(fittedTex(two), "\\hat{r}_t = \\underset{(0.0107)}{0.0179} + \\underset{(0.0181)}{0.0106}\\,\\mathrm{EQ}_{t} " +
    "- \\underset{(0.0575)}{0.9099}\\,\\mathrm{USD}_{t}");
  assert.ok(!fittedTex(SIX_B).includes("+ -"));
  // seven terms: 4 on the first line with the intercept, 3 on the second
  const t = fittedTex(SIX_B);
  assert.ok(t.startsWith("\\begin{aligned}\\hat{r}_t &= \\underset{(0.0107)}{0.0179} + "));
  assert.equal(t.split(" \\\\ ").length, 2);
  assert.equal((t.split(" \\\\ ")[1].match(/\\underset/g) || []).length, 3);
  // phone width: one term per line (the intercept, then seven lines)
  assert.equal(fittedTex(SIX_B, 1).split(" \\\\ ").length, 8);
  const neg = fittedTex({ ...two, alpha: -0.0179 });
  assert.ok(neg.startsWith("\\hat{r}_t = -\\underset{(0.0107)}{0.0179}"));
  assert.equal(statedTex(SIX_B.coefficients, 2).split(" \\\\ ").length, 5);
});

test("the fit line and the coefficient rows (alpha first, no VIF or standardised beta for it)", () => {
  assert.equal(fitLine(SIX_B), "\\(R^2\\) 0.739 · adjusted \\(R^2\\) 0.730 · N = 235 · \\(s_e\\) 0.1967% · Newey–West lags 4 · " +
    "standard errors (Newey–West) in parentheses");
  const rows = coefficientRows(SIX_B);
  assert.deepEqual(rows[0].cells, ["\\hat{\\alpha}", "Intercept", "0.0179", "% per period", "—", "0.0107", "1.67", "—", "—"]);
  // 140(4): the last cell is the one-factor column ("—" here: this fixture gives no beta_uni)
  assert.deepEqual(rows[5].cells, ["\\hat{\\beta}_{\\mathrm{USD}}", "Dollar", "−0.9099", "% per %", "−0.313", "0.0575", "−15.82", "1.38", "—"]);
  const one = coefficientRows({ ...SIX_B, coefficients: [{ ...SIX_B.coefficients[4], vif: null }] });
  assert.equal(one[1].cells[7], "—");
  const key = symbolKey(SIX_B, [{ key: "dollar", unit_words: "percent return", series: "DXY" }]);
  assert.equal(key[0][0], "r_t");
  assert.deepEqual(key[5], ["\\mathrm{USD}_{t}", "Dollar", "percent return; DXY", "mean 0.0000, s.d. 0.3400"]);
  assert.ok(key.some((r) => r[0] === "\\hat{\\alpha}" && r[3] === "+0.0179% per period = +4.52% a year"));
});

test("which chart: one regressor the scatter, two or more actual vs fitted", () => {
  assert.equal(chartKind(SIX_B), "fitted");
  assert.equal(chartKind({ coefficients: [SIX_B.coefficients[0]] }), "scatter");
  assert.equal(chartKind({ coefficients: [] }), "none");
});

test("fit chart squares: SST from y to ȳ, SSR from ŷ to ȳ, SSE from y to ŷ, only when N ≤ 300", () => {
  const base = { xs: [0, 1, 2], ys: [0, 2, 1], fitted: [0.5, 1, 1.5], ybar: 1, line: { a: 0.5, b: 0.5 }, squaresAll: true,
    xLabel: "x", yLabel: "y", width: 300, height: 300 };
  const sides = (svg) => [...svg.matchAll(/class="sq sq-\w+"[^>]*width="([\d.]+)"/g)].map((m) => Number(m[1]));
  const ppu = (300 - 16 - 36) / 2;                                  // the y range is 0 to 2
  const near = (a, b) => a.every((v, i) => Math.abs(v - b[i]) < 0.01);
  assert.ok(near(sides(fitSvg({ ...base, squares: "sst" })), [1, 1, 0].map((d) => d * ppu)));
  assert.ok(near(sides(fitSvg({ ...base, squares: "ssr" })), [0.5, 0, 0.5].map((d) => d * ppu)));
  assert.ok(near(sides(fitSvg({ ...base, squares: "sse" })), [0.5, 1, 0.5].map((d) => d * ppu)));
  assert.equal(sides(fitSvg({ ...base, squares: "sse", squaresAll: false })).length, 0);
  assert.ok(sumsBar(10, 7, 3).includes("SSR 70.0%") && sumsBar(10, 7, 3).includes("SSE 30.0%"));
  assert.ok(sumsBar(10, 7, 3, true).includes("SSR partial 70.0%"));
});

test("the factor set: address, queries, defaults and shocked factors", () => {
  const d = l32Defaults();
  assert.deepEqual(d.fs, ["equity"]);                               // 145(2): the page default is Equity alone
  assert.equal(encodeL32(d).toString(), "");                      // the default: nothing in the address
  const s = { ...d, fs: ["equity", "dollar", "oil"] };
  assert.equal(encodeL32(s).get("fs"), "equity,dollar,oil");
  assert.deepEqual(decodeL32("?fs=oil,equity").fs, ["equity", "oil"]);
  assert.equal(new URLSearchParams(exposureQuery("window=252", s, "dollar")).get("fs"), "equity,dollar,oil");
  assert.equal(new URLSearchParams(exposureQuery("window=252", s, "dollar")).get("av"), "dollar");
  assert.equal(new URLSearchParams(stressQuery("window=252", s)).get("fs"), "equity,dollar,oil");
  assert.equal(new URLSearchParams(bookExposureQuery("window=252", s)).get("fs"), "equity,dollar,oil");
  assert.equal(new URLSearchParams(exposureQuery("window=252", d)).get("fs"), "equity");   // 145(2): always sent
  assert.deepEqual(sanitizeL32({ fs: [], fsv: 145 }).fs, ["equity"]);   // empty falls back to the page default
  assert.deepEqual(sanitizeL32({ fs: ["dollar"], fsv: 145, factors: ["equity", "dollar"] }).factors, ["dollar"]);
  assert.equal(modelLabel(["equity"]), "Model: 1 of 7 factors");
  assert.equal(modelLabel(["equity", "real_yield", "breakeven", "slope", "dollar", "oil", "gold"]), "Model: all 7 factors");
});
