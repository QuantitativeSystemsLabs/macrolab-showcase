// Brief guard-robust: the sweep leaves out file paths and addresses, keeps words around a slash.
import test from "node:test";
import assert from "node:assert/strict";
import { abbrevTokens, stripPaths } from "../../static/js/guard_tokens.js";

const GUIDE = String.raw`..\ai-systems\docs\AISystems_H001_NULL_TEST_GUIDE.md`;

test("a Windows file path gives no tokens", () => {
  assert.deepEqual(abbrevTokens(GUIDE), []);
  assert.deepEqual(abbrevTokens("The guide is not on this machine: " + GUIDE), []);
});

test("an address and a site path give no tokens", () => {
  assert.deepEqual(abbrevTokens("ht" + "tp://127.0.0.1:8000/fund"), []);
  assert.deepEqual(abbrevTokens("/research/h001"), []);
  assert.deepEqual(abbrevTokens("Open /ABC/DEF first"), []);
});

test("words around a slash stay swept", () => {
  assert.deepEqual(abbrevTokens("EUR/USD"), ["EUR", "USD"]);
  assert.deepEqual(abbrevTokens("a rate in bps/yr"), []);
});

test("a plain sentence keeps its tokens", () => {
  assert.deepEqual(abbrevTokens("The VaR and the HWM of the book."), ["VaR", "HWM"]);
  assert.equal(stripPaths(String.raw`VaR at C:\x\y and HWM`), "VaR at   and HWM");
});
