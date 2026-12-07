// Decision 163: the benchmarks' picker label.
import { test } from "node:test";
import assert from "node:assert/strict";
import { benchmarkLabel } from "../../static/js/benchmarks.js";

test("163(2): a benchmark reads ticker · index; a fund keeps its name", () => {
  assert.equal(benchmarkLabel({ name: "SPDR", benchmark: { ticker: "SPY", index: "S&P 500" } }), "SPY · S&P 500");
  assert.equal(benchmarkLabel({ name: "AQR Managed Futures Strategy I" }), "AQR Managed Futures Strategy I");
  assert.equal(benchmarkLabel(null), "");
});
