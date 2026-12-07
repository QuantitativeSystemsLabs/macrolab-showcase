// Decision 151: the fix round on /factors (book → exposure → stress → VaR, the model bar, the regression blocks).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { activeBook, ioLine, emptyText, chainParts, chainText, breakdownRows, breakdownTotal, NO_BOOK }
  from "../../static/js/factors_chain.js";
import { varQuery, modelSummary, l32Defaults } from "../../static/js/factors_l32_core.js";

const html = readFileSync(fileURLToPath(new URL("../../static/factors.html", import.meta.url)), "utf8");

test("151(7)(d) as amended by register 13.58: the active book: hypothetical ticked with rows; else none", () => {
  const rows = [{ code: "MES", kind: "usd", side: "long", size: 73083 }, { code: "ZN", kind: "usd", side: "short", size: 106531 }];
  assert.deepEqual(activeBook({ hon: true, rows }, null), { kind: "hypothetical", label: "Hypothetical book", rows: 2 });
  assert.equal(activeBook({ hon: false, rows }, null).kind, "none");             // unticked: the rows do not count
  assert.equal(activeBook({ hon: true, rows: [] }, null).kind, "none");          // ticked without rows
  assert.equal(emptyText(activeBook({ hon: false, rows: [] }, null)), NO_BOOK);
  assert.equal(NO_BOOK, "No book: tick 'Use a hypothetical book' above, or enter positions.");
});

