// Decision 127 (R1–R4): the readout formatters never show internal values; given null, NaN or an empty panel they
// return one plain line.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  leaks, num, signed, windowLine, methodLines, riskRows, exposureFitRows, bookExposure, planeRows, bowlRows,
  ellipsoidRows, compassRows, mode3Rows, status, NO_DATA,
} from "../../static/js/factors_read.js";

const BAD = [null, undefined, NaN, {}, { n: NaN }, { rows: [] }];
const ROWS = [riskRows, exposureFitRows, planeRows, bowlRows, ellipsoidRows, compassRows, mode3Rows];

function flat(x) {
  return JSON.stringify(x);
}

test("every readout formatter given null, NaN or an empty panel returns one line, never an internal value", () => {
  for (const f of ROWS) {
    for (const b of BAD) {
      const r = f(b);
      assert.ok(r.empty, `${f.name}(${flat(b)})`);
      assert.ok(!leaks(flat(r)), `${f.name}: ${flat(r)}`);
    }
  }
  for (const b of [null, undefined, {}, { b: [] }, { b: [], message: "No open positions" }]) {
    const r = bookExposure(b);
    assert.ok(r.empty && !leaks(flat(r)));
  }
  assert.equal(num(NaN), "—");
  assert.equal(signed(null), "—");
  assert.equal(windowLine(null), "");
  assert.equal(windowLine({ window: NaN }), "");
  assert.deepEqual(methodLines(undefined), []);
  assert.deepEqual(methodLines({ notes: ["x null y", "fine"] }), ["fine"]);
  for (const [k, f] of Object.entries(status)) {
    const t = k === "geometry" ? f("compass", null) : k === "hypothetical" ? f(null, null) : f(null);
    assert.ok(typeof t === "string" && t && !leaks(t), `${k}: ${t}`);
  }
});

test("values with missing pieces drop those rows instead of showing them", () => {
  const r = planeRows({ theta_deg: 18.96, r2: 0.8944, betas: [{ name: "Real yield", unit: "% per bp", beta: -0.0611, t: -31.41 }], n: NaN });
  assert.ok(r.rows.every(([, v]) => v !== "—" && !leaks(v)));
  assert.deepEqual(r.rows[0], ["Angle between the instrument and the plane (θ)", "18.96°"]);
  assert.deepEqual(r.rows[2], ["Beta on Real yield (% per bp)", "−0.0611 (t −31.41)"]);
});

test("book exposure in plain terms: gains per +1% or +1 bp, the worked line from the two largest, the split", () => {
  const j = { b: [
    { factor: "equity", name: "Equity", unit: "USD per 1%", b_usd: 14289.4 },
    { factor: "real_yield", name: "Real yield", unit: "USD per 1 bp", b_usd: -463.2 },
    { factor: "breakeven", name: "Breakeven", unit: "USD per 1 bp", b_usd: -430.1 },
    { factor: "oil", name: "Oil", unit: "USD per 1%", b_usd: 0.2 },
  ], split: { factor_share: 0.998, resid_share: 0.002, total_var_usd2: 1, sigma_annual_usd: 223584 } };
  const r = bookExposure(j);
  assert.deepEqual(r.rows[0], { factor: "equity", name: "Equity", unit: "per +1%", gain: "+$14,289" });
  assert.equal(r.rows[1].gain, "−$463");
  assert.equal(r.rows[3].gain, "$0");
  assert.equal(r.worked, "+1% Equity → +$14,289; +1 bp Real yield → −$463");
  assert.deepEqual(r.split[0], ["Factor part", "99.8%", "$223,360"]);
  assert.deepEqual(r.total, ["Book volatility (USD a year)", "$223,584"]);
});

test("window line and statuses", () => {
  assert.equal(windowLine({ window: 252, frequency: "daily", n: 235, start: "2025-12-04", end: "2026-11-24" }),
    "Window: 252 trading days, daily returns · N = 235 (2025-12-04 to 2026-11-24)");
  assert.equal(status.risk({ book: { positions: [] }, risk: null }), "no book risk");
  assert.equal(status.risk(null), "no book loaded");
  assert.equal(status.bookExposure({ b: [{ b_usd: 1 }], split: { sigma_annual_usd: 214103 }, holdings: { source: "hypothetical" } }),
    "Book volatility $214,103 a year (hypothetical)");
  assert.equal(status.regime({ lookback: 21, rank: "5y" }), "21 days against 5 years");
  assert.equal(status.regime({ lookback: 1, rank: "1y" }), "1-day move (|return| × √252); not a volatility estimate, against 1 year");   // 135(3)
  assert.ok(!NO_DATA.includes("null"));
});

test("130(1): the horizon line, daily and weekly", async () => {
  const { horizonText } = await import("../../static/js/factors_read.js");
  assert.equal(horizonText({ frequency: "daily", horizon: { periods: 56, within_one: false } }),
    "A 2-standard-deviation joint move over about \\(h = 56\\) trading days.");
  assert.equal(horizonText({ frequency: "weekly", horizon: { periods: 3, within_one: false } }),
    "A 2-standard-deviation joint move over about \\(h = 3\\) weeks.");
  assert.equal(horizonText({ frequency: "daily", horizon: { periods: 0, within_one: true } }),
    "Within a 2-standard-deviation one-day move.");
  assert.equal(horizonText(null), "");
  assert.equal(horizonText({ horizon: { periods: NaN } }), "");
});
