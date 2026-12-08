// Decision 208(1): the weights chart with shorts (Node-tested pure helpers).
import { test } from "node:test";
import assert from "node:assert/strict";
import { signedBands, stackedBands, weightsCard } from "../../static/js/portfolio_core.js";

const ys = (pts) => pts.split(" ").map((s) => +s.split(",")[1]);

test("208(1): three inputs, one short: a zero line, the short's band below it and the longs above", () => {
  const w = [[0.6, 0.5, -0.4], [0.5, 0.6, -0.3], [0.7, 0.2, -0.5]];
  const sb = signedBands(w, 108, 58);
  assert.notEqual(sb.zero, null);
  assert.equal(sb.top, 1.1);
  assert.equal(sb.bottom, -0.5);
  const longs = sb.bands.filter((b) => b.side === "long");
  const shorts = sb.bands.filter((b) => b.side === "short");
  assert.equal(longs.length, 3);
  assert.deepEqual(shorts.map((b) => b.k), [2]);
  for (const b of longs) assert.ok(Math.max(...ys(b.pts)) <= sb.zero + 0.051, "a long band sits above the zero line");
  assert.ok(Math.min(...ys(shorts[0].pts)) >= sb.zero - 0.051, "the short band sits below the zero line");
  assert.ok(Math.max(...ys(shorts[0].pts)) > sb.zero, "the short band has height");
});

test("208(1): a long-only book draws exactly as stackedBands, with no zero line and axis minimum 0", () => {
  const w = [[0.5, 0.5], [0.25, 0.75], [0.6, 0.6]];
  const sb = signedBands(w, 520, 160);
  assert.equal(sb.zero, null);
  assert.equal(sb.bottom, 0);
  assert.deepEqual(sb.bands.map((b) => b.pts), stackedBands(w, 520, 160));
  assert.ok(sb.bands.every((b) => b.side === "long"));
  assert.equal(Math.max(...sb.bands.flatMap((b) => ys(b.pts))), 156, "the axis minimum (0) is at the bottom edge");
});

test("208(1): the hover card lists signed weights, then gross and net", () => {
  const c = weightsCard(["2024-01-31", "2024-02-29"], [[0.6, -0.25, 0.1], [0.481, -0.928, -0.649]], 1, ["A", "B", "C"]);
  assert.equal(c.date, "2024-02-29");
  assert.deepEqual(c.rows, [["A", "+48.1%"], ["B", "−92.8%"], ["C", "−64.9%"],
    ["Gross (sum of |w|)", "205.8%"], ["Net (sum of w)", "−109.6%"]]);
});
