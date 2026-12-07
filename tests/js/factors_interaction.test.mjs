// Decision 128: the pure helpers of the Factor Lab's interaction round (picker filters, several shocked factors in the
// address, the compass default, ranked strip, label placement, 3D presets).
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  codesFor, rowOptions, l32Defaults, encodeL32, decodeL32, stressQuery, sanitizeL32, shockParam,
} from "../../static/js/factors_l32_core.js";
import { compassDefault, stripRows, placeLabels, presetCamera, geoQuery, LABEL_LIMIT } from "../../static/js/factors_geometry.js";

const TABLE = { ES: { family: "ES", size: "full" }, MES: { family: "ES", size: "micro" }, NQ: { family: "NQ", size: "full" },
  MNQ: { family: "NQ", size: "micro" }, ZN: { family: "ZN", size: "full" } };

test("B1: the picker lists come from the table by size, DXY in both; a row keeps its code", () => {
  assert.deepEqual(codesFor(TABLE, "micro").map((o) => o.code), ["MES", "MNQ", "DXY"]);
  assert.deepEqual(codesFor(TABLE, "full").map((o) => o.code), ["ES", "NQ", "ZN", "DXY"]);
  assert.equal(codesFor(TABLE, "full").at(-1).label, "DXY — index (not tradable)");
  assert.equal(rowOptions(TABLE, "micro", "ZN")[0].code, "ZN");              // kept although the toggle says micro
  assert.equal(rowOptions(TABLE, "micro", "MES").length, 3);
  const s = l32Defaults();
  assert.equal(s.hsize, "micro");
  s.hsize = "full";
  assert.equal(encodeL32(s).get("hsz"), "full");
  assert.equal(decodeL32("?hsz=full&hon=1").hsize, "full");
  assert.equal(decodeL32("?hon=1").hsize, "micro");
});

test("B2: several shocked factors travel in the address and the stress query", () => {
  const s = l32Defaults();
  s.fs = ["equity", "real_yield", "breakeven", "slope", "dollar", "oil", "gold"];                 // 145(2): the default model is Equity alone
  s.factors = ["oil", "equity"];
  s.shocks.oil = -15;
  assert.equal(shockParam(s), "equity:-10,oil:-15");                         // factor order, not click order
  assert.equal(new URLSearchParams(stressQuery("", s)).get("shocks"), "equity:-10,oil:-15");
  const enc = encodeL32(s);
  assert.equal(enc.get("sf"), "oil,equity");
  assert.deepEqual(decodeL32("?" + enc.toString()).factors, ["equity", "oil"]);
  assert.deepEqual(sanitizeL32({ factor: "gold", fs: ["equity", "real_yield", "breakeven", "slope", "dollar", "oil", "gold"], fsv: 145 }).factors, ["gold"]);       // an older saved single factor
  assert.deepEqual(sanitizeL32({ factors: [] }).factors, []);               // 132(3): zero shocks allowed
  s.mode = 3;
  assert.equal(new URLSearchParams(stressQuery("", s)).get("shocks"), null);
  assert.equal(new URLSearchParams(geoQuery(stressQuery("", { ...s, mode: 1 }), { view: "compass", f1: "equity", f2: "none",
    series: "ZN", a: "ES", b: "ZN", c: "CL", inst: ["ES", "NQ"] })).get("shocks"), null);
});

test("B3: compass default, ranked strip order and standard errors, label placement", () => {
  assert.deepEqual(compassDefault({ ZN: 1, ES: 2, BTC: 3 }, ["ES", "NQ", "ZN"]), ["ZN", "ES"]);
  assert.deepEqual(compassDefault({}, ["ES", "NQ", "CL", "GC", "ZN"]), ["ES", "NQ", "CL", "GC"]);
  const rows = stripRows([{ key: "ZN", x: -0.1, se_x: 0.02 }, { key: "NQ", x: 1.3, se_x: 0.05 }, { key: "ES", x: 0.95, se_x: 0, exact: true },
    { key: "X", x: NaN }]);
  assert.deepEqual(rows.map((r) => r.key), ["NQ", "ES", "ZN"]);
  assert.deepEqual([rows[0].lo, rows[0].hi], [1.25, 1.35]);
  // Two points 3 px apart: the second label moves off the first.
  const lab = placeLabels([{ key: "A", px: 100, py: 100 }, { key: "B", px: 103, py: 101 }]);
  assert.ok(!lab[0].hidden && !lab[1].hidden);
  assert.notDeepEqual([lab[0].dx, lab[0].dy], [lab[1].dx, lab[1].dy]);
  const many = Array.from({ length: LABEL_LIMIT + 1 }, (_, i) => ({ key: `K${i}`, px: i * 100, py: 50 }));
  assert.ok(placeLabels(many).every((l) => l.hidden));                       // above 8 points: hover only
});

test("B5: preset camera positions at the given distance", () => {
  const len = (v) => Math.hypot(...v);
  assert.deepEqual(presetCamera("front", 3), [0, 0, 3]);
  assert.deepEqual(presetCamera("side", 3), [3, 0, 0]);
  const top = presetCamera("top", 3);
  assert.ok(Math.abs(top[1] - 3) < 1e-12 && Math.abs(top[0]) < 1e-12);
  const iso = presetCamera("iso", 3);
  assert.ok(Math.abs(len(iso) - 3) < 1e-12 && Math.abs(iso[0] - iso[1]) < 1e-12 && Math.abs(iso[1] - iso[2]) < 1e-12);
  assert.deepEqual(presetCamera("front", 2, [0, 0.5, 0]), [0, 0.5, 2]);
  assert.equal(presetCamera("bogus", 3), null);
});

test("132 B1: zero shocked factors travel in the state, the address and the query", async () => {
  const s = l32Defaults();
  s.factors = [];
  assert.equal(new URLSearchParams(stressQuery("", s)).get("shocks"), "none");
  assert.equal(encodeL32(s).get("sf"), "none");
  assert.deepEqual(decodeL32("?sf=none").factors, []);
  assert.deepEqual(sanitizeL32({ factors: [] }).factors, []);
  assert.deepEqual(sanitizeL32({ factors: ["bogus"] }).factors, ["equity"]);     // unknown names fall back
});

test("132 B2: a collapsed compass range uses ±1; tick labels are distinct; labels avoid tick labels", async () => {
  const { compassScale, ticks, placeLabels } = await import("../../static/js/factors_geometry.js");
  const sc = compassScale([{ x: 0, y: 0 }, { x: 0, y: 0 }], { x: 0, y: 0 }, 200);
  assert.equal(sc.max, 1);
  const t = ticks(sc.max).map((v) => v.toFixed(2));
  assert.ok(t.includes("-1.00") || t.includes("-0.50"));
  assert.equal(new Set(t).size, t.length);
  assert.ok(compassScale([{ x: 0.4, y: 0 }], null, 200).max > 0.4);
  const tick = { x: 100, y: 100, w: 32, h: 13 };
  const [lab] = placeLabels([{ key: "book", px: 104, py: 96 }], { obstacles: [tick] });
  const box = { x: 104 + lab.dx, y: 96 + lab.dy - 10, w: 34, h: 12 };
  const hit = box.x < tick.x + tick.w && tick.x < box.x + box.w && box.y < tick.y + tick.h && tick.y < box.y + box.h;
  assert.ok(!lab.hidden && !hit);
});
