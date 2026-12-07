// Decision 141, Part B: the influence line names its basis with a Dimson lag (141(2)); the Method drawer's definitions
// give the three windows (141(1)) and the influence t's basis (141(5)) (static/js/stability.js).

import { test } from "node:test";
import assert from "node:assert/strict";

import { stabilityLines, STABILITY_METHOD } from "../../static/js/stability.js";

const BASIS = "on the same-day one-factor fit on the same rows; the Dimson lag left out, as in the scatter";
const STAB = { window: 63, W: 4181, J: 67, min: -0.795, max: 0.767, median: 0.115, share_below: 0.41, share_above: 0.59,
  spread: 4.07, flag: true, flag_text: "Unstable slope: …", few_windows_text: "", basis: BASIS };
const INFL = { date: "2026-11-05", cooks_d: 0.2739, threshold: 0.0159, n_above: 18, beta_without: -0.0801,
  t_without: -1.65, label: "sensitivity, not a corrected estimate", basis: BASIS,
  t_note: "the t without those rows is Newey–West on the remaining rows, treated as consecutive" };

test("the influence line names its basis with a Dimson lag, and nothing without one", () => {
  const s = stabilityLines(STAB, INFL, 3);
  assert.equal(s.line2, "Largest influence: 2026-11-05 (Cook's D 0.274 against 4/N = 0.016); β̂ without the 18 rows " +
    `above 4/N: −0.080 (Newey–West t −1.65): sensitivity, not a corrected estimate (${BASIS})`);
  assert.ok(!stabilityLines(STAB, { ...INFL, basis: "" }, 3).line2.endsWith(")"));
  assert.ok(!/(?<!\w)-\d/.test(s.line2));
});

test("the weekly window reads 26-row; the drawer gives the three windows and the t's basis", () => {
  const s = stabilityLines({ ...STAB, window: 26, W: 27, J: 2, flag: false, few_windows_text: "Too few independent windows (2) to judge stability.", basis: "" }, null);
  assert.ok(s.line1.startsWith("Rolling 26-row β̂: ") && s.few === "Too few independent windows (2) to judge stability.");
  assert.ok(STABILITY_METHOD.includes("(63 rows daily, 26 weekly, 24 monthly)"));
  assert.ok(STABILITY_METHOD.includes("the t without those rows is Newey–West on the remaining rows, treated as consecutive"));
});
