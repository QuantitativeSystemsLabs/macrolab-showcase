// Decision 156: the Trend preset, the TSMOM tick box's availability, the data line's trigger and the correlation table.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { MODELS, modelButtons, trendUnavailable, usesTrend, trendCorrHtml, CORR_LABEL } from "../../static/js/trend_lab1.js";

const SENT = "TSMOM factor not built on this machine: run `import-futures --rebuild-tsmom`";
const cat = (available) => [{ id: "spy" }, { id: "tsmom", available, unavailable: available ? null : SENT }];

test("156(2): the Trend preset beside the existing models, which stay first", () => {
  assert.deepEqual(MODELS.map((m) => m[0]).slice(0, 6), ["one", "macro", "hm", "tm", "trend", "trend_aqr"]);   // 158 adds trend_aqr; 164 the FF presets
  const html = modelButtons(cat(true), { model: "one" });
  assert.match(html, /data-model="trend" aria-pressed="false">Trend \(12-futures TSMOM proxy\)</);
  assert.match(html, /data-model="one" aria-pressed="true"/);
});

test("156(6): absent factor: the preset disabled with the sentence", () => {
  assert.equal(trendUnavailable(cat(false)), SENT);
  assert.equal(trendUnavailable(cat(true)), "");
  assert.match(modelButtons(cat(false), { model: "one" }), /data-model="trend" aria-pressed="false" disabled title="TSMOM factor not built/);
});

test("156(6): the data line follows the model", () => {
  assert.equal(usesTrend({ model: "trend", factors: [] }), true);
  assert.equal(usesTrend({ model: "macro", factors: ["spy", "tsmom"] }), true);
  assert.equal(usesTrend({ model: "macro", factors: ["spy"] }), false);
  assert.equal(usesTrend({ model: "one", factors: ["tsmom"] }), false);
});

test("156(5): the correlation table", () => {
  const html = trendCorrHtml({ trend_correlations: { label: CORR_LABEL, rows: [{ name: "S&P 500 (SPY)", corr: -0.1528 }] } });
  assert.match(html, /correlation with TSMOM \(same rows\)/);
  assert.match(html, /<td class="num">−0\.153<\/td>/);
  assert.equal(trendCorrHtml({ trend_correlations: null }), "");
  const page = readFileSync(fileURLToPath(new URL("../../static/index.html", import.meta.url)), "utf8");
  assert.ok(page.includes('id="rg-trend-corr"') && page.includes('id="rg-trend-note"'));
});
