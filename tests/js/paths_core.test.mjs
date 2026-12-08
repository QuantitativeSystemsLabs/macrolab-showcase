// Decision 205 (brief paths-lab): the Path Simulator page's pure helpers.
import { test } from "node:test";
import assert from "node:assert/strict";
import { DEFAULTS, queryFrom, stateFrom, stateProblem, fanShapes, histBars, probRows, medianRows } from
  "../../static/js/paths_core.js";

test("205: the address carries non-default settings and only the source's own fields", () => {
  assert.equal(queryFrom({ ...DEFAULTS, key: "spy" }), "key=spy");
  assert.equal(queryFrom({ ...DEFAULTS, key: "spy", years: "5", mu: "9" }), "key=spy&years=5");
  assert.equal(queryFrom({ ...DEFAULTS, source: "stated", key: "spy", tails: "t", nu: "4", block: "9" }),
    "source=stated&tails=t&nu=4");
  assert.equal(queryFrom({ ...DEFAULTS, source: "stated", tails: "normal", nu: "4" }), "source=stated");
  const st = stateFrom("?key=spy&years=5&junk=1");
  assert.equal(st.key, "spy");
  assert.equal(st.years, "5");
  assert.equal(st.junk, undefined);
  assert.equal(stateFrom("?mu=7").source, "stated");
});

test("205: every refusal says how to fix it", () => {
  assert.equal(stateProblem({ ...DEFAULTS, key: "spy" }), "");
  assert.match(stateProblem({ ...DEFAULTS }), /Choose a series/);
  assert.match(stateProblem({ ...DEFAULTS, source: "stated", tails: "t", nu: "2" }), /above 2/);
  assert.match(stateProblem({ ...DEFAULTS, key: "spy", paths: "0" }), /Paths/);
  assert.match(stateProblem({ ...DEFAULTS, key: "spy", years: "40" }), /Horizon/);
  assert.match(stateProblem({ ...DEFAULTS, key: "spy", leverage: "11" }), /Leverage/);
});

test("205: the fan's bands and the histogram's bars", () => {
  const fan = { years: [0, 0.5, 1], pcts: { 5: [100, 90, 80], 25: [100, 95, 92], 50: [100, 100, 101], 75: [100, 105, 110],
    95: [100, 110, 120] } };
  const s = fanShapes(fan, 112, 52);
  assert.equal(s.lo, 80);
  assert.equal(s.hi, 120);
  assert.equal(s.median, "6.0,26.0 56.0,26.0 106.0,25.0");
  assert.equal(s.outer.split(" ").length, 6);
  const h = histBars({ counts: [1, 3], edges: [0, 1, 2], median: 1, p5: 0.1, p95: 1.9 }, 112, 52);
  assert.equal(h.bars.length, 2);
  assert.equal(h.bars[1].h, 40);
  assert.equal(h.marks.median, 56);
});

test("205: the probabilities and medians tables (R3)", () => {
  const res = { settings: { start: 100, dd_level: 0.2, ruin_level: 0.5, paths: 10000 },
    probabilities: { below_start: { p: 0.05, se: 0.0021, count: 500 }, dd_past: { p: 0.7, se: 0.0045, count: 7000 },
      below_ruin: { p: 0, se: 0, count: 0 } },
    medians: { cagr: 0.1285, terminal: 183, maxdd: -0.247 }, source: { stated: true } };
  const p = probRows(res);
  assert.deepEqual(p[0], ["Ends below the start (100)", "5.0%", "0.21%", "500 of 10,000"]);
  assert.equal(p[1][0], "A drawdown deeper than 20% at any point");
  assert.deepEqual(medianRows(res)[2], ["Maximum drawdown", "−24.7%", "—"]);
  assert.ok(![...p, ...medianRows(res)].flat().some((x) => /null|undefined|NaN/.test(x)));
});
