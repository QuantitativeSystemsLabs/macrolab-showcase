// Decision 139, Part B: the plane's lag note in the readout (139(2)), the /fund and /calendar drawers closed on load
// with nothing remembered (139(5)(a)), the shared table rule (139(5)(b)) and the regime picker's "1-day move" (139(5)(d)).

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { planeRows } from "../../static/js/factors_read.js";
import { disclosure, forgetOpenState, STORE_KEY } from "../../static/js/disclosure.js";

const read = (p) => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");

test("the plane's readout shows the lag note only when the regressors hold Dimson lags", () => {
  const base = { theta_deg: 12, cos2_theta: 0.9, r2: 0.95, r2_full: 0.95, k: 7, partialled: true, n: 120, others: ["Dollar"],
    betas: [{ name: "Equity", unit: "% per %", beta: 0.5, t: 9 }, { name: "Gold", unit: "% per %", beta: 0.1, t: 1 }] };
  const note = "slopes are the same-day β̂ (lag 0); the table's Dimson sums add the lag-1 term";
  assert.deepEqual(planeRows({ ...base, lag_note: note }).rows.find(([l]) => l === "Dimson lags"), ["Dimson lags", note]);
  assert.ok(!planeRows({ ...base, lag_note: "" }).rows.some(([l]) => l === "Dimson lags"));
});

test("/fund and /calendar: drawers closed on load and nothing remembered (the /factors and /curves mechanism)", () => {
  for (const file of ["static/js/main.js", "static/js/calendar.js"]) {
    const src = read(file);
    assert.match(src, /forgetOpenState\(\);[^\n]*\n\s*initDisclosures\(document, null\);/, file);
    assert.ok(!/initDisclosures\(\);/.test(src), file);
  }
  // after forgetOpenState, a section once opened in this browser is drawn closed, and nothing is read from storage
  let reads = 0;
  const store = { getItem: () => { reads += 1; return JSON.stringify({ "fund-source": true }); }, setItem() {} };
  assert.ok(disclosure("fund-source", "Source", "x", store).includes(" open"));    // the old behaviour with a store
  forgetOpenState();
  globalThis.window = { localStorage: store };
  assert.ok(!disclosure("fund-source", "Source", "x").includes(" open"));
  assert.equal(reads, 1);
  delete globalThis.window;
  assert.equal(STORE_KEY, "macrolab.disclosures");
});

test("one shared table rule; no per-table full-width rule left", () => {
  assert.match(read("static/css/tearsheet.css"), /\ntable \{ display: block; width: max-content; max-width: 100%; overflow-x: auto; justify-self: start; \}/);
  for (const f of ["static/css/tearsheet.css", "static/css/curves.css", "static/css/factors.css", "static/css/calendar.css"]) {
    const css = read(f);
    for (const m of css.matchAll(/^([^{}\n]*table[^{}\n]*)\{([^}]*)\}/gm)) {
      assert.ok(!/(^|[;\s])width:\s*100%/.test(m[2]), `${f}: ${m[1].trim()} stretches to the full width`);
    }
  }
});

test("the regime picker reads \"1-day move\"; the full label is its title", () => {
  assert.ok(read("static/factors.html").includes(
    '<option value="1" title="1-day move (|return| × √252); not a volatility estimate">1-day move</option>'));
});
