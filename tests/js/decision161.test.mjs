// Decision 161: the CTA trend card's sector rows, its drawer summary and the chart's sentence (from the payload).
import { test } from "node:test";
import assert from "node:assert/strict";
import { trendRows, sectorAlignment, trendSummary, chartSentence, SECTOR_CELL, SECTOR_CELL_TITLE } from "../../static/js/factors_trend.js";

const fam = (key, comp, text, date = "2026-11-27") => ({ key, composite: comp, last_date: date, alignment: { text },
  horizons: { "1M": { R: -0.06 }, "3M": { R: -0.06 }, "12M": { R: 0.03 } } });
const M = {
  families: [fam("ES", -0.26, "1 long, 2 short"), fam("NQ", -0.31, "1 long, 2 short", "2026-11-25")],
  sectors: [{ sector: "Equity", members: ["ES", "NQ"], count: 2, composite: -0.285, alignment: "short" },
    { sector: "Rates", members: ["ZT", "ZF", "ZN", "TN", "ZB", "UB"], count: 6, composite: 0.19, alignment: "long" },
    { sector: "FX", members: ["6E", "6B"], count: 0, composite: null, alignment: "—" },
    { sector: "Commodities", members: ["CL", "GC"], count: 2, composite: -0.23, alignment: "short" }],
  chart_text: { lead: "Cumulative return over the window (growth of 1, minus 1) of",
    series: { TSMOM: "the headline H", TSMOM_IE: "V: the same rule, equal weights", Equity: "Equity: the trend rule on ES and NQ only",
      Rates: "Rates: the trend rule on ZT, ZF, ZN, TN, ZB and UB only", FX: "FX: x", Commodities: "Commodities: y" } },
};

test("161(2): sector alignment words and the dot cell", () => {
  assert.equal(sectorAlignment(M.sectors[0]), "short (mean of 2)");
  assert.equal(sectorAlignment(M.sectors[1]), "long (mean of 6)");
  assert.equal(sectorAlignment(M.sectors[2]), "— (none)");
  const rows = trendRows(M);
  assert.equal(rows[0].alignment, "short (mean of 2)");
  assert.equal(rows.find((r) => r.key === "ES").alignment, "1 long, 2 short");
  assert.equal(SECTOR_CELL, "·");
  assert.match(SECTOR_CELL_TITLE, /mean of their composites/);
});

test("161(1): the drawer's summary from the payload's composites", () => {
  assert.equal(trendSummary(M), "Equity −0.28 · Rates +0.19 · FX — · Commodities −0.23 (as of 2026-11-27)");
  assert.equal(trendSummary({}), "no futures families imported");
});

test("161(6): the chart's sentence for the headline, a sector, the variant and two together", () => {
  assert.equal(chartSentence(M, []), "Cumulative return over the window (growth of 1, minus 1) of the headline H.");
  assert.equal(chartSentence(M, ["Rates"]),
    "Cumulative return over the window (growth of 1, minus 1) of the headline H; beside it, Rates: the trend rule on ZT, ZF, ZN, TN, ZB and UB only.");
  assert.match(chartSentence(M, ["TSMOM_IE"]), /beside it, V: the same rule, equal weights\.$/);
  assert.match(chartSentence(M, ["TSMOM_IE", "Equity"]), /beside it, Equity: the trend rule on ES and NQ only; V: the same rule, equal weights\.$/);
  assert.equal(chartSentence({}, []), "");
});
