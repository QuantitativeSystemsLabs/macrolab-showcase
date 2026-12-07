// Decision 137: the log-maturity axis on the curve charts (static/js/chart_core.js). Display only: the linear axis is
// today's formula; the log axis maps ln(maturity); curves on it are sampled from monotoneAt in years, so the drawn line
// is the same function of maturity as the one the hover reads.

import { test } from "node:test";
import assert from "node:assert/strict";

import { maturityScale, sampledMonotonePath, maturityTicks, tenorLabel, monotoneAt, encodeState, decodeState,
  isLinkState, LOG_TICKS } from "../../static/js/chart_core.js";

const close = (a, b, tol = 1e-12) => Math.abs(a - b) <= tol * Math.max(1, Math.abs(b));

test("linear scale is today's formula, origin 0", () => {
  const x0 = 52, w = 490, hi = 30;
  const s = maturityScale("linear", 1 / 12, hi, x0, x0 + w);
  for (const yrs of [0, 1 / 12, 0.5, 1, 2, 7, 10, 29.99, 30]) assert.equal(s(yrs), x0 + (yrs / hi) * w);
  assert.deepEqual(s.ticks, maturityTicks(hi));
  for (const yrs of [0, 2, 30]) assert.ok(close(s.invert(s(yrs)), yrs));
});

test("log scale: lo -> x0, hi -> x1, the geometric mean -> the midpoint; the inverse round-trips", () => {
  const lo = 1 / 12, hi = 30, x0 = 52, x1 = 542;
  const s = maturityScale("log", lo, hi, x0, x1);
  assert.ok(close(s(lo), x0));
  assert.ok(close(s(hi), x1));
  assert.ok(close(s(Math.sqrt(lo * hi)), (x0 + x1) / 2));
  for (const yrs of [lo, 0.25, 1, 2.5, 10, 30]) assert.ok(close(s.invert(s(yrs)), yrs));
  for (let i = 1; i < 30; i++) assert.ok(s(i + 1) > s(i));                       // increasing in maturity
  assert.throws(() => maturityScale("log", 0, 30, 0, 100), RangeError);
  assert.throws(() => s(0), RangeError);
  assert.throws(() => s(-1), RangeError);
});

test("log ticks: exact lists for a 1M–30Y and a 3M–30Y chart", () => {
  const lab = (lo, hi) => maturityScale("log", lo, hi, 0, 100).ticks.map(tenorLabel);
  assert.deepEqual(lab(1 / 12, 30), ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]);
  assert.deepEqual(lab(0.25, 30), ["3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]);
  assert.deepEqual(lab(0.5, 40), ["6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y", "40Y"]);
  assert.deepEqual(lab(1, 40), ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y", "40Y"]);
  assert.equal(LOG_TICKS.length, 13);
});

/** Parse "M x,y L x,y …" into [[x, y]]. */
const parse = (d) => d.split(/(?=[ML])/).map((s) => s.slice(1).split(",").map(Number));

function seeded(seed) {
  let a = seed >>> 0;
  return () => { a = (a + 0x6D2B79F5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

test("the sampled log polyline passes through every published point and never overshoots (400 random sets)", () => {
  const rnd = seeded(137);
  const X = maturityScale("log", 1 / 12, 40, 50, 950);
  const Y = (v) => 300 - v * 40;
  for (let k = 0; k < 400; k++) {
    const n = 3 + Math.floor(rnd() * 12);
    const yrs = [...new Set(Array.from({ length: n }, () => Math.round((1 / 12 + rnd() * 39.9) * 1000) / 1000))].sort((a, b) => a - b);
    const monotone = k % 2 === 0;
    let v = 2 + rnd() * 3;
    const pts = yrs.map((y) => { v += monotone ? rnd() * 0.3 : (rnd() - 0.5) * 0.8; return { years: y, value: v }; });
    const xy = parse(sampledMonotonePath(pts, X, Y, 2, 6));
    // every published point appears exactly (to the 6 digits written)
    for (const p of pts) assert.ok(xy.some(([x, y]) => Math.abs(x - X(p.years)) < 1e-5 && Math.abs(y - Y(p.value)) < 1e-5));
    // between two published points the line stays inside their band (no overshoot), and x increases
    for (let i = 0; i + 1 < pts.length; i++) {
      const xa = X(pts[i].years), xb = X(pts[i + 1].years);
      const lo = Math.min(Y(pts[i].value), Y(pts[i + 1].value)) - 1e-6, hi = Math.max(Y(pts[i].value), Y(pts[i + 1].value)) + 1e-6;
      for (const [x, y] of xy) if (x > xa + 1e-6 && x < xb - 1e-6) assert.ok(y >= lo && y <= hi, `set ${k}, segment ${i}`);
    }
    for (let i = 1; i < xy.length; i++) assert.ok(xy[i][0] > xy[i - 1][0]);
  }
});

test("the sampled points are monotoneAt's values in years: the same function on both axes", () => {
  const pts = [{ years: 1 / 12, value: 4.1 }, { years: 0.25, value: 4.0 }, { years: 1, value: 3.8 }, { years: 2, value: 3.7 },
    { years: 5, value: 3.9 }, { years: 10, value: 4.3 }, { years: 30, value: 4.9 }];
  const X = maturityScale("log", 1 / 12, 30, 0, 600);
  const xy = parse(sampledMonotonePath(pts, X, (v) => v, 2, 9));
  const ref = pts.map((p) => ({ x: p.years, y: p.value }));
  for (const [x, y] of xy) assert.ok(Math.abs(y - monotoneAt(ref, X.invert(x))) < 1e-7);
  // about one sample per 2 px of width
  assert.ok(xy.length >= 600 / 2 - 5 && xy.length <= 600 / 2 + pts.length + 5);
});

test("the address: xs lists the charts on the log axis; absent = Linear", () => {
  assert.equal(encodeState({ xs: ["us", "cmp"] }), "?xs=cmp,us");
  assert.equal(encodeState({ xs: [] }), "");
  assert.deepEqual(decodeState("?xs=us,cmp,BAD!").xs, ["us", "cmp"]);
  assert.equal(decodeState("?date=2026-11-25").xs, undefined);
  assert.ok(isLinkState("?xs=us"));
});
