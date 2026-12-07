// Decision 140(3): the stability readout and the influence line beside β̂ in every one-factor model (Lab 1's
// one-factor model on /fund; Lab 3's Regression model section with one regressor on /factors). Pure text helpers: every
// number is the API's (macrolab/regression.py stability(), influence()); signs through format.fmtNum (138(5)).
// Tested in Node (tests/js/decision140.test.mjs).

import { fmtNum } from "./format.js";

const finite = (x) => typeof x === "number" && Number.isFinite(x);
const pct = (x) => (finite(x) ? `${Math.round(x * 100)}%` : "—");

/** The Method drawer's definitions (140(3)). */
export const STABILITY_METHOD = "Stability readout (one-factor models): rolling windows of consecutive usable rows " +
  "(63 rows daily, 26 weekly, 24 monthly), each a plain least-squares fit with an intercept, its slope's standard error " +
  "√(s² / Σ(x − x̄)²) with s² = Σe² / (window − 2); W windows, J = ⌊N / window⌋ non-overlapping ones; spread = the " +
  "standard deviation of the W slopes ÷ their median standard error. The unstable-slope note shows when at least 20% " +
  "of windows lie on each side of 0, the spread is at least 2 and J is at least 8; below 8 independent windows, no " +
  "judgement is made. Largest influence: Cook's D of each row in the one-factor fit, against the 4/N reference; the " +
  "slope refitted without the rows above it is a sensitivity, never a corrected estimate; the t without those rows " +
  "is Newey–West on the remaining rows, treated as consecutive. With a Dimson lag the readout and the influence line " +
  "use the same-day one-factor fit on the same rows.";

/** Line 1 (descriptive), line 2 (sensitivity), and the flag or few-windows text; null without a readout. */
export function stabilityLines(stab, infl, digits = 4) {
  if (!stab || !finite(stab.W) || stab.W === 0) return null;
  const line1 = `Rolling ${stab.window}-row β̂: range [${fmtNum(stab.min, digits)}, ${fmtNum(stab.max, digits)}], ` +
    `median ${fmtNum(stab.median, digits)}; ${pct(stab.share_below)} of ${stab.W} windows below 0, ` +
    `${pct(stab.share_above)} above 0; spread ${fmtNum(stab.spread, 2)}× the typical sampling s.e.; ` +
    `${stab.J} non-overlapping windows` + (stab.basis ? ` (${stab.basis})` : "");
  let line2 = "";
  if (infl && infl.date) {
    line2 = `Largest influence: ${infl.date} (Cook's D ${fmtNum(infl.cooks_d, 3)} against 4/N = ` +
      `${fmtNum(infl.threshold, 3)}); β̂ without the ${infl.n_above} rows above 4/N: ` +
      `${fmtNum(infl.beta_without, digits)} (Newey–West t ${fmtNum(infl.t_without, 2)}): ${infl.label}` +
      (infl.basis ? ` (${infl.basis})` : "");                          // 141(2): the basis with a Dimson lag
  }
  return { line1, line2, flag: stab.flag ? stab.flag_text : "", few: stab.few_windows_text || "" };
}

/** The readout as HTML paragraphs in the caption style (the flag in the warning colour). */
export function stabilityHtml(stab, infl, digits = 4) {
  const s = stabilityLines(stab, infl, digits);
  if (!s) return "";
  const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return `<p class="caption stab-line">${esc(s.line1)}</p>` +
    (s.line2 ? `<p class="caption stab-line">${esc(s.line2)}</p>` : "") +
    (s.flag ? `<p class="caption stab-flag">${esc(s.flag)}</p>` : "") +
    (s.few ? `<p class="caption stab-few">${esc(s.few)}</p>` : "");
}
