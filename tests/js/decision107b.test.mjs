// Decision 107, Part B (comparison): ranking by yield (V5), the conversion table groups (V6), the hover snapping and
// "interp." values (S2). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { rankByValue, groupConversionRows, compareSnapYears, monotoneAt, monotoneSegments, bezierAt, hoverRows } from "../../static/js/chart_core.js";

test("107(5) V5: highest first, a tie keeps the fixed order, a missing value goes last", () => {
  const rows = [{ c: "us", v: 4.1 }, { c: "de", v: null }, { c: "uk", v: 4.5 }, { c: "jp", v: 4.1 }, { c: "fr", v: 3.0 }];
  assert.deepEqual(rankByValue(rows, (r) => r.v).map((r) => r.c), ["uk", "us", "jp", "fr", "de"]);
});

test("107(6) V6: the conversion table grouped by maturity, each group by converted yield", () => {
  const t = [{ country: "us", tenor: 10, converted: 4.2 }, { country: "de", tenor: 2, converted: 2.9 },
    { country: "uk", tenor: 10, converted: 4.6 }, { country: "us", tenor: 2, converted: 3.6 },
    { country: "jp", tenor: 30, converted: 4.4 }, { country: "fr", tenor: 10, converted: 4.6 }];
  const g = groupConversionRows(t);
  assert.deepEqual(g.map((r) => `${r.tenor}${r.country}`), ["2us", "2de", "10uk", "10fr", "10us", "30jp"]);
  assert.deepEqual(g.map((r) => r.first), [true, false, true, false, false, true]);
});

test("107(10) S2: snapping to whole years and the sub-year points", () => {
  const series = [{ points: [{ years: 0.25 }, { years: 0.5 }, { years: 2 }, { years: 10 }] }, { points: [{ years: 0.5 }, { years: 3.5 }] }];
  assert.deepEqual(compareSnapYears(series), [0.25, 0.5, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
});

test("107(10) S2: monotoneAt is the drawn curve", () => {
  const pts = [{ x: 1, y: 2.0 }, { x: 2, y: 2.3 }, { x: 5, y: 2.9 }, { x: 10, y: 3.4 }, { x: 30, y: 3.9 }];
  for (const seg of monotoneSegments(pts)) {
    for (const u of [0.2, 0.5, 0.8]) {
      const p = bezierAt(seg, u);
      assert.ok(Math.abs(monotoneAt(pts, p.x) - p.y) < 1e-12);
    }
  }
  assert.equal(monotoneAt(pts, 0.5), null);
  assert.equal(monotoneAt(pts, 31), null);
  assert.equal(monotoneAt(pts, 5), 2.9);
});

test("107(10) S2 and 107(5): comparison hover rows interpolate, mark interp. and rank", () => {
  const s = [
    { kind: "compare", label: "US", color: "a", points: [{ years: 9, value: 4.0, native: 3.9 }, { years: 10, value: 4.1, native: 4.0 }] },
    { kind: "compare", label: "DE", color: "b", points: [{ years: 7, value: 3.0, native: 3.0 }, { years: 10, value: 3.3, native: 3.3 }] },
    { kind: "compare", label: "JP", color: "c", points: [{ years: 1, value: 1.0 }, { years: 5, value: 1.8 }] }];
  const rows = hoverRows(s, 9, 1e-9, { interp: true, rank: true });
  assert.deepEqual(rows.map((r) => [r.label, r.interp, r.value === null]), [["US", false, false], ["DE", true, false], ["JP", false, true]]);
  assert.ok(rows[1].value > 3.0 && rows[1].value < 3.3 && rows[1].native > 3.0);
  const plain = hoverRows(s, 9);                                   // country charts: unchanged, no interpolation
  assert.deepEqual(plain.map((r) => r.value === null), [false, true, true]);
});
