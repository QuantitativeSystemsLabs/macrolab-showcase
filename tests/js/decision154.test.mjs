// Decision 154(5): the CTA trend state card's pure helpers.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { retCell, compositeBar, trendRows, triggerRows, cumulative, trendChartSvg, statRows } from "../../static/js/factors_trend.js";

const html = readFileSync(fileURLToPath(new URL("../../static/factors.html", import.meta.url)), "utf8");

const fam = (key, R, comp, flip = { r_star: -0.004, direction: "below", price: 7277.1 }) => ({
  key, last_date: "2026-11-27", sigma: 0.19, reference_weight: comp * 0.1 / 0.19, vol_change_21d: -0.05,
  horizons: { "1M": { R: R[0], z: 1, s: 0.5, flip }, "3M": { R: R[1], z: 1, s: 0.5, flip }, "12M": { R: R[2], z: 1, s: 0.5, flip } },
  alignment: { text: "1 long, 2 short" }, composite: comp, next_roll: { due: false, held: "2026-12", expected: "2026-12-15", note: "estimated" } });

test("154(5): Table 1: sector rows first, then the families by sector, arrows and the composite bar", () => {
  const m = { families: [fam("ES", [-0.061, -0.0619, 0.0354], -0.259), fam("CL", [-0.18, 0.077, 0.75], 0.1)],
    sectors: [{ sector: "Equity", members: ["ES", "NQ"], count: 1, composite: -0.259, alignment: "short" },
      { sector: "Commodities", members: ["CL", "GC"], count: 1, composite: 0.1, alignment: "long" }] };
  const rows = trendRows(m);
  assert.deepEqual(rows.map((r) => r.key), ["Equity", "Commodities", "ES", "CL"]);
  assert.equal(rows[2].cells[0].text, "▼ −6.1"); assert.equal(rows[2].cells[2].text, "▲ +3.5");
  const cb = compositeBar(-0.259);
  assert.equal(cb.side, "neg"); assert.equal(cb.text, "−0.26"); assert.ok(Math.abs(cb.half - 12.95) < 1e-12);
  assert.equal(compositeBar(2).half, 50); assert.equal(compositeBar(null), null);
  assert.equal(retCell({ R: null, reason: "fewer than 252 rows" }).title, "fewer than 252 rows");
  const t = triggerRows(m);
  assert.equal(t[0].cells[1], "19.0"); assert.equal(t[0].cells[4], "below −0.40% (7277.10)");
});

test("154(5): the chart, cumulative paths and the statistics rows", () => {
  assert.deepEqual(cumulative([0.1, null, -0.5]).map((x) => Math.round(x * 1000) / 1000), [0.1, 0.1, -0.45]);
  const t = { dates: ["2026-11-25", "2026-11-26", "2026-11-27"], series: { TSMOM: [0.01, -0.02, 0.005], Equity: [0.02, 0.01, null] },
    stats: { TSMOM: { n: 3, ann_return: 0.118, ann_vol: 0.199, sharpe: 0.66, max_drawdown: -0.166 },
      Equity: { n: 2, ann_return: -0.06, ann_vol: 0.44, sharpe: 0.09, max_drawdown: -0.36 } } };
  const svg = trendChartSvg(t, ["Equity"], 400);
  assert.ok(svg.includes('data-key="TSMOM"') && svg.includes('data-key="Equity"') && !svg.includes('data-key="Rates"'));
  assert.deepEqual(statRows(t, []).map((r) => r.cells), [["TSMOM (12 futures, sector-equal)", "+11.8", "19.9", "+0.66", "−16.6", "3"]]);
  assert.equal(statRows(t, ["Equity"]).length, 2);
});

test("154(5), amended by 161(1): the card is its own drawer after Regime; the triggers and the methodology in closed drawers", () => {
  const trend = html.slice(html.indexOf('<section id="trend"'), html.indexOf('<section id="data"'));
  for (const id of ["fx-trend", "fx-trend-table", "fx-trend-vol", "fx-trend-chart", "fx-trend-stats", "fx-trend-method", "fx-trend-sectors"]) {
    assert.ok(trend.includes(`id="${id}"`), id);
  }
  assert.ok(html.indexOf('id="fx-heat"') < html.indexOf('<section id="trend"'));
  assert.ok(!/<details[^>]*id="fx-trend-(vol|method)"[^>]*\bopen\b/.test(trend));
});
