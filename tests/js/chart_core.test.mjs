// Lab 2 chart core (static/js/chart_core.js): monotone drawing never overshoots, snapping, zoom ranges, the
// navigator window, ticks, business days and tooltip placement. Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  monotoneSegments, monotonePath, bezierAt, nearestIndex, niceTicks, tenorLabel, maturityTicks, zoomStart,
  rangeIndices, navigatorWindow, navigatorIndices, timeTicks, stepBusinessDay, placeCard,
} from "../../static/js/chart_core.js";

// Seeded generator (mulberry32) so failures are reproducible.
function rng(seed) {
  return () => {
    seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function assertNoOvershoot(pts, label) {
  const segs = monotoneSegments(pts);
  segs.forEach((s, i) => {
    const lo = Math.min(s.p0.y, s.p1.y), hi = Math.max(s.p0.y, s.p1.y);
    let lastX = -Infinity;
    for (let k = 0; k <= 200; k++) {
      const p = bezierAt(s, k / 200);
      assert.ok(p.y >= lo - 1e-9 && p.y <= hi + 1e-9, `${label}: segment ${i} y=${p.y} outside [${lo}, ${hi}]`);
      assert.ok(p.x >= lastX - 1e-9, `${label}: segment ${i} x goes backwards`);
      lastX = p.x;
    }
  });
}

test("monotone curve never overshoots between two points: random monotone and non-monotone data", () => {
  const r = rng(20261120);
  for (let trial = 0; trial < 400; trial++) {
    const n = 2 + Math.floor(r() * 30);
    let x = 0, y = r() * 5;
    const rising = [], wild = [];
    for (let i = 0; i < n; i++) {
      x += 0.05 + r() * 3;
      rising.push({ x, y: (y += r() * 0.4) });
      wild.push({ x, y: r() * 10 - 5 });
    }
    assertNoOvershoot(rising, `rising #${trial}`);
    assertNoOvershoot(wild, `wild #${trial}`);
    if (trial % 3 === 0) {
      const flat = wild.map((p, i) => ({ x: p.x, y: i % 4 < 2 ? 1 : p.y }));
      assertNoOvershoot(flat, `flat runs #${trial}`);
    }
  }
});

test("the US 20y and 30y points (5.43, 5.40) are not joined by a hump", () => {
  const us = [[1, 4.62], [2, 4.76], [3, 4.81], [5, 4.86], [7, 4.94], [10, 5.04], [20, 5.43], [30, 5.40]]
    .map(([x, y]) => ({ x, y }));
  const seg = monotoneSegments(us).at(-1);
  for (let k = 0; k <= 100; k++) assert.ok(bezierAt(seg, k / 100).y <= 5.43 + 1e-12);
  assert.ok(monotonePath(us).startsWith("M1.00,4.62C"));
});

test("snapping picks the nearest point", () => {
  const xs = [0.25, 0.5, 1, 2, 5, 10, 30];
  assert.equal(nearestIndex(xs, 0), 0);
  assert.equal(nearestIndex(xs, 0.74), 1);
  assert.equal(nearestIndex(xs, 0.76), 2);
  assert.equal(nearestIndex(xs, 7.4), 4);
  assert.equal(nearestIndex(xs, 7.6), 5);
  assert.equal(nearestIndex(xs, 99), 6);
  assert.equal(nearestIndex(xs, 7.5), 4); // a tie goes to the earlier point
  assert.equal(nearestIndex([], 1), -1);
});

test("zoom ranges select the right dates", () => {
  assert.equal(zoomStart("2026-11-19", "YTD"), "2026-01-01");
  assert.equal(zoomStart("2026-11-19", "1Y"), "2025-11-19");
  assert.equal(zoomStart("2026-11-19", "5Y"), "2021-11-19");
  assert.equal(zoomStart("2026-11-19", "10Y"), "2016-11-19");
  assert.equal(zoomStart("2026-11-19", "20Y"), "2006-11-19");
  assert.equal(zoomStart("2026-11-19", "All"), null);
  const dates = ["2025-11-18", "2025-11-19", "2025-11-20", "2026-01-02", "2026-11-19"];
  assert.deepEqual(rangeIndices(dates, zoomStart("2026-11-19", "1Y"), null), [1, 4]);
  assert.deepEqual(rangeIndices(dates, zoomStart("2026-11-19", "YTD"), null), [3, 4]);
  assert.deepEqual(rangeIndices(dates, null, null), [0, 4]);
  assert.deepEqual(rangeIndices(dates, "2025-11-19", "2025-11-20"), [1, 2]);
});

test("the navigator window matches the zoom, and maps back", () => {
  const n = 1001, width = 500;
  const w = navigatorWindow(n, 750, 1000, width);
  assert.equal(w.x0, 375);
  assert.equal(w.x1, 500);
  assert.deepEqual(navigatorIndices(n, w.x0, w.x1, width), [750, 1000]);
  assert.deepEqual(navigatorIndices(n, 600, -5, width), [0, 1000]);
  const all = navigatorWindow(n, 0, n - 1, width);
  assert.deepEqual([all.x0, all.x1], [0, width]);
});

test("ticks and labels", () => {
  const t = niceTicks(4.12, 5.47, 5);
  assert.ok(t.lo <= 4.12 && t.hi >= 5.47);
  assert.deepEqual(t.ticks, [4, 4.5, 5, 5.5]);
  assert.deepEqual(niceTicks(2.9, 3.6, 5).ticks, [2.8, 3, 3.2, 3.4, 3.6]);
  assert.equal(tenorLabel(0.25), "3M");
  assert.equal(tenorLabel(1.5 / 12), "1.5M");
  assert.equal(tenorLabel(2), "2Y");
  assert.equal(tenorLabel(2.5), "2.5Y");
  assert.deepEqual(maturityTicks(30), [2, 5, 7, 10, 20, 30]);
  assert.deepEqual(maturityTicks(40), [2, 5, 10, 15, 20, 25, 30, 40]);
  const years = timeTicks("1990-01-02", "2026-11-19", 6).map((x) => x.label);
  assert.deepEqual(years, ["2000", "2010", "2020"]); // 1 Jan 1990 is before the first date
  const months = timeTicks("2026-08-15", "2026-11-19", 6).map((x) => x.label);
  assert.deepEqual(months, ["Sep 26", "Oct 26", "Nov 26"]);
});

test("business-day steps skip weekends", () => {
  assert.equal(stepBusinessDay("2026-11-20", 1), "2026-11-23"); // Friday -> Monday
  assert.equal(stepBusinessDay("2026-11-23", -1), "2026-11-20");
  assert.equal(stepBusinessDay("2026-11-19", 1), "2026-11-20");
});

test("the tooltip card stays inside the chart and never covers the point", () => {
  const box = { w: 500, h: 300 }, card = { w: 160, h: 90 };
  for (const [px, py] of [[10, 10], [250, 150], [495, 295], [340, 5], [345, 299]]) {
    const { left, top } = placeCard(px, py, card.w, card.h, box.w, box.h, 12);
    assert.ok(left >= 0 && left + card.w <= box.w && top >= 0 && top + card.h <= box.h, `inside at ${px},${py}`);
    assert.ok(px < left || px > left + card.w, `point ${px},${py} not covered`);
  }
});

test("L2-8 step 3: a card too wide for either side goes above or below every hovered mark", () => {
  const box = { w: 370, h: 280 }, card = { w: 235, h: 120 };
  const r = placeCard(165, 160, card.w, card.h, box.w, box.h, 14, [150, 175]);
  assert.equal(r.covers, false);
  assert.ok(r.top + card.h <= 150 - 14 + 1e-9 || r.top >= 175 + 14 - 1e-9, "clear of the marks");
  assert.ok(r.left >= 0 && r.left + card.w <= box.w && r.top >= 0 && r.top + card.h <= box.h);
  const tall = placeCard(165, 140, card.w, 260, box.w, box.h, 14, [40, 240]);
  assert.equal(tall.covers, true);                                              // the caller retries with compact rows
  assert.ok(tall.left >= 0 && tall.left + card.w <= box.w);
});

// --- L2-3 additions -----------------------------------------------------------------------------------

import { resizeWindow, addPin, stepPoints, stepValueAt } from "../../static/js/chart_core.js";

test("navigator edge handles resize with a minimum of one month", () => {
  const days = [];
  for (let d = new Date(Date.UTC(2026, 0, 1)); d <= new Date(Date.UTC(2026, 11, 31)); d.setUTCDate(d.getUTCDate() + 1)) days.push(d.toISOString().slice(0, 10));
  const i0 = 100, i1 = 200;
  assert.deepEqual(resizeWindow(days, i0, i1, "left", 50), [50, 200]);
  assert.deepEqual(resizeWindow(days, i0, i1, "right", 300), [100, 300]);
  // Dragging the left edge past the right one stops one month short of it.
  const [a, b] = resizeWindow(days, i0, i1, "left", 199);
  assert.equal(b, 200);
  assert.ok((Date.parse(days[b]) - Date.parse(days[a])) / 864e5 >= 30 && (Date.parse(days[b]) - Date.parse(days[a + 1])) / 864e5 < 30);
  const [c, e] = resizeWindow(days, i0, i1, "right", 0);
  assert.equal(c, 100);
  assert.equal((Date.parse(days[e]) - Date.parse(days[c])) / 864e5, 30);
  assert.deepEqual(resizeWindow(days, i0, i1, "left", -40), [0, 200]);
  assert.deepEqual(resizeWindow(days, i0, i1, "right", 9999), [100, days.length - 1]);
});

test("pins: no duplicates and a cap", () => {
  let r = addPin([], "2026-10-01", 2);
  assert.ok(r.added);
  r = addPin(r.pins, "2026-10-01", 2);
  assert.ok(!r.added && r.reason === "already pinned");
  r = addPin(r.pins, "2026-09-01", 2);
  assert.deepEqual(r.pins, ["2026-10-01", "2026-09-01"]);
  r = addPin(r.pins, "2026-08-01", 2);
  assert.ok(!r.added && r.pins.length === 2 && r.reason === "at most 2 pins");
  assert.equal(addPin(["a", "b"], "c", 3).pins.length, 3);
  assert.ok(!addPin(["a", "b", "c"], "d", 3).added);
});

test("the step line holds each value until the next change", () => {
  const pts = [{ x: 0, y: 5 }, { x: 10, y: 4 }, { x: 15, y: 4.5 }];
  assert.deepEqual(stepPoints(pts, 20), [{ x: 0, y: 5 }, { x: 10, y: 5 }, { x: 10, y: 4 }, { x: 15, y: 4 }, { x: 15, y: 4.5 }, { x: 20, y: 4.5 }]);
  const xs = [0, 10, 15], ys = [5, 4, 4.5];
  assert.equal(stepValueAt(xs, ys, -1), null);
  assert.equal(stepValueAt(xs, ys, 0), 5);
  assert.equal(stepValueAt(xs, ys, 9.99), 5);
  assert.equal(stepValueAt(xs, ys, 10), 4);
  assert.equal(stepValueAt(xs, ys, 99), 4.5);
});
