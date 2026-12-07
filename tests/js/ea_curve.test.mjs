// Roadmap item 16b, Part C (brief of 25 Nov 2026): the euro-area card's AAA overlay in the decision 93 grammar
// (static/js/chart_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { CURVE_STYLE, styleOf, endLabelText, curveLegend, shortHoverLabel, hoverRows, URL_COUNTRIES } from "../../static/js/chart_core.js";

test("16b C1: the AAA curve has its own line style (dash-dot), distinct from the curve, real and CPI styles", () => {
  const aaa = styleOf("aaa");
  assert.equal(aaa, CURVE_STYLE.aaa);
  assert.ok(aaa.dash && aaa.dash.split(" ").length === 4);                 // dash-dot: dash, gap, dot, gap
  for (const k of ["main", "real", "cpi", "overlay"]) assert.notEqual(styleOf(k).dash, aaa.dash);
});

test("16b C1: end label, hover label and legend key of the AAA overlay", () => {
  assert.equal(endLabelText("aaa", { value: 3.6025 }), "AAA 3.60%");
  assert.equal(shortHoverLabel({ kind: "aaa", date: "2026-11-24", expected: "2026-11-24" }), "AAA curve");
  assert.equal(shortHoverLabel({ kind: "aaa", date: "2026-11-23", expected: "2026-11-24" }), "AAA curve (2026-11-23)");
  const lg = curveLegend([{ label: "2026-11-24", color: "var(--accent)" }], { aaa: true });
  assert.deepEqual(lg.key.map((k) => k.text), ["solid = curve", "dash-dot = AAA curve"]);
  assert.deepEqual(curveLegend([], {}).key.map((k) => k.kind), ["curve"]);
});

test("16b C1: the AAA curve is a hover row of the overlay group, '—' where a maturity is missing", () => {
  const rows = hoverRows([
    { kind: "main", label: "c", color: "x", points: [{ years: 10, value: 3.9 }] },
    { kind: "aaa", label: "a", color: "x", points: [{ years: 10, value: 3.3 }] }], 10);
  assert.deepEqual(rows.map((r) => [r.group, r.kind, r.value]), [["main", "main", 3.9], ["overlay", "aaa", 3.3]]);
  const none = hoverRows([{ kind: "aaa", label: "a", color: "x", points: [] }], 40);
  assert.equal(none[0].value, null);
  assert.ok(URL_COUNTRIES.includes("ea"));                                   // the euro-area chart can be hidden by link
});
