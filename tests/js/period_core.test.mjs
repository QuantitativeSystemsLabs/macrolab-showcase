// Decision 92(4)-(5): Fund Lab period selection, the browser's pure helpers (static/js/period_core.js): bounds and
// snapping, the sub-year labels, the matrix click state machine and the address. Run by pytest through
// tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { isBound, snapBound, subYear, matrixClick, encodeFundHash, decodeFundHash, MIN_WINDOW_N, windowText } from "../../static/js/period_core.js";

test("bounds: YYYY-MM or a real YYYY-MM-DD; snapped to the view's frequency", () => {
  for (const ok of ["2009-01", "2011-12", "2024-02-29", "2024-03-28"]) assert.equal(isBound(ok), true, ok);
  for (const bad of ["2009-13", "2023-02-29", "2009-1", "2009", "", null, "2009-01-32"]) assert.equal(isBound(bad), false, String(bad));
  assert.equal(snapBound("2009-03-17", "monthly"), "2009-03");
  assert.equal(snapBound("2009-03", "monthly"), "2009-03");
  assert.equal(snapBound("2009-03-17", "daily"), "2009-03-17");
  assert.equal(snapBound("2009-03", "daily"), "2009-03");          // the server reads a month as its first / last day
  assert.equal(snapBound("x", "daily"), null);
  assert.equal(MIN_WINDOW_N, 12);
});

test("under a year: annualised figures are labelled with what they rest on", () => {
  assert.deepEqual(subYear(6, 12, "monthly"), { sub: true, label: "annualised from 6 months", unit: "months" });
  assert.deepEqual(subYear(61, 252, "daily"), { sub: true, label: "annualised from 61 days", unit: "days" });
  assert.equal(subYear(12, 12, "monthly").sub, false);
  assert.equal(subYear(36, 12, "monthly").label, "");
});

test("matrix clicks: first sets the start, second the end; years cover whole years; reversed clicks swap", () => {
  let r = matrixClick(null, { kind: "year", value: "2009" });
  assert.equal(r.window, null);
  assert.match(r.note, /Start 2009-01 chosen/);
  r = matrixClick(r.state, { kind: "year", value: "2011" });
  assert.deepEqual(r.window, { from: "2009-01", to: "2011-12" });
  assert.equal(r.state.pending, null);
  r = matrixClick(matrixClick(null, { kind: "year", value: "2011" }).state, { kind: "year", value: "2009" });
  assert.deepEqual(r.window, { from: "2009-01", to: "2011-12" });              // the end before the start: swapped
  r = matrixClick(matrixClick(null, { kind: "month", value: "2010-03" }).state, { kind: "month", value: "2010-08" });
  assert.deepEqual(r.window, { from: "2010-03", to: "2010-08" });              // shift-clicked months
  r = matrixClick(matrixClick(null, { kind: "year", value: "2010" }).state, { kind: "month", value: "2012-06" });
  assert.deepEqual(r.window, { from: "2010-01", to: "2012-06" });
  r = matrixClick(matrixClick(null, { kind: "month", value: "2012-06" }).state, { kind: "year", value: "2010" });
  assert.deepEqual(r.window, { from: "2010-01", to: "2012-06" });
});

test("the address: a chosen period replaces the preset; absent means the full history; y bounds", () => {
  const h = encodeFundHash({ slug: "bh-macro-usd", view: "monthly", window: null, from: "2009-01", to: "2011-12",
    y: { "fund-growth": { min: 90, max: 160 } } });
  assert.equal(h, "#fund=bh-macro-usd&view=monthly&from=2009-01&to=2011-12&y=fund-growth:90,160");
  assert.deepEqual(decodeFundHash(h), { slug: "bh-macro-usd", view: "monthly", from: "2009-01", to: "2011-12", window: null,
    y: { "fund-growth": { min: 90, max: 160 } } });
  assert.equal(encodeFundHash({ slug: "aqmix", view: "daily", window: "latest" }), "#fund=aqmix&view=daily&window=latest");
  assert.equal(decodeFundHash("#fund=aqmix&view=daily").window, "full");        // a link without a window: full history
  assert.equal(decodeFundHash("").window, "latest");                            // the bare page: the view's default
  assert.deepEqual(decodeFundHash("#fund=x&from=2009-13&to=bad&y=a:5,1;B:1,2"), { slug: "x", view: null, window: "full" });
  assert.equal(windowText({ start: "2009-01-31", end: "2011-12-31" }, 36), "2009-01-31 to 2011-12-31 · N = 36");
});
