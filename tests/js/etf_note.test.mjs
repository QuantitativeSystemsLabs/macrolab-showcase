// Decision 193(0): the ETF daily-only sentence shows only when the ETF model is chosen (as 192(8) for AQR's).
import test from "node:test";
import assert from "node:assert/strict";
import { etfNote, ETF_DAILY } from "../../static/js/trend_lab1.js";

const catalog = [{ id: "etf_presets", available: true }];

test("absent under every other model on monthly views", () => {
  for (const model of ["one", "macro", "hm", "tm", "trend", "trend_aqr", "ff3", "carhart", "ff5", "ff5mom"]) {
    assert.equal(etfNote(catalog, { model }, "monthly"), "", model);
  }
});

test("shown under the ETF model on a monthly view, not on a daily one", () => {
  assert.equal(etfNote(catalog, { model: "etf" }, "monthly"), ETF_DAILY);
  assert.equal(etfNote(catalog, { model: "etf" }, "daily"), "");
});

test("the not-downloaded sentence wherever the preset is listed", () => {
  const missing = [{ id: "etf_presets", available: false, unavailable: "ETF legs not downloaded" }];
  assert.equal(etfNote(missing, { model: "one" }, "monthly"), "ETF legs not downloaded");
  assert.equal(etfNote([], { model: "etf" }, "monthly"), "");
});