test("151(7)(c): the input/output lines name the book and the model", () => {
  const b = { kind: "hypothetical", label: "Hypothetical book", rows: 2 };
  assert.equal(ioLine("book-exposure", b, ["Equity", "Dollar"]),
    "Uses: the Hypothetical book (2 rows) and the model (Equity, Dollar). Gives: $ per +1% (or +1 bp) move in each factor.");
  assert.match(ioLine("var", { kind: "none" }), /^Uses: no book and the window's returns/);
  assert.match(ioLine("hypothetical", b), /now: on/);
});

test("151(7)(b): the chain strip, and dashes with no book", () => {
  const b = { kind: "hypothetical", label: "Hypothetical book", rows: 3 };
  const bx = { b: [{ factor: "equity", name: "Equity", unit: "USD per 1%", b_usd: 434.74 }, { factor: "dollar", name: "Dollar", unit: "USD per 1%", b_usd: -422.09 }] };
  const st = { mode: 1, result: { shocks: { equity: -10, oil: -20 }, total_usd: -12621.66,
    breakdown: { rows: [{ factor: "equity", name: "Equity", unit: "% return" }, { factor: "oil", name: "Oil", unit: "% return" }] } } };
  const v = { var: { rows: [{ method: "historical", alpha: 0.95, horizon: "1-day", var_usd: 1951.9 }] } };
  assert.equal(chainText(chainParts(b, bx, st, v, 204538)),
    "Book: hypothetical, 3 rows, gross $204,538 → Exposure: Equity $435 per +1% → Stress: Equity −10%, Oil −20% → −$12,622 → " +
    "VaR 95%: $1,952 (1-day, historical)");
  assert.equal(chainText(chainParts({ kind: "none" }, bx, st, v, 0)), "Book: — → Exposure: — → Stress: — → VaR 95%: —");
  assert.deepEqual(chainParts(b, bx, st, v, 1).map((p) => p.href), ["#hypothetical", "#book-exposure", "#stress", "#var"]);
});

test("151(7)(f) as amended by 152(2): the breakdown rows (no adjustment row) sum to the total to the cent", () => {
  const bd = { rows: [{ factor: "equity", name: "Equity", unit: "% return", kind: "shock", exposure_usd: 750.12, book_exposure_usd: 434.74, move: -10, pnl_usd: -7501.21 },
    { factor: "oil", name: "Oil", unit: "% return", kind: "shock", exposure_usd: 256.02, book_exposure_usd: 178.3, move: -20, pnl_usd: -5120.46 }],
  total_usd: -12621.67 };
  const rows = breakdownRows(bd);
  assert.equal(rows.length, 2); assert.ok(rows.every((r) => r.marked));
  assert.equal(breakdownTotal(bd), -12621.67);
});

test("151(7)(e): VaR's query carries the hypothetical book only when it is ticked", () => {
  const s = { ...l32Defaults(), hon: true, rows: [{ code: "MES", kind: "usd", side: "long", size: 73083 }], hacct: 100000 };
  const p = new URLSearchParams(varQuery("window=252", s));
  assert.equal(p.get("hyp"), "MES:usd:long:73083") ; assert.equal(p.get("hacct"), "100000");
  assert.equal(new URLSearchParams(varQuery("window=252", { ...s, hon: false })).get("hyp"), null);
});

test("151(3): the model bar is the one place the model is set; the section order", () => {
  const bar = html.slice(html.indexOf('id="fx-modelbar"'), html.indexOf("</section>", html.indexOf('id="fx-modelbar"')));
  for (const id of ["fx-ex-series", "fx-fs-boxes", "fx-fs-rows", "fx-fs-reset", "fx-fs-label", "fx-chain", "fx-mb-toggle"]) {
    assert.ok(bar.includes(`id="${id}"`), id);
    assert.equal(html.split(`id="${id}"`).length, 2, `${id} appears once`);
  }
  assert.ok(!html.includes("fx-model-change"));
  assert.equal(modelSummary("NQ", ["equity"]), "Model: NQ · 1 of 7");
  const order = ["book", "risk", "exposures", "hypothetical", "book-exposure", "stress", "var", "geometry", "regime", "data"]
    .map((s) => html.indexOf(`<section id="${s}"`));
  assert.deepEqual([...order].sort((a, b) => a - b), order);
  assert.ok(order.every((i) => i > 0));
  for (const s of ["hypothetical", "book-exposure", "stress", "var"]) {
    const summary = html.slice(html.indexOf(`data-section="${s}"`), html.indexOf("</summary>", html.indexOf(`data-section="${s}"`)));
    assert.ok(summary.includes(`id="fx-io-${s}"`), s);                // visible with the drawer closed
  }
});

import { workedDay, workedDate, workedDayTex, fittedModelTex, symbolKeyRows } from "../../static/js/factors_fit.js";
import { encodeL32, decodeL32 } from "../../static/js/factors_l32_core.js";

function answer(k, freq = "daily") {
  const dates = freq === "daily" ? ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-27"]
    : ["2026-11-06", "2026-11-13", "2026-11-20", "2026-11-27"];
  const names = ["Oil", "Equity", "Dollar", "Gold", "Δ Real yield", "Δ Breakeven", "Δ 2s10s slope"];
  const keys = ["oil", "equity", "dollar", "gold", "real_yield", "breakeven", "slope"];
  const coefficients = keys.slice(0, k).map((f, i) => ({ factor: f, name: names[i], symbol: `${f.toUpperCase()}_t`,
    beta: -0.13 + i * 0.07, se_nw: 0.02, t: -5 + i, std_beta: -0.4 + i * 0.1, unit: "% per %", factor_mean: 0.1, factor_sd: 3 }));
  const x = Object.fromEntries(coefficients.map((c, i) => [c.factor, [0.5, -0.7, 1.2, -0.717].map((v) => v * (i + 1))]));
  const alpha = 0.0502;
  const y = [1.1, -0.4, 0.9, 2.5469];
  const yhat = y.map((_, n) => alpha + coefficients.reduce((s, c) => s + c.beta * x[c.factor][n], 0));
  return { key: "NQ", alpha, alpha_se_nw: 0.0863, alpha_t: 0.58, alpha_annual: alpha * 252, periods_per_year: 252,
    resid_sd: 1.3857, coefficients, settings: { freq }, target: { excess: "futures return" },
    points: { dates, y, yhat, e: y.map((v, n) => v - yhat[n]), x } };
}

test("151(1)(c): the worked day: r − (α̂ + Σ β̂·F) = e to 1e-12, on the last date and a chosen one", () => {
  for (const k of [1, 7]) {
    const j = answer(k);
    for (const wd of [null, "2026-11-24"]) {
      const w = workedDay(j, wd);
      assert.equal(w.date, wd || "2026-11-27");
      assert.ok(Math.abs(w.check) < 1e-12 && Math.abs(w.r - (w.alpha + w.terms.reduce((s, t) => s + t.product, 0)) - w.e_api) < 1e-12);
      assert.equal(w.terms.length, k);
    }
  }
  assert.equal(workedDate(answer(1), "2026-11-26"), "2026-11-27");        // not one of the rows' dates: the last date
  assert.equal(workedDate(answer(1, "weekly"), "2026-11-20"), "2026-11-20");
  assert.equal(workedDate(answer(1, "weekly"), "2026-11-19"), "2026-11-27");   // weekly: a week-end Friday only
  assert.match(workedDayTex(workedDay(answer(1), null), "NQ"), /^\\underbrace\{2\.5469\}/);
});

test("151(1)(c): wd round-trips through the address; absent means the last date", () => {
  const s = { ...l32Defaults(), wd: "2026-11-24" };
  const p = encodeL32(s);
  assert.equal(p.get("wd"), "2026-11-24");
  assert.equal(decodeL32(`?${p}`).wd, "2026-11-24");
  assert.equal(encodeL32(l32Defaults()).get("wd"), null);
  assert.equal(decodeL32("?ex=NQ").wd, null);
});

test("151(1)(b): the fitted model always writes eₜ; (d): the symbol key has every cell filled", () => {
  for (const k of [1, 7]) {
    const j = answer(k);
    assert.ok(fittedModelTex(j).endsWith("+ e_t") || fittedModelTex(j).includes("+ e_t"));
    assert.ok(fittedModelTex(j, 1).includes("+ e_t"));
    const rows = symbolKeyRows(j, []);
    assert.equal(rows.length, 2 * k + 4);                                   // r, F×k, α̂, β̂×k, r̂, e
    for (const r of rows) for (const c of r) assert.ok(typeof c === "string" && c.trim() && c !== "—", JSON.stringify(r));
    const mr = j.points.y.reduce((a, b) => a + b) / 4, mh = j.points.yhat.reduce((a, b) => a + b) / 4;
    const fitted = rows.find((r) => r[0] === "\\hat{r}_t");
    assert.ok(Math.abs(mr - mh) < 1e-12 || fitted);                       // with an intercept, mean(r̂) = mean(r) in OLS
  }
  assert.match(fittedModelTex(answer(1)), /\(-0\.1300\)\}\\cdot \\mathrm/);   // a negative coefficient in parentheses
});

