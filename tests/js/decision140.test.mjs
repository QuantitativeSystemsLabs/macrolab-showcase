// Decision 140, Part B: the stability readout's text (static/js/stability.js), the "One-factor β̂ (same rows)" column
// (factors_fit.coefficientRows) and the calendar's revised previous on two lines (calendar_core.previousLines).

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { stabilityLines, stabilityHtml, STABILITY_METHOD } from "../../static/js/stability.js";
import { coefficientRows } from "../../static/js/factors_fit.js";
import { previousLines, previousText } from "../../static/js/calendar_core.js";

const ASCII_MINUS = /(?<!\w)-\d/;
// ES on Δ Real yield alone, 252 days (27 Nov 2026, the stored data)
const STAB = { window: 63, n: 235, W: 173, J: 3, min: -0.16506, max: 0.04138, median: -0.08026, share_below: 0.9075,
  share_above: 0.0925, spread: 1.9457, flag: false, flag_text: "", few_windows_text: "Too few independent windows (3) to judge stability.", basis: "" };
const INFL = { date: "2026-11-20", cooks_d: 0.44306, threshold: 0.017021, n_above: 10, beta_without: -0.058519,
  t_without: -4.0957, label: "sensitivity, not a corrected estimate" };

test("the two readout lines and the few-windows text", () => {
  const s = stabilityLines(STAB, INFL);
  assert.equal(s.line1, "Rolling 63-row β̂: range [−0.1651, 0.0414], median −0.0803; 91% of 173 windows below 0, " +
    "9% above 0; spread 1.95× the typical sampling s.e.; 3 non-overlapping windows");
  assert.equal(s.line2, "Largest influence: 2026-11-20 (Cook's D 0.443 against 4/N = 0.017); β̂ without the 10 rows " +
    "above 4/N: −0.0585 (Newey–West t −4.10): sensitivity, not a corrected estimate");
  assert.equal(s.flag, "");
  assert.equal(s.few, "Too few independent windows (3) to judge stability.");
  for (const t of [s.line1, s.line2]) assert.ok(!ASCII_MINUS.test(t), t);
  assert.equal(stabilityLines(null, null), null);
  assert.equal(stabilityHtml(null, null), "");
});

test("the flag replaces the few-windows text; the Dimson basis is named", () => {
  const flagged = { ...STAB, J: 19, flag: true, flag_text: "Unstable slope: …", few_windows_text: "", basis: "on the same-day fit" };
  const s = stabilityLines(flagged, INFL);
  assert.equal(s.flag, "Unstable slope: …");
  assert.equal(s.few, "");
  assert.ok(s.line1.endsWith("19 non-overlapping windows (on the same-day fit)"));
  const html = stabilityHtml(flagged, INFL);
  assert.ok(html.includes('class="caption stab-flag"') && !html.includes("stab-few"));
  assert.ok(STABILITY_METHOD.includes("J = ⌊N / window⌋") && STABILITY_METHOD.includes("never a corrected estimate"));
});

test("the one-factor column: beta and t on the model's rows; none for α̂ or a lag row", () => {
  const j = { alpha: 0.01, alpha_se_nw: 0.01, alpha_t: 1,
    coefficients: [{ factor: "real_yield", symbol: "\\Delta RY_t", name: "Δ Real yield", beta: 0.0036, se_nw: 0.02, t: 0.17,
      unit: "% per bp", std_beta: 0.01, vif: 1.2, beta_uni: -0.0361, t_uni: -1.43 },
    { factor: "real_yield_lag1", symbol: "\\Delta RY_{t-1}", name: "Δ Real yield (lag 1)", beta: 0.01, se_nw: 0.02, t: 0.5,
      unit: "% per bp", std_beta: 0.01, vif: 1.1, beta_uni: null, t_uni: null }] };
  const rows = coefficientRows(j);
  assert.equal(rows[0].cells.at(-1), "—");
  assert.equal(rows[1].cells.at(-1), "−0.0361 (t −1.43)");
  assert.equal(rows[2].cells.at(-1), "—");
  assert.ok(readFileSync(new URL("../../static/js/factors.js", import.meta.url), "utf8").includes('"One-factor β̂ (same rows)"'));
});

test("the calendar's revised previous: two lines, the arrow on the first", () => {
  const e = { previous_text: "-134.9B", actual: { revision: { text: "-135.1B" } } };
  assert.deepEqual(previousLines(e), ["-134.9B →", "-135.1B"]);
  assert.equal(previousLines({ previous_text: "1.8%", actual: { revision: null } }), null);
  assert.equal(previousText(e), "-134.9B → -135.1B");                // the one-line text is unchanged (titles, tests)
  const src = readFileSync(new URL("../../static/js/calendar.js", import.meta.url), "utf8");
  assert.ok(src.includes('el("span", { class: "prev-line", text: lines[0] })'));
  assert.ok(readFileSync(new URL("../../static/css/calendar.css", import.meta.url), "utf8").includes(".prev-line { display: block; }"));
});
