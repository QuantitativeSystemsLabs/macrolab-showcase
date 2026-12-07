// Decision 133(3): Mode 1's "Beta used (t)" lines.
import { test } from "node:test";
import assert from "node:assert/strict";
import { betaUsedLines } from "../../static/js/factors_read.js";

const ry = { factor: "real_yield", name: "Real yield", unit: "bp", beta: 0.003647, t: 0.174, crit: 1.97,
  exact: false, significant: false };
const oil = { factor: "oil", name: "Oil", unit: "%", beta: -0.0999, t: -4.98, crit: 1.97, exact: false,
  significant: true };

test("one factor, not significant", () => {
  assert.deepEqual(betaUsedLines({ beta_used: [ry] }),
    ["Real yield +0.0036 % per bp (t +0.17), not significant at 5%"]);
});

test("several factors, one significant", () => {
  assert.deepEqual(betaUsedLines({ beta_used: [ry, oil] }),
    ["Real yield +0.0036 % per bp (t +0.17), not significant at 5%", "Oil −0.0999 % per % (t −4.98)"]);
});

test("the exact rule", () => {
  assert.deepEqual(betaUsedLines({ beta_used: [{ factor: "equity", name: "Equity", unit: "%", beta: 1, t: null,
    crit: null, exact: true, significant: null }] }), ["Equity 1 (exact)"]);
});

test("no t (a fitted beta without one) and an empty row", () => {
  assert.deepEqual(betaUsedLines({ beta_used: [{ ...ry, t: null, significant: null }] }), ["Real yield +0.0036 % per bp"]);
  assert.deepEqual(betaUsedLines({ beta_used: [] }), ["—"]);
  assert.deepEqual(betaUsedLines(null), ["—"]);
});
