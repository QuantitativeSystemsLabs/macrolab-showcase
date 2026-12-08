// Decision 203 (brief portfolio-lab): the Portfolio Construction page's pure helpers.
import { test } from "node:test";
import assert from "node:assert/strict";
import { configFrom, stateProblem, summaryRows, growth, drawdowns, polyline, stackedBands, trialRows } from
  "../../static/js/portfolio_core.js";

const ST = { inputs: ["spy", "agg"], weights: { spy: "0.6", agg: "0.4" }, rule: "fixed", rebalance: "monthly", cost_bp: "5",
  gross: "1", lookback_rows: "", lookback_from: "", lookback_to: "", holdout_from: "2025-01-01", holdout_to: "2025-12-31" };

test("203: the configuration sent to the API", () => {
  assert.deepEqual(configFrom(ST), { inputs: ["spy", "agg"], rule: "fixed", rebalance: "monthly", cost_bp: 5, gross: 1,
    weights: { spy: 0.6, agg: 0.4 }, holdout_from: "2025-01-01", holdout_to: "2025-12-31" });
  const inv = configFrom({ ...ST, rule: "invvol", lookback_rows: "21" });
  assert.equal(inv.lookback_rows, 21);
  assert.equal(inv.weights, undefined);
});

test("203: every refusal says how to fix it", () => {
  assert.equal(stateProblem(ST), "");
  assert.match(stateProblem({ ...ST, inputs: [] }), /Choose at least one input/);
  assert.match(stateProblem({ ...ST, weights: { spy: "x" } }), /type a number/);
  assert.match(stateProblem({ ...ST, holdout_to: "" }), /both a start and an end/);
  // 210(2): the limit is a setting (default 1,000), stated in words
  assert.match(stateProblem({ ...ST, inputs: Array.from({ length: 31 }, (_, i) => `s${i}`), rule: "equal" }, 30), /At most 30 inputs \(the setting portfolio_inputs\): remove 1/);
  assert.equal(stateProblem({ ...ST, inputs: Array.from({ length: 31 }, (_, i) => `s${i}`), rule: "equal" }), "");
});

test("203: summary rows: R3 and the signs", () => {
  const rows = summaryRows({ first: "2020-01-02", last: "2024-12-31", n: 1257, periods_per_year: 252, cagr: 0.0512,
    volatility: 0.08, sharpe: 0.41, sortino: null, max_drawdown: -0.123, calmar: 0.42, worst_period: -0.031,
    worst_date: "2020-03-16", turnover_per_year: 1.2, costs_total: 0.0003 }, { kind: "dsr", value: 0.873 });
  const m = Object.fromEntries(rows);
  assert.equal(m["CAGR"], "5.12%");
  assert.equal(m["Maximum drawdown"], "−12.30%");
  assert.equal(m["Deflated Sharpe ratio"], "87.3%");
  assert.equal(m["Sortino ratio"], "—");
  assert.ok(!rows.flat().some((s) => /null|undefined|NaN/.test(s)));
});

test("203: growth of 100, drawdowns, the chart helpers", () => {
  const g = growth([0.1, -0.5, 0.2]);
  assert.deepEqual(g.map((x) => +x.toFixed(10)), [100, 110, 55, 66]);
  assert.deepEqual(drawdowns(g).map((x) => +x.toFixed(10)), [0, 0, -0.5, -0.4]);
  assert.equal(polyline([1], 100, 50), "");
  assert.equal(polyline([0, 1], 108, 58), "4.0,54.0 104.0,4.0");
  const bands = stackedBands([[0.5, 0.5], [0.25, 0.75]], 108, 58);
  assert.equal(bands.length, 2);
  assert.equal(bands[0].split(" ").length, 4);
});

test("203: the trials table", () => {
  const rows = trialRows([{ hash: "h1", settings: { inputs: ["a", "b"], rule: "equal", rebalance: "never", cost_bp: 5 },
    sharpe: -0.25, time: "2026-12-07T13:00:00Z" }]);
  assert.deepEqual(rows[0].cells, ["1", "a, b", "equal", "never", "5 bp", "none", "−0.25", "2026-12-07 13:00:00 UTC"]);
});