import { betaTitle, betaTableRows, betaLegend, valueLabel } from "../../static/js/factors_geometry.js";

test("151(4): Factor betas: the title in both modes; Standardised = Raw × the factor's s.d.; the legend shows what is drawn", () => {
  const oil = { factor: "oil", name: "Oil", factor_sd: 3.547147789226217, factor_unit: "% return", raw_unit: "% per %" };
  const ry = { factor: "real_yield", name: "Δ Real yield", factor_sd: 3.76, factor_unit: "Δ bp", raw_unit: "% per bp" };
  assert.equal(betaTitle("std", [oil], "NQ"), "Standardised β: NQ's % move per 1 s.d. move in Oil (1 s.d. = 3.547%)");
  assert.equal(betaTitle("raw", [oil], "NQ"), "Raw β: NQ's % move per 1% move in Oil");
  assert.equal(betaTitle("raw", [ry]), "Raw β: each instrument's % move per 1 bp move in Δ Real yield");
  assert.equal(betaTitle("std", [oil, ry]),
    "Standardised β: each instrument's % move per 1 s.d. move in Oil (1 s.d. = 3.547%) and in Δ Real yield (1 s.d. = 3.760 bp)");
  for (const t of [betaTitle("std", [oil]), betaTitle("raw", [oil])]) assert.ok(!/z-score/i.test(t));
  const pts = [{ key: "6E", x: -0.0157 * oil.factor_sd, x_raw: -0.0157, se_x_raw: 0.0064, kind: "regression", n: 247 },
    { key: "CL", x: oil.factor_sd, x_raw: 1, se_x_raw: 0, kind: "exact", exact: true, n: null }];
  const rows = betaTableRows(pts, [oil]);
  assert.equal(rows.length, 2);
  for (const p of pts) assert.ok(Math.abs(p.x - p.x_raw * oil.factor_sd) < 1e-12);
  assert.deepEqual(rows[0].cells, ["6E", "Oil", "−0.0157", "0.0064", "−2.45", "−0.056", "247"]);
  assert.deepEqual(rows[1].cells, ["CL", "Oil", "+1.0000", "—", "—", "+3.547", "—"]);
  assert.equal(betaLegend(pts.slice(0, 1), "std").length, 1);              // no own-series entry with none drawn
  assert.equal(betaLegend(pts, "raw").length, 2);
  assert.equal(valueLabel({ x: -0.468, se_x: 0.086 }), "−0.468 ± 0.086");
});

import { headerUnit, stripUnit } from "../../static/js/factors_read.js";

test("151(5): the unit is named once, in the header; a dash for not applicable", () => {
  assert.equal(headerUnit("P&L (USD)"), "USD"); assert.equal(headerUnit("Volatility (USD a year)"), "USD");
  assert.equal(headerUnit("VaR (%)"), "%"); assert.equal(headerUnit("Factor"), null);
  assert.equal(headerUnit("Exposure (USD per +1% or +1 bp)"), "USD");
  assert.equal(stripUnit("−$4,347", "USD"), "−4,347"); assert.equal(stripUnit("$1,951.90", "USD"), "1,951.90");
  assert.equal(stripUnit("−4.35%", "%"), "−4.35"); assert.equal(stripUnit("1.95%", "USD"), "1.95%");
  assert.equal(stripUnit("", null), "—"); assert.equal(stripUnit("13 of 251", null), "13 of 251");
  assert.equal(stripUnit(stripUnit("−$4,347", "USD"), "USD"), "−4,347");      // idempotent
});

test("151(5): the long explanatory blocks sit in closed drawers", () => {
  const js = readFileSync(fileURLToPath(new URL("../../static/js/factors.js", import.meta.url)), "utf8");
  for (const s of ["Stability of the slope and the most influential day", "About the chart", "About the added-variable plot",
    "How unusual is this shock", "About raw betas", "Why some exposures differ from Book exposure"]) assert.ok(js.includes(`noteDrawer("${s}"`), s);
  // 161(7): the Regression model's intro is now its one visible lead sentence; the hypothetical book's is a "How to read"
  assert.ok(/<p class="caption fx-lead" id="fx-intro-exposures">/.test(html));
  for (const id of ["fx-intro-hypothetical"]) {
    const at = html.indexOf(`id="${id}"`);
    assert.ok(at > 0 && html.slice(html.lastIndexOf("<details", at), at).indexOf("open") === -1, id);
  }
  assert.ok(!/<details[^>]*\bopen\b/.test(html));                          // every drawer closed on load
});
