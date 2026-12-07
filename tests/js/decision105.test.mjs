// Decision 105(1): the calendar names the recomputed average yield (static/js/auction_core.js). Run by pytest through
// tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { deComparisonLines } from "../../static/js/auction_core.js";

const base = { status: "result", auction_date: "2026-11-25" };
const cmp = { curve: "Bundesbank zero curve (Svensson)", curve_date: "2026-11-24", model_price: 97.5705, value: 3.294259,
  years: 9.7166, label: "Bundesbank zero curve (Svensson), bond priced off the curve vs auction (result published 11:30 CET)",
  check: { ok: true, convention: "annual compounding", computed: 3.2179253, published: 3.22 },
  stop_yield_computed: 3.2191529, average_minus_stop_bp: -0.1228, auction_value: 3.2179253 };

test("105(1): recomputed basis named in the stop line and the curve line", () => {
  const lines = deComparisonLines({ ...base, curve_comparison: { ...cmp, average_basis: "recomputed" } }).map((l) => l.text);
  assert.ok(lines.includes("Stop yield (computed) 3.219%; average (recomputed) − stop: −0.1 bp"));
  assert.match(lines[0], /auction weighted average yield \(recomputed\) 3\.218%; auction − curve: −7\.6 bp$/);
});

test("105(1): published basis keeps the existing wording", () => {
  const lines = deComparisonLines({ ...base, curve_comparison: { ...cmp, average_basis: "published", auction_value: 3.22,
    average_minus_stop_bp: 0.08 } }).map((l) => l.text);
  assert.ok(lines.includes("Stop yield (computed) 3.219%; average − stop: +0.1 bp"));
  assert.match(lines[0], /auction weighted average yield 3\.220%;/);
});
