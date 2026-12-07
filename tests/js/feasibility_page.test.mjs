// Decision 186(1): the feasibility page's formulas each define every symbol in their "Where:" list (decision 172(6)),
// and the query string leaves empty optional fields out.
import { test } from "node:test";
import assert from "node:assert/strict";
import { FORMULAS, SHARPE_FORMULA, query, INPUTS } from "../../static/js/feasibility.js";
import { missingSymbols } from "../../static/js/where.js";

test("every feasibility formula defines its symbols", () => {
  for (const f of [...FORMULAS, SHARPE_FORMULA]) {
    assert.deepEqual(missingSymbols(f.tex, f.where.map((w) => w.tex)), [], f.tex);
  }
});

test("the design effect is never the two-letter token", () => {
  for (const f of [...FORMULAS, SHARPE_FORMULA]) assert.ok(!/\bDE\b/.test(f.tex), f.tex);
  for (const [, label] of INPUTS) assert.ok(!/\bDE\b/.test(label), label);
});

test("the query leaves empty optional fields out", () => {
  const q = new URLSearchParams(query({ E: "0.1", sigma: "1.56", n: "150", years: "5", k: "4", de: "1.2", alpha: "0.05",
    power: "0.8", Et: "", mbar: " " }));
  assert.equal(q.get("E"), "0.1");
  assert.equal(q.has("Et"), false);
  assert.equal(q.has("mbar"), false);
});
