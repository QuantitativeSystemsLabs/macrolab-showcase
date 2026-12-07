// Decision 158(2): the AQR preset and tick box: monthly only, disabled with the sentence in a daily view or when the
// file is not imported; the data line's trigger; the AQR correlation table.
import { test } from "node:test";
import assert from "node:assert/strict";
import { MODELS, modelButtons, aqrUnavailable, usesAqr, trendCorrHtml, AQR_DAILY } from "../../static/js/trend_lab1.js";

const MISSING = "AQR TSMOM not imported on this machine: run `import-aqr-tsmom --from-dir sources/private/raw/aqr/`";
const cat = (available) => [{ id: "tsmom", available: true },
  { id: "aqr_tsmom", available, unavailable: available ? null : MISSING, daily_text: AQR_DAILY }];

test("158(2): the AQR preset after the existing ones", () => {
  assert.deepEqual(MODELS[5], ["trend_aqr", "Trend (AQR TSMOM, monthly)"]);              // 164 adds the FF presets after it
  assert.equal(AQR_DAILY, "AQR TSMOM is monthly: switch to the Monthly view");
});

test("158(2): disabled in a daily view, enabled monthly, disabled when not imported", () => {
  assert.equal(aqrUnavailable(cat(true), "daily"), AQR_DAILY);
  assert.equal(aqrUnavailable(cat(true), "monthly"), "");
  assert.equal(aqrUnavailable(cat(false), "monthly"), MISSING);
  assert.match(modelButtons(cat(true), { model: "one" }, "daily"),
    /data-model="trend_aqr" aria-pressed="false" disabled title="AQR TSMOM is monthly: switch to the Monthly view"/);
  assert.match(modelButtons(cat(true), { model: "trend_aqr" }, "monthly"), /data-model="trend_aqr" aria-pressed="true">/);
});

test("158(2): the data line follows the model; the AQR correlation table", () => {
  assert.equal(usesAqr({ model: "trend_aqr" }), true);
  assert.equal(usesAqr({ model: "macro", factors: ["spy", "aqr_tsmom"] }), true);
  assert.equal(usesAqr({ model: "trend" }), false);
  const html = trendCorrHtml({ aqr_correlations: { label: "correlation with AQR TSMOM (same rows)", rows: [{ name: "S&P 500 (SPY)", corr: -0.163 }] } }, "aqr_correlations");
  assert.match(html, /AQR TSMOM's overlap/);
  assert.match(html, /id="rg-aqr-corr-table"/);
  assert.match(html, /−0\.163/);
});
