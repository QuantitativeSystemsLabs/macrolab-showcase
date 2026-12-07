// Decision 164: the Fama–French presets on /fund and the US total market's picker label.
import { test } from "node:test";
import assert from "node:assert/strict";
import { modelButtons, usesFf, ffUnavailable, FF_IDS } from "../../static/js/trend_lab1.js";
import { benchmarkLabel } from "../../static/js/benchmarks.js";

test("164: four presets; disabled with the sentence when French's files are missing", () => {
  assert.deepEqual(FF_IDS, ["ff3", "carhart", "ff5", "ff5mom"]);
  assert.ok(usesFf({ model: "ff5mom" }) && !usesFf({ model: "macro" }));
  const off = [{ id: "ff_presets", kind: "presets", available: false, unavailable: "not downloaded" }];
  assert.equal(ffUnavailable(off), "not downloaded");
  const html = modelButtons(off, { model: "one" }, "monthly");
  for (const id of FF_IDS) assert.match(html, new RegExp(`data-model="${id}"[^>]*disabled title="not downloaded"`));
  assert.doesNotMatch(modelButtons([{ id: "ff_presets", available: true }], { model: "one" }, "monthly"), /disabled/);
});

test("164: the US total market's label", () => {
  assert.equal(benchmarkLabel({ benchmark: { ticker: null, index: "x", label: "US total market (CRSP, via Fama–French)" } }),
    "US total market (CRSP, via Fama–French)");
});
