// Decision 90: the address with defaults left out (90(1)-(3)), "Overlays for:" dates (90(5)), the pin = page date
// wording (90(4)), readable chart text (90(6)), the spread columns by size (90(8)) and the y-axis bounds (90(9))
// (static/js/chart_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { encodeState, decodeState, addSlotPin, MAX_PINS, pinLabel, axisTicks, outside, outsideRuns, validBounds,
  placeLabels, contrastRatio, chartPolicyLabel, chartCpiLabel, spreadColumns, pinOverlayLayers, niceTicks } from "../../static/js/chart_core.js";

const pinsOf = (dates) => dates.reduce((ps, d) => addSlotPin(ps, d, MAX_PINS).pins, []);
const defaults = { pins: [], cmp: [], ov: { policy: false, cpi: false, real: false }, cpi: "as-known", ovd: new Set(["page"]),
  hide: [], basis: "native", pairs: { us: "2s10s" }, y: {} };

test("90(1): a bare page writes nothing; a chosen date is written", () => {
  assert.equal(encodeState({ ...defaults, date: undefined }), "");
  assert.equal(encodeState({ ...defaults, date: "2026-11-19" }), "?date=2026-11-19");
});

test("90(2): cpi=revised only when not the default", () => {
  assert.equal(encodeState({ ...defaults, cpi: "revised" }), "?cpi=revised");
  assert.deepEqual(decodeState("?cpi=revised"), { cpi: "revised" });
  assert.deepEqual(decodeState("?cpi=as-known"), { cpi: "as-known" });
  assert.deepEqual(decodeState("?cpi=other"), {});
});

test("90(3): the date in the address is the date every chart opens on (decoded as given)", () => {
  assert.equal(decodeState("?date=2023-06-13&cmp=2023-01-03").date, "2023-06-13");
  assert.equal(decodeState("?cmp=2023-01-03").date, undefined);          // no date: the comparison's latest common date
});

test("90(5): ovd lists the ticked dates; page only is the default; old pinov links read as page + every pin", () => {
  const pins = pinsOf(["2025-11-20", "2026-08-20"]);
  assert.equal(encodeState({ ...defaults, pins, ovd: new Set(["page"]) }), "?pins=2025-11-20,2026-08-20");
  assert.equal(encodeState({ ...defaults, pins, ovd: new Set(["2026-08-20", "page"]) }), "?pins=2025-11-20,2026-08-20&ovd=page,2026-08-20");
  assert.equal(encodeState({ ...defaults, pins, ovd: new Set() }), "?pins=2025-11-20,2026-08-20&ovd=none");
  assert.equal(encodeState({ ...defaults, pins, ovd: new Set(["page", "2020-01-02"]) }), "?pins=2025-11-20,2026-08-20");   // not a pin: dropped
  assert.deepEqual(decodeState("?pins=2025-11-20&ovd=2025-11-20,2020-01-02").ovd, ["2025-11-20"]);
  assert.deepEqual(decodeState("?pins=2025-11-20,2026-08-20&pinov=policy").ovd, ["page", "2025-11-20", "2026-08-20"]);
  assert.equal(decodeState("?pins=2025-11-20&pinov=policy").fromPinov, true);
  const perDate = { "2025-11-20": { cpi: { value: 3, label: "x" } }, "2026-08-20": { cpi: { value: 4, label: "y" } } };
  const L = pinOverlayLayers([{ date: "2025-11-20", slot: 0 }, { date: "2026-08-20", slot: 1 }], perDate,
    { policy: false, cpi: true, real: false }, "us", new Set(["page", "2026-08-20"]));
  assert.deepEqual(L.hlines.map((h) => h.pinDate), ["2026-08-20"]);
});

test("90(4): one wording for a pin whose curve comes from an earlier date", () => {
  assert.equal(pinLabel("2020-11-26", "2020-11-25"), "2020-11-26 (curve of 2020-11-25)");
  assert.equal(pinLabel("2020-11-25", "2020-11-25"), "2020-11-25");
  assert.equal(pinLabel("2020-11-26", null), "2020-11-26");
});

