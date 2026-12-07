// Decision 172(2): the fitted equation and the decomposition table's builders (display only; every number comes from
// the API's `decomposition` block).
import test from "node:test";
import assert from "node:assert/strict";
import { sig4, betaDisplay, xbarDisplay, fittedTex, fittedWhere, tableRows } from "../../static/js/decomposition.js";
import { formulaBlock } from "../../static/js/math.js";

const dec = {
  n: 4, periods_per_year: 12,
  rows: [
    { term: "spy", factor: "spy", lag: 0, name: "S&P 500 (SPY)", symbol: "\\mathrm{SPY}_{t}", beta: 0.008,
      beta_display_scale: 1, beta_units: "% per %", xbar: 0.025, xbar_kind: "price", contribution: 0.0002,
      contribution_annual: 0.0024, share: 0.02 / 3 },
    { term: "dfii10", factor: "dfii10", lag: 0, name: "Δ 10-year real yield (TIPS)", symbol: "\\Delta\\mathrm{DFII10}_{t}",
      beta: -0.0001, beta_display_scale: 100, beta_units: "% per bp", xbar: 2.0, xbar_kind: "bp", contribution: -0.0002,
      contribution_annual: -0.0024, share: -0.02 / 3 },
  ],
  subtotals: [], alpha: { estimate: 0.003, annual: 0.036, share: 1 }, residual: { mean: 1e-19, sse_over_sst: 0.4 },
  total: 0.003, total_annual: 0.036, ybar: 0.003, ybar_annual: 0.036, residual_sentence: "", annual_header: "",
};

test("sig4 writes four significant figures and small numbers in TeX", () => {
  assert.equal(sig4(0.0123456), "0.01235");
  assert.equal(sig4(-1.23456), "1.235");          // the sign is written by the equation
  assert.equal(sig4(0.0000123456), "0.00001235");
  assert.equal(sig4(1.23e-7), "1.230\\times10^{-7}");
  assert.equal(sig4(0), "0");
});

test("coefficients and means in display units multiply to the contribution in %", () => {
  for (const r of dec.rows) {
    const b = betaDisplay(r).value;
    const x = xbarDisplay(r).value;
    assert.ok(Math.abs(b * x - r.contribution * 100) < 1e-12);
  }
  const tm = { beta: 3.0, xbar: 0.0004, xbar_kind: "timing_tm", beta_display_scale: 1, beta_units: "per unit of x²" };
  assert.ok(Math.abs(betaDisplay(tm).value * xbarDisplay(tm).value - tm.beta * tm.xbar * 100) < 1e-12);
});

test("the fitted equation carries every term with its sign and the residual", () => {
  const t = fittedTex(dec, 0.3);
  assert.match(t, /^\\begin\{aligned\}y_\{t\} &= 0\.3000 \+ 0\.008000\\,\\mathrm\{SPY\}_\{t\} - 0\.01000\\,\\Delta\\mathrm\{DFII10\}_\{t\} \+ e_\{t\}\\end\{aligned\}$/);
  const w = fittedWhere(dec, {}).map((x) => x.tex);
  assert.deepEqual(w, ["y_{t}", "e_{t}", "t", "\\mathrm{SPY}_{t}", "\\Delta\\mathrm{DFII10}_{t}"]);
});

test("the table ends with the total beside the directly computed mean", () => {
  const rows = tableRows(dec);
  const total = rows.find((r) => r.cls === "total");
  const ybar = rows.find((r) => r.cls === "ybar");
  assert.equal(total.cells[3], ybar.cells[3]);
  assert.equal(rows.find((r) => r.cls === "alpha").cells[3], "0.3000");
});

test("formulaBlock writes the DOM contract: a formula, then dl.where with dt[data-tex]", () => {
  const html = formulaBlock({ tex: "a = b", where: [{ tex: "a", meaning: "x", unit: "%" }] },
    { renderToString: (s) => `<span class="katex">${s}</span>` });
  assert.match(html, /^<div class="formula-block"><div class="formula"><span class="katex">a = b<\/span><\/div><dl class="where">/);
  assert.match(html, /<dt data-tex="a"><\/dt><dd>x; <span class="where-unit">%<\/span><\/dd>/);
});

import { tickPair, encodeState, decodeState, defaults, sanitize, apiQuery, PAIR_TEX, pairWhere } from "../../static/js/factors_core.js";

test("172(3): a third tick unticks the earlier of the two; a tick on a ticked one unticks it", () => {
  assert.deepEqual(tickPair([], "ES"), ["ES"]);
  assert.deepEqual(tickPair(["ES"], "ZN"), ["ES", "ZN"]);
  assert.deepEqual(tickPair(["ES", "ZN"], "CL"), ["ZN", "CL"]);
  assert.deepEqual(tickPair(["ES", "ZN"], "ES"), ["ZN"]);
});

test("172(3): the link restores the pair and the API query carries it", () => {
  const s = { ...defaults(), pair: ["CL", "6E"] };
  const q = encodeState(s);
  assert.match(q, /pr=CL%2C6E/);
  assert.deepEqual(decodeState("?" + q).pair, ["CL", "6E"]);
  assert.match(apiQuery(s, { regime: true }), /pair=CL%2C6E/);
  assert.deepEqual(sanitize({ pair: ["ES", "XX", "ES", "ZN", "CL"] }).pair, ["ZN", "CL"]);
  assert.equal(encodeState(defaults()), "");
});

