// Decision 88: the spread table's column sets (88(3)), "in force since" from changed_on (88(2)) and L2-8 step 6, the
// overlays for each pinned date (88(5)): the per-date layer builder, the policy array, the "pinned dates too" storage and
// the no-refetch cache pattern (static/js/chart_core.js, static/js/curves_toggles.js). Run by pytest through
// tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { pinOverlayLayers, policyList, spreadColumns, SPREAD_BASE_COLUMNS, PIN_CPI_DASH, PIN_REAL_DASH, pinStyle,
  policyTooltip, mapLimit } from "../../static/js/chart_core.js";

const fed = (lower, upper, changed) => ({ bank: "fed", kind: "range", lower, upper, as_of: "2025-11-20", changed_on: changed,
  overlay_label: "Fed funds target range" });
const perDate = {
  "2025-11-20": {
    curve: { date: "2025-11-20", points: [{ years: 10, value: 4.10 }, { years: 30, value: 4.70 }] },
    policy: fed(3.75, 4.0, "2025-10-30"),
    cpi: { value: 3.02, label: "CPI y/y 2025-09, as known (released 2025-10-24)" },
    real: { date: "2025-11-20", label: "real (par, TIPS)", points: [{ years: 10, value: 1.86 }] },
  },
  "2026-08-20": {
    curve: { date: "2026-08-20", points: [{ years: 10, value: 4.69 }] },
    policy: fed(3.5, 3.75, "2025-12-11"),
    cpi: { value: 3.30, label: "CPI y/y 2026-07, as known" },
    real: { date: "2026-08-19", label: "real (par, TIPS)", points: [{ years: 10, value: 2.35 }] },   // not the same date
  },
};
const pins = [{ date: "2026-08-20", slot: 1 }, { date: "2025-11-20", slot: 0 }];
const all = { policy: true, cpi: true, real: true };

test("88(3): levels hidden by default; Show levels adds the legs and slopes", () => {
  assert.deepEqual(spreadColumns(false), ["from", "to", "dshort", "dlong", "dslope", "w", "d", "label"]);
  assert.deepEqual(spreadColumns(false), SPREAD_BASE_COLUMNS);
  assert.deepEqual(spreadColumns(true), ["from", "to", "short", "long", "slope", "dshort", "dlong", "dslope", "w", "d", "label"]);
});

test("88(2): the tooltip names the date the rate last changed", () => {
  assert.equal(policyTooltip(fed(3.75, 4.0, "2025-10-30")), "Fed funds target range · in force since 2025-10-30");
  assert.equal(policyTooltip({ overlay_label: "Bank Rate", as_of: "2026-11-20" }), "Bank Rate · in force since 2026-11-20");
});

test("88(5): one layer per pinned date and enabled overlay, in date order, in the pin's colour", () => {
  const L = pinOverlayLayers(pins, perDate, all, "us");
  assert.deepEqual(L.policies.map((p) => [p.pinDate, p.color, p.dash, p.lower, p.upper]),
    [["2025-11-20", pinStyle(0).color, pinStyle(0).dash, 3.75, 4.0], ["2026-08-20", pinStyle(1).color, pinStyle(1).dash, 3.5, 3.75]]);
  assert.deepEqual(L.hlines.map((h) => [h.pinDate, h.value, h.color, h.dash, h.noText, h.hoverLabel]),
    [["2025-11-20", 3.02, "var(--pin-1)", PIN_CPI_DASH, true, "2025-11-20 · CPI"], ["2026-08-20", 3.30, "var(--pin-2)", PIN_CPI_DASH, true, "2026-08-20 · CPI"]]);
  assert.deepEqual(L.real.map((s) => [s.pinDate, s.kind, s.color, s.dash, s.hoverLabel]),
    [["2025-11-20", "real", "var(--pin-1)", PIN_REAL_DASH, "2025-11-20 · Real (TIPS)"], ["2026-08-20", "real", "var(--pin-2)", PIN_REAL_DASH, "2026-08-20 · Real (TIPS)"]]);
  assert.deepEqual(L.legend.map((l) => l.label), [
    "2025-11-20 · Fed funds target range", "2025-11-20 · CPI", "2025-11-20 · Real (TIPS)",
    "2026-08-20 · Fed funds target range", "2026-08-20 · CPI", "2026-08-20 · Real (TIPS)"]);
});