test("90(6): chart text contrast at least 4.5:1 against the page; short on-chart labels", () => {
  const bg = "#F5F3F0";
  for (const [name, c] of [["--chart-ink", "#4A443F"], ["--ink", "#1A1816"], ["--neg (distribution VaR labels)", "#A3433A"]]) {
    assert.ok(contrastRatio(c, bg) >= 4.5, `${name} ${contrastRatio(c, bg).toFixed(2)}`);
  }
  assert.ok(contrastRatio("#9C958E", bg) < 4.5);               // the old muted grey, no longer used for chart text
  assert.equal(chartPolicyLabel({ bank: "fed", kind: "range", lower: 5, upper: 5.25 }), "Fed 5.00–5.25%");   // decision 93(2)
  assert.equal(chartPolicyLabel({ bank: "ecb", kind: "single", value: 3.25 }), "ECB depo 3.25%");
  assert.equal(chartPolicyLabel({ bank: "boe", kind: "single", value: 4 }), "Bank Rate 4.00%");
  assert.equal(chartPolicyLabel({ bank: "boj", kind: "single", value: 1.25 }), "BoJ 1.25%");
  assert.equal(chartCpiLabel(4.13), "CPI 4.13%");
});

test("90(6): placed labels never overlap", () => {
  const labels = [{ x: 500, y: 100, anchor: "end", text: "Fed funds 5.00–5.25%" }, { x: 500, y: 103, anchor: "end", text: "Bank Rate 4.00%" },
    { x: 60, y: 101, anchor: "start", text: "CPI 4.13%" }, { x: 495, y: 99, anchor: "end", text: "ECB depo 3.25%" }];
  const out = placeLabels(labels, { top: 16, bottom: 280, charW: 7.2, h: 15 });
  const box = (l) => { const w = l.text.length * 7.2; const x0 = l.anchor === "end" ? l.x - w : l.x; return [x0, x0 + w, l.y - 13, l.y + 2]; };
  for (let i = 0; i < out.length; i++) for (let j = i + 1; j < out.length; j++) {
    const [a, b] = [box(out[i]), box(out[j])];
    assert.ok(!(a[0] < b[1] && b[0] < a[1] && a[2] < b[3] && b[2] < a[3]), `${out[i].text} / ${out[j].text}`);
  }
  assert.equal(out[2].y, 101);                                    // the CPI label on the other side keeps its place
  for (const l of out) assert.ok(l.y >= 16 && l.y <= 280);
});

test("90(8): spread columns follow the card size", () => {
  assert.deepEqual(spreadColumns(false, "S"), ["from", "to", "dslope", "label"]);
  assert.deepEqual(spreadColumns(false, "M"), ["from", "to", "dslope", "label"]);
  assert.equal(spreadColumns(true, "M").length, 11);                // Show levels: every column
  assert.equal(spreadColumns(false, "L").length, 11);
});

test("90(9): fixed bounds give ticks inside them; outside values are found by run", () => {
  assert.deepEqual(axisTicks(0, 8, 5, { min: 2, max: 5 }), { lo: 2, hi: 5, step: 1, ticks: [2, 3, 4, 5], fixed: true });
  assert.deepEqual(axisTicks(2.3, 7.4, 5, null), niceTicks(2.3, 7.4, 5));           // Auto unchanged (niceTicks)
  const t = axisTicks(0, 1, 5, { min: 1.5, max: 4.25 });
  assert.equal(t.lo, 1.5); assert.equal(t.hi, 4.25); assert.ok(t.ticks.every((v) => v >= 1.5 && v <= 4.25));
  assert.equal(outside(7.4, { min: 2, max: 5 }), "above");
  assert.equal(outside(1.9, { min: 2, max: 5 }), "below");
  assert.equal(outside(5, { min: 2, max: 5 }), null);
  assert.equal(outside(9, null), null);
  assert.deepEqual(outsideRuns([3, 6, 7, 4, 1, 1, 8], { min: 2, max: 5 }), [{ i: 1, side: "above" }, { i: 4, side: "below" }, { i: 6, side: "above" }]);
  assert.deepEqual(validBounds("2", "5"), { min: 2, max: 5 });
  for (const [a, b] of [["5", "2"], ["2", "2"], ["x", "5"], ["", "5"], [NaN, 1]]) assert.equal(validBounds(a, b), null);
});

test("90(9): y bounds in the address", () => {
  const q = encodeState({ ...defaults, y: { us: { min: 3, max: 6 }, cmp: { min: 2, max: 6.5 }, "hist-de": { min: -1, max: 4 } } });
  assert.equal(q, "?y=cmp:2,6.5;hist-de:-1,4;us:3,6");
  assert.deepEqual(decodeState(q).y, { cmp: { min: 2, max: 6.5 }, "hist-de": { min: -1, max: 4 }, us: { min: 3, max: 6 } });
  assert.deepEqual(decodeState("?y=us:6,3;de:x,2;BAD:1,2;uk:1,2").y, { uk: { min: 1, max: 2 } });
});
