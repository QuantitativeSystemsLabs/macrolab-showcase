// Decision 89: the page date's policy legend (89(1)), the stale CPI note (89(2)) and L2-8 step 7, the shareable state
// of /curves in the address (89(4)): encodeState / decodeState (static/js/chart_core.js). Run by pytest through
// tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { encodeState, decodeState, isIsoDate, MAX_PINS, MAX_CMP_PINS, addSlotPin, policyLegend, staleCpiNote,
  pinOverlayLayers } from "../../static/js/chart_core.js";

const pinsOf = (dates) => dates.reduce((ps, d) => addSlotPin(ps, d, MAX_PINS).pins, []);

test("89(1): the page date's policy legend names the date the rate last changed", () => {
  assert.equal(policyLegend({ bank: "fed", overlay_label: "Fed funds target range", as_of: "2026-11-20", changed_on: "2026-09-17" }),
    "Fed funds target range since 2026-09-17");
  assert.equal(policyLegend({ bank: "boe", overlay_label: "Official Bank Rate", as_of: "2026-11-20", changed_on: "2026-11-05" }),
    "Bank Rate since 2026-11-05");
  assert.equal(policyLegend({ bank: "xx", overlay_label: "Some rate", as_of: "2026-01-02" }), "Some rate since 2026-01-02");
});

test("89(2): a stale CPI line is not drawn; the hover note names its last period", () => {
  const perDate = {
    "2025-11-20": { cpi: { value: 0.4, label: "CPI y/y 2021-06, as known", stale: true, last: "2021-06" } },
    "2026-08-20": { cpi: { value: 3.3, label: "CPI y/y 2026-07, as known", stale: false, last: "2026-07" } },
  };
  const L = pinOverlayLayers([{ date: "2025-11-20", slot: 0 }, { date: "2026-08-20", slot: 1 }], perDate,
    { policy: false, cpi: true, real: false }, "jp");
  assert.deepEqual(L.hlines.map((h) => h.pinDate), ["2026-08-20"]);                  // the fresh one only
  assert.deepEqual(L.legend.map((l) => l.label), ["2026-08-20 · CPI"]);              // no legend entry for the stale one
  assert.deepEqual(L.notes, [{ pinDate: "2025-11-20", label: "2025-11-20 · CPI: stale, last 2021-06", title: "CPI y/y 2021-06, as known" }]);
  assert.equal(staleCpiNote({ last: "2021-06" }), "CPI: stale, last 2021-06");
});

test("89(4): a full state round-trips", () => {
  const st = {
    date: "2026-11-20", pins: pinsOf(["2025-11-20", "2026-08-20"]), cmp: [{ date: "2026-05-20", slot: 0 }],
    ov: { policy: true, cpi: false, real: true }, ovd: new Set(["page", "2025-11-20"]), hide: ["jp"],
    basis: "comparison", pairs: { us: "5s30s", uk: "2s10s" },
  };
  const q = encodeState(st);
  assert.equal(q, "?date=2026-11-20&pins=2025-11-20,2026-08-20&cmp=2026-05-20&ov=policy,real&ovd=page,2025-11-20&hide=jp"
    + "&basis=comparison&pairs=us:5s30s");
  assert.deepEqual(decodeState(q), {
    date: "2026-11-20", pins: ["2025-11-20", "2026-08-20"], cmp: ["2026-05-20"],
    ov: { policy: true, cpi: false, real: true }, ovd: ["page", "2025-11-20"], hide: ["jp"],
    basis: "comparison", pairs: { us: "5s30s" },
  });
  assert.equal(encodeState({ ...st, pins: pinsOf(decodeState(q).pins) }), q);       // decode then encode: the same link
});

test("89(4): pins are written in slot order, so colours survive the trip", () => {
  let ps = pinsOf(["2026-01-20", "2026-02-20", "2026-03-20"]);
  ps = ps.filter((p) => p.date !== "2026-01-20");                                     // slot 0 freed
  ps = addSlotPin(ps, "2025-06-20", MAX_PINS).pins;                                    // takes slot 0
  const q = encodeState({ pins: ps });
  assert.equal(q, "?pins=2025-06-20,2026-02-20,2026-03-20");
  assert.deepEqual(pinsOf(decodeState(q).pins), ps.sort((a, b) => a.slot - b.slot));
});

test("89(4) / 90(1): partial states; defaults are not written", () => {
  assert.equal(encodeState({}), "");
  assert.deepEqual(decodeState(""), {});
  assert.deepEqual(decodeState("?date=2026-11-20"), { date: "2026-11-20" });         // the old ?date= links still work
  assert.equal(encodeState({ ov: { policy: false, cpi: false, real: false }, hide: [] }), "");
  assert.deepEqual(decodeState("?ov=none&hide=none"), { ov: { policy: false, cpi: false, real: false }, hide: [] });   // old links still read
});

test("89(4): bad input is ignored without error", () => {
  const got = decodeState("?date=2026-13-45&pins=2026-02-30,x&cmp=&ov=xyz&ovd=zz&hide=zz&basis=foo&cpi=hot&y=us:6,3;Bad:1,2"
    + "&pairs=us:9s9s,xx:2s10s,uk:5s30s,de&junk=1");
  assert.deepEqual(got, { pairs: { uk: "5s30s" } });
  assert.deepEqual(decodeState("%%%&&=="), {});
  assert.deepEqual(decodeState(null), {});
});

test("89(4): caps, duplicates and date validation", () => {
  const seven = ["2026-01-20", "2026-02-20", "2026-02-20", "2026-03-20", "2026-04-20", "2026-05-20", "2026-06-19", "2026-07-20"];
  assert.deepEqual(decodeState(`?pins=${seven.join(",")}`).pins, ["2026-01-20", "2026-02-20", "2026-03-20", "2026-04-20", "2026-05-20"]);
  assert.equal(decodeState(`?pins=${seven.join(",")}`).pins.length, MAX_PINS);
  assert.equal(decodeState(`?cmp=${seven.join(",")}`).cmp.length, MAX_CMP_PINS);
  for (const ok of ["2024-02-29", "2026-11-20", "1990-01-02"]) assert.equal(isIsoDate(ok), true, ok);
  for (const bad of ["2026-02-29", "2026-13-01", "2026-11-31", "20261120", "2026-1-2", "", null, " 2026-11-20"]) assert.equal(isIsoDate(bad), false, String(bad));
});
