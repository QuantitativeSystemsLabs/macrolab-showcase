// Decision 153(1): the bar marks a sample that is not the page's default.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { modelSummary, sampleChanged, EXCL_MARKER } from "../../static/js/factors_l32_core.js";
import { defaults } from "../../static/js/factors_core.js";

const html = readFileSync(fileURLToPath(new URL("../../static/factors.html", import.meta.url)), "utf8");

test("153(1): no marker on the default sample; marked with the CL switch off or another exclusion", () => {
  const d = defaults();
  assert.equal(sampleChanged(d), false);
  assert.equal(modelSummary("NQ", ["equity"], d), "Model: NQ · 1 of 7 · 252d daily");
  const clOff = { ...d, cl: false };
  assert.equal(sampleChanged(clOff), true);
  assert.equal(modelSummary("NQ", ["equity"], clOff), "Model: NQ · 1 of 7 · 252d daily · exclusions changed");
  const ranged = { ...d, ranges: [{ start: "2020-03-01", end: "2020-04-30", scope: "all", label: "covid" }] };
  assert.equal(sampleChanged(ranged), true);
  assert.ok(modelSummary("NQ", ["equity"], ranged).endsWith(` · ${EXCL_MARKER}`));
  assert.equal(sampleChanged({ ...d, sample: true }), false);              // the sample-file switch is not an exclusion
});

test("153(1): the open bar's marker is a link to the Sample group's Exclusions control, hidden by default", () => {
  const bar = html.slice(html.indexOf('id="fx-modelbar"'), html.indexOf("</section>", html.indexOf('id="fx-modelbar"')));
  assert.match(bar, /<a href="#fx-excl" class="fx-mb-excl" id="fx-mb-excl" hidden/);
  const controls = html.slice(html.indexOf('id="fx-controls"'));
  assert.ok(controls.includes('id="fx-excl"') && controls.includes('id="fx-cl"'));   // they stay in the Sample group
});