test("172(3): the pair formula's Where-list defines every symbol", () => {
  const w = pairWhere({ a: "ES", b: "ZN" }).map((x) => x.tex);
  for (const s of [String.raw`\sigma_{i}`, String.raw`\sigma_{j}`, String.raw`\rho_{ij}`, String.raw`\sigma_{ij}`, "i", "j"]) {
    assert.ok(w.includes(s), s);
  }
  assert.equal(PAIR_TEX, String.raw`\sigma_{ij} = \rho_{ij}\,\sigma_{i}\,\sigma_{j}`);
  assert.ok(PAIR_TEX.startsWith("\\sigma") && !/[\r\n]/.test(PAIR_TEX));         // the backslashes survive
});

// Decision 172(5): the glossary's pure parts.
import { termRegex, splitTerms, titleOf } from "../../static/js/glossary.js";

test("glossary: whole tokens only, longest first", () => {
  const re = termRegex(["ES", "ES (expected shortfall)", "VaR", "Mkt-RF", "RF"]);
  const parts = splitTerms("VaR and ES (expected shortfall) on ES; Mkt-RF not RFX nor DES", re);
  const terms = parts.filter((p) => p.term).map((p) => p.term);
  assert.deepEqual(terms, ["VaR", "ES (expected shortfall)", "ES", "Mkt-RF"]);
  assert.equal(parts.map((p) => p.term ?? p.text).join(""), "VaR and ES (expected shortfall) on ES; Mkt-RF not RFX nor DES");
});

test("glossary: no terms, no regex; titles", () => {
  assert.equal(termRegex([]), null);
  assert.deepEqual(splitTerms("abc", null), [{ text: "abc" }]);
  assert.equal(titleOf({ full: "value at risk", definition: "a loss" }), "value at risk: a loss");
  assert.equal(titleOf({ full: "euro" }), "euro");
});

// Decision 172(6): the symbol extractor, the coverage rule and the symbol dictionary.
import { extractSymbols, missingSymbols, hasRelation, canon, family } from "../../static/js/where.js";
import { SYMBOLS, lookup, alwaysFor } from "../../static/js/symbols.js";

const TX = String.raw;

test("where: the brief's extractor cases", () => {
  assert.deepEqual(extractSymbols(TX`\hat\beta_k \bar{x}_k`).map(canon), [TX`\hat\beta_k`, TX`\bar{x}_k`].map(canon));
  assert.deepEqual(extractSymbols(TX`\text{SSE}`), []);
  assert.deepEqual(extractSymbols(TX`\max(0, x_t)`).map(canon), ["x_t"]);
  assert.deepEqual(missingSymbols(TX`\hat\beta_k \bar{x}_k`, [TX`\hat\beta_k`]).map(canon), [TX`\bar{x}_k`].map(canon));  // a missing dt fails
  assert.deepEqual(missingSymbols(TX`\hat\beta_k \bar{x}_k`, [TX`\hat{\beta}_{k}`, TX`\bar x_k`]), []);
});

test("where: operators, environments, spacing and labels are not symbols; superscripts keep the subscript", () => {
  assert.deepEqual(extractSymbols(TX`\begin{aligned}r_t &= 1 \\[6pt] &\quad + e_t\end{aligned}`).map(canon), ["r_t", "e_t"]);
  assert.deepEqual(extractSymbols(TX`\sum_{t=1}^{N} (r_t - \bar r)^2`).map(canon), ["N", "r_t", TX`\bar r`].map(canon));
  assert.deepEqual(extractSymbols(TX`\hat\sigma^2_t + \mathrm{EQ}_t + \operatorname{clip}(z)`).map(canon), [TX`\hat\sigma_t`, "z"].map(canon));
  assert.deepEqual(extractSymbols(TX`\underbrace{r_t}_{\text{the return}} = \sqrt{2}\,\pi`).map(canon), ["r_t", TX`\pi`]);
});

test("where: an index family is defined once", () => {
  assert.deepEqual(missingSymbols(TX`r_{t-1} + x_{k,t} + e_{t-l}`, [TX`r_t`, TX`x_{k,t}`, TX`e_t`]), []);
  assert.equal(family(TX`\sigma_p`), TX`\sigma_p`);           // p is not an index
  assert.ok(missingSymbols(TX`\sigma_p`, [TX`\sigma_t`]).length === 1);
});

test("where: relations", () => {
  for (const t of ["h = 2", TX`a \le b`, TX`x \approx y`, "x < 1", TX`a \propto b`]) assert.ok(hasRelation(t), t);
  for (const t of [TX`\hat\beta_k`, TX`\sigma\sqrt{P}`]) assert.ok(!hasRelation(t), t);
});

test("symbols: every entry has a meaning and a unit; contexts and the S&P 500 sums", () => {
  for (const [ctx, table] of Object.entries(SYMBOLS)) {
    for (const [k, v] of Object.entries(table)) {
      const e = Array.isArray(v) ? { m: v[0], u: v[1] } : v;
      assert.ok(e.m && e.m.trim() && e.u && e.u.trim(), `${ctx} ${k}`);
    }
  }
  assert.match(lookup("k", ["cvar"], canon, family).meaning, /number of returns/);
  assert.match(lookup("k", ["mod-dist"], canon, family).meaning, /bin/);
  assert.match(lookup("r_{t-1}", [], canon, family).meaning, /return in period t/);
  assert.match(lookup(TX`\beta_{\mathrm{EQ}}`, ["fx-eq"], canon, family).meaning, /exposure/);
  assert.equal(lookup("q", [], canon, family), null);
  const sp = TX`r_{xy} = \frac{\sum_t (x_t-\bar x)(y_t-\bar y)}{\sqrt{\sum_t (x_t-\bar x)^2\,\sum_t (y_t-\bar y)^2}}`;
  for (const s of extractSymbols(sp)) assert.ok(lookup(s, ["sp500_corr"], canon, family), s);
  assert.deepEqual(alwaysFor(["sp500_corr"], canon, family).map((e) => e.sym), [TX`\sum_t`]);
});
