// Decision 108(5): "interp." wherever the maturity is not a published (stored native) one, bootstrapped grid points
// included (static/js/chart_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { hoverRows } from "../../static/js/chart_core.js";

// US: native at 7 and 10, a bootstrapped grid point at 9 (no native); FR: whole-year grid, native at 7 and 10;
// DE: native at every whole year; EA: native at 7 and 10 only, no 9 point at all.
const S = [
  { kind: "compare", label: "US", color: "a", points: [{ years: 7, value: 4.80, native: 4.70 }, { years: 9, value: 4.96, native: null }, { years: 10, value: 5.01, native: 4.91 }] },
  { kind: "compare", label: "FR", color: "b", points: [{ years: 7, value: 4.60, native: 4.50 }, { years: 9, value: 4.77, native: null }, { years: 10, value: 4.88, native: 4.77 }] },
  { kind: "compare", label: "DE", color: "c", points: [{ years: 9, value: 3.28, native: 3.28 }, { years: 10, value: 3.33, native: 3.33 }] },
  { kind: "compare", label: "EA", color: "d", points: [{ years: 7, value: 3.70, native: 3.63 }, { years: 10, value: 4.00, native: 3.93 }] },
];

test("108(5): US, FR and EA at 9Y are interp. (with an interpolated native); DE at 9Y is not", () => {
  const r = Object.fromEntries(hoverRows(S, 9, 1e-9, { interp: true, rank: true }).map((x) => [x.label, x]));
  for (const c of ["US", "FR", "EA"]) {
    assert.equal(r[c].interp, true, c);
    assert.equal(r[c].nativeInterp, true, c);
    assert.ok(r[c].native > 0, c);
  }
  assert.equal(r.US.value, 4.96);                          // the bootstrapped value itself, marked
  assert.equal(r.DE.interp, false);
  assert.equal(r.DE.native, 3.28);
});

test("108(5): at a published maturity nothing is marked", () => {
  const r = Object.fromEntries(hoverRows(S, 10, 1e-9, { interp: true, rank: true }).map((x) => [x.label, x]));
  for (const c of ["US", "FR", "DE", "EA"]) assert.equal(r[c].interp, false, c);
});
