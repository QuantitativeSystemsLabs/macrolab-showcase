// Decision 211(3): served text names no internal reference: the page side (static/js/public_text.js). The same cases
// as tests/test_decision211.py checks against macrolab/public_text.py (that test also runs this module in Node).
import { test } from "node:test";
import assert from "node:assert/strict";
import { publicText, publicList } from "../../static/js/public_text.js";

test("211(3): references dropped, other text kept", () => {
  assert.equal(publicText("same date (decision 64(2)). Source: U.S."), "same date. Source: U.S.");
  assert.equal(publicText("Decision 43: a value is stale."), "A value is stale.");
  assert.equal(publicText("(1.0 = fully invested) (source: MacroLab, decision 203)"), "(1.0 = fully invested) (source: MacroLab)");
  assert.equal(publicText("3 years (756)"), "3 years (756)");
  assert.equal(publicText("tear sheets (Lab 1)"), "tear sheets");
  assert.equal(publicText("shared, AI Systems register 13.41, 13.57; decision 179."), "shared.");
  assert.equal(publicList("decision 37"), "");
  assert.equal(publicList("ECB yield curve methodology; decision 102(5)"), "ECB yield curve methodology");
});
