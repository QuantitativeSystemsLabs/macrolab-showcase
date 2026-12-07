// Decision 181 (roadmap item 27): the Rolling 12-month returns section's pure parts.
import test from "node:test";
import assert from "node:assert/strict";
import { rollingOnScreen, summaryRows, monthEnd } from "../../static/js/fund_rolling.js";
import { rollingCompound, rollingSummary } from "../../static/js/stats.js";

const months = ["2024-01", "2024-02", "2024-03", "2024-04", "2024-05", "2024-06", "2024-07", "2024-08", "2024-09",
  "2024-10", "2024-11", "2024-12", "2025-01", "2025-02"];
const r = [0.01, -0.02, 0.03, 0, 0.015, -0.005, 0.02, 0.01, -0.01, 0.005, 0, 0.025, -0.03, 0.02];

test("unedited: Python's windows as served", () => {
  const w = rollingCompound(months, r, 12);
  const roll = { months, r, k: 12, ends_in: months, row_month: months, dates: w.map((x) => x.end),
                 values: w.map((x) => x.value), windows: w.map((x) => [x.start, x.end]), summary: rollingSummary(w) };
  assert.deepEqual(rollingOnScreen(roll, r, new Map()).values, roll.values);
  const edited = rollingOnScreen(roll, r, new Map([[0, 0.05]]));                // January 2024 edited to +5%
  assert.equal(edited.values.length, 3);
  assert.ok(Math.abs((1 + edited.values[0]) / (1 + roll.values[0]) - 1.05 / 1.01) < 1e-12);
  assert.ok(Math.abs(edited.values[1] - roll.values[1]) < 1e-15);               // 2024-02 to 2025-01 untouched
});

test("a daily view's edited month is recompounded from its rows", () => {
  const roll = { months: ["2024-01"], r: [0.0], k: 1, ends_in: ["2024-01"], row_month: ["2024-01", "2024-01"],
                 dates: ["2024-01"], values: [0.0], windows: [["2024-01", "2024-01"]], summary: null };
  const on = rollingOnScreen(roll, [0.01, 0.02], new Map([[1, -0.01]]));
  assert.ok(Math.abs(on.values[0] - (1.01 * 0.99 - 1)) < 1e-15);
});

test("summary rows and month-ends", () => {
  assert.deepEqual(summaryRows({ n: 0 }), []);
  assert.equal(summaryRows(rollingSummary(rollingCompound(months, r, 12))).length, 6);
  assert.equal(monthEnd("2024-02"), "2024-02-29");
  assert.equal(monthEnd("2026-11"), "2026-11-30");
});

test("decision 182: the estimated mark survives an edit and reads in the table", async () => {
  const { estimatedText } = await import("../../static/js/fund_rolling.js");
  const w = rollingCompound(months, r, 12);
  const roll = { months, r, k: 12, ends_in: months, row_month: months, estimated_periods: ["2025-02"],
                 dates: w.map((x) => x.end), values: w.map((x) => x.value), windows: w, summary: rollingSummary(w) };
  const on = rollingOnScreen(roll, r, new Map([[0, 0.05]]));
  assert.deepEqual(on.windows.map((x) => x.estimated), [false, false, true]);
  assert.equal(summaryRows(on.summary)[3][5], "includes an estimated month (2025-02)");
  assert.equal(estimatedText([]), "");
});
