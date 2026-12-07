// Decision 155: the trend chart's toggles, swatches and statistic labels; Geometry L within the room.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { TOGGLES, VARIANT, swatch, STAT_HEADERS, trendChartSvg, statRows, ROLL_LABEL } from "../../static/js/factors_trend.js";
import { geoWidth } from "../../static/js/factors_geometry.js";

const html = readFileSync(fileURLToPath(new URL("../../static/factors.html", import.meta.url)), "utf8");

test("155(4): a swatch per toggle, the variant dashed and distinguishable", () => {
  assert.deepEqual(TOGGLES, ["Equity", "Rates", "FX", "Commodities", "TSMOM_IE"]);
  for (const k of TOGGLES) {
    assert.ok(swatch(k) && swatch(k).colour, k);
    assert.ok(html.includes(`data-swatch="${k}"`) && html.includes(`data-sector="${k}"`), k);
  }
  assert.ok(swatch(VARIANT).dash && !swatch("Equity").dash);
  const t = { dates: ["2026-11-26", "2026-11-27"], series: { TSMOM: [0.01, 0.02], TSMOM_IE: [0.0, 0.01] },
    stats: { TSMOM: { n: 2, ann_return: 0.1, ann_vol: 0.2, sharpe: 0.5, max_drawdown: -0.1 },
      TSMOM_IE: { n: 2, ann_return: 0.05, ann_vol: 0.25, sharpe: 0.3, max_drawdown: -0.2 } } };
  assert.match(trendChartSvg(t, [VARIANT], 400), /data-key="TSMOM_IE"[^>]*stroke-dasharray="6 4"/);
  assert.equal(statRows(t, [VARIANT])[1].cells[0], "TSMOM (instrument-equal), a variant");
  assert.equal(statRows(t, [])[0].cells[0], "TSMOM (12 futures, sector-equal)");
});

test("155(3), (5): the labels as computed; the roll label", () => {
  assert.deepEqual(STAT_HEADERS, ["Series", "CAGR (%)", "Volatility, annualised √252 (%)",
    "Sharpe (arithmetic mean × 252 / annualised volatility; excess return, no T-bill subtraction)",
    "Max drawdown, compounded (%)", "N"]);
  assert.equal(ROLL_LABEL, "estimated next roll (median lead over the last 8 rolls)");
});

test("155(6): Geometry L within the room at 375 px; at least 560 px when the room allows", () => {
  assert.equal(geoWidth("L", 335), 335);
  assert.ok(geoWidth("L", 1200) >= 560);
});
