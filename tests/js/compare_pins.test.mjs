// Decision 86: short hover labels (86(2)) and L2-8 step 4, comparison pins (86(3)): cap 3, stable dashes, the legend
// builder, no refetch (static/js/chart_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { shortHoverLabel, MAX_CMP_PINS, CMP_MARKERS, cmpMarker, cmpPinLegend, addSlotPin, removePin, mapLimit,
  hoverRows } from "../../static/js/chart_core.js";

test("86(2): the card's short labels, a date only when it differs", () => {
  assert.equal(shortHoverLabel({ kind: "main", date: "2026-11-20", expected: "2026-11-20" }), "Curve");
  assert.equal(shortHoverLabel({ kind: "main", date: "2026-11-19", expected: "2026-11-20" }), "Curve (2026-11-19)");
  assert.equal(shortHoverLabel({ kind: "overlay", shift: "1M", date: "2026-10-20", expected: "2026-10-20" }), "1M earlier");
  assert.equal(shortHoverLabel({ kind: "overlay", shift: "1W", date: "2026-11-13", expected: "2026-11-15" }), "1W earlier (2026-11-13)");
  assert.equal(shortHoverLabel({ kind: "real", country: "us", date: "2026-11-20", expected: "2026-11-20" }), "Real (TIPS)");
  assert.equal(shortHoverLabel({ kind: "real", country: "uk", date: "2026-11-19", expected: "2026-11-20" }), "Real (gilts) (2026-11-19)");
  assert.equal(shortHoverLabel({ kind: "breakeven", country: "us" }), "Breakeven");
  assert.equal(shortHoverLabel({ kind: "breakeven", country: "uk" }), "Implied inflation (RPI)");
  assert.equal(shortHoverLabel({ kind: "policy", name: "Fed funds target range", date: "2026-11-20", expected: "2026-11-20" }), "Fed funds target range");
  assert.equal(shortHoverLabel({ kind: "pin", date: "2025-11-20" }), "2025-11-20");
});

test("cap 3, duplicate refusal, a marker shape per slot (decision 93(1)), stable on removal", () => {
  assert.equal(MAX_CMP_PINS, 3);
  assert.equal(new Set(CMP_MARKERS).size, MAX_CMP_PINS + 1);
  let pins = [];
  for (const d of ["2025-11-20", "2026-05-20", "2026-08-20"]) pins = addSlotPin(pins, d, MAX_CMP_PINS).pins;
  assert.equal(addSlotPin(pins, "2026-09-01", MAX_CMP_PINS).reason, "at most 3 pins");
  assert.equal(addSlotPin(pins, "2026-05-20", MAX_CMP_PINS).reason, "already pinned");
  const before = Object.fromEntries(pins.map((p) => [p.date, cmpMarker(p.slot)]));
  pins = removePin(pins, "2026-05-20");
  for (const p of pins) assert.equal(cmpMarker(p.slot), before[p.date]);   // others keep their shapes
  assert.throws(() => cmpMarker(3), RangeError);
});

test("legend: one entry per (country, pinned date), grouped by date, countries in order", () => {
  const countries = [{ country: "us", short: "US", color: "var(--cv-us)" }, { country: "de", short: "DE", color: "var(--cv-de)" },
    { country: "uk", short: "UK", color: "var(--cv-uk)" }, { country: "jp", short: "JP", color: "var(--cv-jp)" }];
  const pins = [{ date: "2026-08-20", slot: 2 }, { date: "2025-11-20", slot: 0 }];
  const legend = cmpPinLegend(countries, pins, (d, c) => !(d === "2025-11-20" && c === "jp"));
  assert.deepEqual(legend.map((e) => e.label), ["US · 2025-11-20", "DE · 2025-11-20", "UK · 2025-11-20",
    "US · 2026-08-20", "DE · 2026-08-20", "UK · 2026-08-20", "JP · 2026-08-20"]);
  assert.equal(legend[0].marker, "square");
  assert.equal(legend[3].marker, "diamond");
  assert.equal(legend[3].color, "var(--cv-us)");
});

test("no refetch: only uncached comparison dates are fetched", async () => {
  const cache = {};
  let sent = 0;
  const load = async (dates) => mapLimit(dates.filter((d) => !(d in cache)), 4, async (d) => { sent += 1; cache[d] = { d }; });
  await load(["2025-11-20", "2026-05-20", "2026-08-20"]);
  assert.equal(sent, 3);
  await load(["2025-11-20", "2026-05-20", "2026-08-20"]);
  await load(["2025-11-20", "2026-08-20"]);                                    // after removing one
  assert.equal(sent, 3);
});

test("comparison card: 4 countries x (1 + 3 pins), absent tenors as —", () => {
  const p = (pairs) => pairs.map(([years, value]) => ({ years, value }));
  const series = [];
  for (const c of ["us", "de", "uk", "jp"]) {
    series.push({ kind: "compare", label: c.toUpperCase(), color: c, points: p(c === "us" || c === "de" ? [[10, 1]] : [[10, 1], [40, 2]]) });
    for (const d of ["2025-11-20", "2026-05-20", "2026-08-20"]) {
      series.push({ kind: "pin", hoverLabel: `${c.toUpperCase()} · ${d}`, pinDate: d, color: c, points: p(c === "us" ? [[10, 1]] : [[10, 1], [40, 2]]) });
    }
  }
  const rows = hoverRows(series, 40);
  assert.equal(rows.length, 16);
  assert.deepEqual(rows.filter((r) => r.value === null).map((r) => r.label), ["US", "DE", "US · 2025-11-20", "US · 2026-05-20", "US · 2026-08-20"]);
});

import { spreadPairs, POLICY_SHORT, policyTooltip } from "../../static/js/chart_core.js";

test("87(1): short policy names in the card, the full name and 'in force since' in the tooltip", () => {
  assert.equal(shortHoverLabel({ kind: "policy", bank: "fed", name: "Fed funds target range" }), "Fed funds target range");
  assert.equal(shortHoverLabel({ kind: "policy", bank: "boe", name: "Official Bank Rate" }), "Bank Rate");
  assert.equal(shortHoverLabel({ kind: "policy", bank: "ecb", name: "ECB deposit facility rate (euro area)" }), "ECB deposit rate");
  assert.equal(shortHoverLabel({ kind: "policy", bank: "boj", name: "BoJ target: uncollateralized overnight call rate" }), "BoJ target");
  assert.equal(Object.keys(POLICY_SHORT).length, 4);
  assert.equal(policyTooltip({ overlay_label: "BoJ target: uncollateralized overnight call rate", as_of: "2026-09-24" }),
    "BoJ target: uncollateralized overnight call rate · in force since 2026-09-24");
});

test("87(2): spread-table rows: consecutive pairs plus first to last from three dates", () => {
  assert.deepEqual(spreadPairs(["2026-11-20", "2025-11-20", "2026-08-20"]),
    [["2025-11-20", "2026-08-20"], ["2026-08-20", "2026-11-20"], ["2025-11-20", "2026-11-20"]]);
  assert.deepEqual(spreadPairs(["2026-11-20", "2025-11-20"]), [["2025-11-20", "2026-11-20"]]);   // two dates: no extra row
  assert.deepEqual(spreadPairs(["2026-11-20"]), []);
  assert.deepEqual(spreadPairs(["2026-11-20", "2026-11-20", "2025-11-20"]), [["2025-11-20", "2026-11-20"]]);  // de-duplicated
});
