// Decision 93: the visual grammar of curve charts (colour = date, line style = what the line is), end labels and the
// legend (static/js/chart_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { CURVE_STYLE, styleOf, strokeCss, pinStyle, MAX_PINS, CMP_MARKERS, cmpMarker, MAX_CMP_PINS, markerSvg, dateTagger,
  endLabelText, placeEndLabels, curveLegend, pinOverlayLayers } from "../../static/js/chart_core.js";

test("93(1): one style per kind; curves and pins solid, real dotted and thinner, CPI long-dashed", () => {
  for (const k of ["main", "pin", "compare"]) assert.deepEqual(styleOf(k), { width: 2, dash: null });
  assert.equal(styleOf("overlay").dash, null);
  assert.equal(styleOf("real").dash, "1.5 3");
  assert.ok(styleOf("real").width < styleOf("main").width);
  assert.equal(styleOf("cpi").dash, "9 4");
  assert.ok(Number(styleOf("cpi").dash.split(" ")[0]) > Number(styleOf("real").dash.split(" ")[0]));   // long dashes vs dots
  assert.ok(CURVE_STYLE.policyBand.fillOpacity < 0.3 && CURVE_STYLE.policyLine.dash === null && CURVE_STYLE.policyLine.tick > 0);
  assert.equal(strokeCss(styleOf("pin"), "var(--pin-1)"), "stroke:var(--pin-1);stroke-width:2;stroke-dasharray:none");
  for (let s = 0; s < MAX_PINS; s++) assert.equal(pinStyle(s).dash, null);     // pins lose their per-slot dashes
});

test("93(1): comparison pins: a distinct marker shape per slot, circles for the chart's own date", () => {
  const shapes = Array.from({ length: MAX_CMP_PINS }, (_, s) => cmpMarker(s));
  assert.equal(new Set(["circle", ...shapes]).size, MAX_CMP_PINS + 1);
  assert.deepEqual(shapes, CMP_MARKERS.slice(1));
  assert.match(markerSvg("square", 10, 10, 2, "red"), /^<rect /);
  assert.match(markerSvg("triangle", 10, 10, 2, "red"), /^<polygon /);
  assert.match(markerSvg("circle", 10, 10, 2, "red"), /^<circle /);
});

test("93(2): end-label texts; MM-DD within one year, the full date across years", () => {
  const one = dateTagger(["2024-07-24", "2024-03-01"]);
  assert.equal(one("2024-07-24"), "07-24");
  const many = dateTagger(["2018-06-05", "2022-06-14", "2024-07-24"]);
  assert.equal(many("2024-07-24"), "2024-07-24");
  assert.equal(endLabelText("cpi", { tag: "07-24", value: 2.98 }), "07-24 CPI 2.98%");
  assert.equal(endLabelText("real", { tag: "07-24", value: 2.26 }), "07-24 Real 2.26%");
  assert.equal(endLabelText("policy", { tag: "07-24", lower: 5.25, upper: 5.5, bank: "fed" }), "07-24 Fed 5.25–5.50%");
  assert.equal(endLabelText("policy", { value: -0.5, bank: "ecb" }), "ECB depo −0.50%");
  assert.equal(endLabelText("policy", { value: 5.25, bank: "boe" }), "Bank Rate 5.25%");
  assert.equal(endLabelText("curve", { tag: "07-24" }), "07-24");
});

test("93(2): end labels stack without overlapping, then the least important is cut to its date, else dropped", () => {
  const base = { x: 500, anchor: "end" };
  const labels = [
    { ...base, y: 100, text: "2024-07-24", short: "2024-07-24", priority: 3 },
    { ...base, y: 102, text: "2024-07-24 CPI 2.98%", short: "2024-07-24", priority: 1 },
    { ...base, y: 104, text: "2024-07-24 Fed 5.25–5.50%", short: "2024-07-24", priority: 1 },
    { ...base, y: 106, text: "CPI 2.43%", short: "CPI", priority: 2 },
  ];
  const out = placeEndLabels(labels, { top: 0, bottom: 300, charW: 7.6, h: 16, maxShift: 34 });
  const shown = out.filter((l) => !l.dropped);
  const box = (l) => [l.x - l.text.length * 7.6, l.x, l.y - 14, l.y + 2];
  for (let i = 0; i < shown.length; i++) for (let j = i + 1; j < shown.length; j++) {
    const [a, b] = [box(shown[i]), box(shown[j])];
    assert.ok(!(a[0] < b[1] && b[0] < a[1] && a[2] < b[3] && b[2] < a[3]), `${shown[i].text} / ${shown[j].text}`);
  }
  assert.equal(out[0].y, 100);                                       // the pinned curve keeps its place (priority 3)
  for (const l of shown) assert.ok(Math.abs(l.y - labels[out.indexOf(l)].y) <= 34);   // never far from its line
  // crowded beyond two label heights: overlays are cut to the date, and any still too far is dropped, not misplaced
  const crowd = Array.from({ length: 8 }, (_, i) => ({ ...base, y: 150 + i, text: `2024-07-24 Real ${i}.00%`, short: "2024-07-24", priority: 1 }));
  const res = placeEndLabels(crowd, { top: 0, bottom: 300, charW: 7.6, h: 16, maxShift: 34 });
  assert.ok(res.some((l) => l.dropped));
  assert.ok(res.filter((l) => !l.dropped).every((l, k, arr) => Math.abs(l.y - crowd[res.indexOf(l)].y) <= 34));
});

test("93(3): the legend: the style key once, then one entry per date", () => {
  const m = curveLegend([{ label: "2018-06-05", color: "var(--accent)" }, { label: "2022-06-14", color: "var(--pin-1)" },
    { label: "2024-07-24", color: "var(--pin-2)" }], { real: true, cpi: true, policyBand: true });
  assert.deepEqual(m.key.map((k) => k.text), ["solid = curve", "dotted = real", "dashed = CPI", "band = policy range"]);
  assert.deepEqual(m.entries.map((e) => e.label), ["2018-06-05", "2022-06-14", "2024-07-24"]);
  assert.deepEqual(curveLegend([{ label: "x", color: "c" }], { policyLine: true }).key.map((k) => k.text),
    ["solid = curve", "line with end tick = policy rate"]);
});

test("93(2): the pinned-date overlays carry their end labels", () => {
  const perDate = { "2024-07-24": { policy: { bank: "fed", kind: "range", lower: 5.25, upper: 5.5, overlay_label: "Fed funds target range" },
    cpi: { value: 2.98, label: "CPI y/y 2024-06" }, real: { date: "2024-07-24", label: "real", points: [{ years: 5, value: 2.1 }, { years: 30, value: 2.26 }] } } };
  const tag = dateTagger(["2018-06-05", "2024-07-24"]);
  const L = pinOverlayLayers([{ date: "2024-07-24", slot: 1 }], perDate, { policy: true, cpi: true, real: true }, "us", null, tag);
  assert.deepEqual([L.policies[0].end.text, L.hlines[0].end.text, L.real[0].end.text],
    ["2024-07-24 Fed 5.25–5.50%", "2024-07-24 CPI 2.98%", "2024-07-24 Real 2.26%"]);
  assert.ok([L.policies[0], L.hlines[0], L.real[0]].every((x) => x.end.short === "2024-07-24" && x.color === "var(--pin-2)"));
});