test("88(5): legend entries only for the overlays switched on", () => {
  const L = pinOverlayLayers(pins, perDate, { policy: false, cpi: true, real: false }, "us");
  assert.equal(L.policies.length, 0);
  assert.equal(L.real.length, 0);
  assert.deepEqual(L.legend.map((l) => l.overlay), ["cpi", "cpi"]);
  assert.equal(L.be(10, "2025-11-20"), null);                       // breakeven rows follow the real overlay
  const none = pinOverlayLayers(pins, perDate, { policy: false, cpi: false, real: false }, "us");
  assert.deepEqual([none.policies, none.hlines, none.real, none.legend], [[], [], [], []]);
});

test("88(5): each pinned date's breakeven (US same date only) and UK implied inflation", () => {
  const L = pinOverlayLayers(pins, perDate, all, "us");
  const b = L.be(10, "2025-11-20");
  assert.equal(b.label, "2025-11-20 · Breakeven");
  assert.ok(Math.abs(b.value - 2.24) < 1e-12);
  assert.equal(L.be(30, "2025-11-20"), null);                       // no real 30Y: nothing interpolated
  assert.equal(L.be(10, "2026-08-20"), null);                       // real curve from another date
  const uk = pinOverlayLayers([{ date: "2026-08-20", slot: 2 }], { "2026-08-20": { curve: { date: "2026-08-20", points: [] },
    real: { date: "2026-08-20", label: "real", points: [{ years: 10, value: 1.3 }], inflation_points: [{ years: 10, value: 3.4 }] } } }, all, "uk");
  assert.deepEqual([uk.be(10, "2026-08-20").label, uk.be(10, "2026-08-20").value], ["2026-08-20 · Implied inflation (RPI)", 3.4]);
  assert.equal(uk.real[0].hoverLabel, "2026-08-20 · Real (gilts)");
});

test("88(5): missing data per date gives no layer, and a removed pin leaves the others' colours", () => {
  const L = pinOverlayLayers([{ date: "2026-08-20", slot: 1 }], { "2026-08-20": { policy: null, cpi: { value: null }, real: null } }, all, "us");
  assert.deepEqual([L.policies.length, L.hlines.length, L.real.length, L.legend.length], [0, 0, 0, 0]);
  const kept = pinOverlayLayers([{ date: "2026-08-20", slot: 1 }], perDate, all, "us");
  assert.ok(kept.legend.every((l) => l.color === "var(--pin-2)"));
});

test("88(5): the policy overlay is an array, page date first", () => {
  assert.deepEqual(policyList(null), []);
  const page = fed(3.75, 4, "2026-09-17");
  assert.deepEqual(policyList(page), [page]);
  assert.deepEqual(policyList([page, null, { ...page, pinDate: "2025-11-20" }]).length, 2);
});

// Decision 90(5) replaced the 'pinned dates too' switches (and their storage) with the Overlays for: dates.

test("88(5): an address cache fetches each overlay once (the page's cachedJson pattern)", async () => {
  const cache = new Map();
  let sent = 0;
  const cached = (path) => {
    if (!cache.has(path)) { sent += 1; cache.set(path, Promise.resolve({ path })); }
    return cache.get(path);
  };
  const paths = ["/api/curves/policy-on/us?date=2025-11-20", "/api/curves/macro/us?date=2025-11-20", "/api/curves/real/us?date=2025-11-20"];
  await mapLimit(paths, 4, cached);
  await mapLimit(paths, 4, cached);                                  // a re-render
  await mapLimit(paths.slice(0, 1), 4, cached);                      // a pin removed: nothing new
  assert.equal(sent, 3);
});
