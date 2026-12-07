// Decision 138, Part B: the "Rows" option in the address and the queries (factors_l32_core.js), the regression
// plane's readout and axis names (factors_read.js), and the minus signs (138(5)): no number the /factors helpers
// write uses the ASCII hyphen.

import { test } from "node:test";
import assert from "node:assert/strict";

import { l32Defaults, encodeL32, decodeL32, exposureQuery, stressQuery, bookExposureQuery, sanitizeL32, modelLabel,
  FROWS_LABEL } from "../../static/js/factors_l32_core.js";
import { planeRows, num, signed } from "../../static/js/factors_read.js";
import { planeAxisName } from "../../static/js/factors_geometry.js";
import { fitLine, coefficientRows, symbolKey, fitSvg, sumsBar, fittedTex } from "../../static/js/factors_fit.js";
import { fmtNum } from "../../static/js/format.js";

const ASCII_MINUS = /(?<!\w)-\d/;          // a hyphen before a digit, not inside a date such as 2026-11-20

test("rows: default shared, rows=all in the address and every query, the label", () => {
  const d = l32Defaults();
  assert.equal(d.frows, "shared");
  assert.equal(encodeL32(d).toString(), "");
  const s = { ...d, fs: ["equity", "dollar", "oil"], frows: "all" };
  assert.equal(encodeL32(s).toString(), "fs=equity%2Cdollar%2Coil&rows=all");
  const back = decodeL32("?fs=equity,dollar,oil&rows=all");
  assert.deepEqual([back.fs, back.frows], [["equity", "dollar", "oil"], "all"]);
  assert.equal(decodeL32("?rows=nonsense").frows, "shared");
  assert.equal(sanitizeL32({ frows: "bad" }).frows, "shared");
  for (const q of [exposureQuery("", s), stressQuery("", s), bookExposureQuery("", s)]) {
    assert.ok(new URLSearchParams(q).get("rows") === "all", q);
  }
  assert.equal(new URLSearchParams(exposureQuery("", { ...s, frows: "shared" })).get("rows"), null);
  assert.equal(modelLabel(s.fs, "all"), "Model: 3 of 7 factors, all available rows");
  assert.equal(modelLabel(s.fs, "shared"), "Model: 3 of 7 factors");
  assert.equal(modelLabel(["equity", "real_yield", "breakeven", "slope", "dollar", "oil", "gold"], "all"), "Model: all 7 factors");       // with all seven the two options are identical
  assert.equal(FROWS_LABEL.shared, "shared by all factors");
});

const PLANE7 = { view: "plane", series: "ZN", k: 7, partialled: true, theta_deg: 20.718, cos2_theta: 0.874848,
  partial_r2: 0.874848, r2: 0.921575, r2_full: 0.921575, n: 235, others: ["Δ Breakeven", "Δ 2s10s slope", "Dollar", "Oil", "Gold"],
  betas: [{ name: "Equity", unit: "% per %", beta: -0.019493, t: -2.3364 }, { name: "Δ Real yield", unit: "% per bp", beta: -0.061946, t: -33.69 }] };

test("the plane's readout and axis names with the other factors partialled out (138(1))", () => {
  const r = planeRows(PLANE7).rows;
  const get = (label) => (r.find(([l]) => l.startsWith(label)) || [])[1];
  assert.equal(get("Partial R² of the pair"), "0.8748");
  assert.equal(get("Full model's R² (7 factors)"), "0.9216");
  assert.equal(get("Beta on Equity"), "−0.0195 (t −2.34)");
  assert.equal(get("Partialled out"), "Δ Breakeven, Δ 2s10s slope, Dollar, Oil, Gold");
  assert.equal(planeAxisName(PLANE7, 0), "Equity | others");
  const two = { ...PLANE7, k: 2, partialled: false, others: [], r2: 0.8944 };
  assert.equal(planeAxisName(two, 1), "Δ Real yield");
  assert.ok(planeRows(two).rows.some(([l, v]) => l === "R² (= \\(\\cos^2\\theta\\))" && v === "0.8944"));
});

test("minus signs: no helper's text holds an ASCII hyphen before a digit (138(5))", () => {
  assert.equal(fmtNum(-0.0064, 4), "−0.0064");
  assert.equal(fmtNum(-0.00001, 4), "0.0000");
  assert.equal(fmtNum(1.5, 1), "1.5");
  const j = { key: "6B", alpha: -0.0179, alpha_se_nw: 0.0107, alpha_t: -1.67, alpha_annual: -4.52, periods_per_year: 252,
    r2: 0.012, r2_adj: -0.004, n: 40, resid_sd: 0.2, nw_lags: 3, target: { excess: "futures return" }, ybar: -0.0064,
    coefficients: [{ factor: "dollar", symbol: "USD_t", name: "Dollar", beta: -0.9, se_nw: 0.05, t: -18.0, unit: "% per %",
      std_beta: -0.3, vif: null, factor_mean: -0.012, factor_sd: 0.34 }] };
  const texts = [fitLine(j), ...coefficientRows(j).flatMap((r) => r.cells), ...symbolKey(j, []).flat(),
    ...planeRows({ ...PLANE7, theta_deg: 91 }).rows.flat(), num(-1.25, 2), signed(-3, 1), sumsBar(10, 4, 6)];
  const svg = fitSvg({ id: "t", xs: [-2, -1, 0, 1, 2], ys: [-1.5, -0.5, 0.1, 0.4, 1.2], fitted: [-1.4, -0.6, 0, 0.5, 1.1],
    ybar: -0.06, line: { a: -0.02, b: 0.6 }, dates: ["2026-11-20", "", "", "", ""], label: "R² = 0.9" });
  // the SVG's visible text (tick labels, titles), not its coordinates
  texts.push(...(svg.match(/>[^<]+</g) || []).map((s) => s.slice(1, -1)));
  for (const t of texts) assert.ok(!ASCII_MINUS.test(String(t)), `ASCII minus in: ${t}`);
  // TeX keeps its own "-" operator (typeset as a minus sign by KaTeX), never before a digit
  assert.ok(!ASCII_MINUS.test(fittedTex(j)));
});
