// Decision 212: the torture suite's browser-side checks. The shared picker at the scale of a stranger's store (search
// under 200 ms and a pasted list of 1,000 tickers under 2 s, over 3,000 items), and the text scrub's twin cases (the
// same inputs and outputs as macrolab/public_text.py, tests/torture/test_torture_invariants.py).
import { test } from "node:test";
import assert from "node:assert/strict";
import { searchItems, parsePaste, resolvePaste, chipsLayout } from "../../static/js/picker_core.js";
import { publicText } from "../../static/js/public_text.js";

const SECTORS = ["Technology", "Financials", "Health care", "Energy", "Utilities", "Industrials"];
const ITEMS = [];
for (let i = 0; i < 3000; i++) {
  const t = `S${String(i).padStart(4, "0")}`;
  ITEMS.push({ key: `eq-${t.toLowerCase()}`, label: t, name: `Synthetic company ${i} holdings`, type: "stock",
               sector: SECTORS[i % SECTORS.length] });
}

function timed(fn) {
  const t0 = performance.now();
  const out = fn();
  return [out, performance.now() - t0];
}

test("212(3): picker search over 3,000 items under 200 ms, for every kind of query", () => {
  for (const q of ["s", "S0999", "synthetic", "health", "company 2", "zzz-no-match", "", "名前💥", "a".repeat(500)]) {
    const [r, ms] = timed(() => searchItems(ITEMS, q));
    assert.ok(ms < 200, `${q.slice(0, 20)}: ${ms.toFixed(1)} ms`);
    assert.ok(r.shown.length <= r.total);
  }
  assert.equal(searchItems(ITEMS, "S0999").shown[0].key, "eq-s0999");     // the exact ticker first
});

test("212(3): a pasted list of 1,000 tickers resolves under 2 s; unmatched named; chips stay short", () => {
  const text = ITEMS.slice(0, 1000).map((i) => i.label.toLowerCase()).join(", ") + "\nNOPE1 NOPE2";
  const [r, ms] = timed(() => resolvePaste(parsePaste(text), ITEMS));
  assert.ok(ms < 2000, `${ms.toFixed(0)} ms`);
  assert.equal(r.keys.length, 1000);
  assert.deepEqual(r.unmatched, ["NOPE1", "NOPE2"]);
  const lay = chipsLayout(r.keys);
  assert.ok(lay.shown.length < 50 && lay.more === 1000 - lay.shown.length);
});

test("212(5): the text scrub's twin cases (as macrolab/public_text.py)", () => {
  const cases = [
    ["Kept (decisions 12, 13 and 14).", "Kept."],
    ["The factor. Decision 156: the factor.", "The factor. The factor."],
    ["A note (register 13.41, 13.57; decision 179).", "A note."],
    ["The 2s10s slope (13 and 14 years).", "The 2s10s slope (13 and 14 years)."],
    ["Plain words with no reference.", "Plain words with no reference."],
  ];
  for (const [inp, out] of cases) assert.equal(publicText(inp), out);
  for (const [inp] of cases) assert.equal(publicText(publicText(inp)), publicText(inp));
});
