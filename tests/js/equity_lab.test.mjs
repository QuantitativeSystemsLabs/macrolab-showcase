// Decision 191 (brief equity-lab): the Equity Lab's pure page logic.
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  LIB_COLUMNS, FORBIDDEN, filterRows, sortRows, allTags, tableHtml, stockModels, splitRows, largestRows, dollars,
  tickerFromHash, STOCK_MODEL_LABELS,
} from "../../static/js/equities_core.js";
import { stockRedirect } from "../../static/js/benchmarks.js";

const rows = [
  { ticker: "NVDA", name: "NVIDIA Corporation", tags: ["semis", "ai"], beta: 2.45, last: "2026-12-04", source: "yahoo" },
  { ticker: "MSFT", name: "Microsoft Corporation", tags: ["ai"], beta: 0.93, last: "2026-12-04", source: "yahoo" },
  { ticker: "GOOGL", name: "Alphabet Inc. Class A", tags: [], beta: null, last: "2026-12-03", source: "tradingview",
    status: "not stored on this machine (waits for the inbox)" },
];

test("no performance column in the library", () => {
  const keys = LIB_COLUMNS.map((c) => `${c.key} ${c.label}`.toLowerCase());
  for (const f of FORBIDDEN) assert.ok(!keys.some((k) => k.replace("beta", "").includes(f)), f);
  assert.deepEqual(LIB_COLUMNS.map((c) => c.key),
    ["ticker", "name", "exchange", "industry", "tags", "source", "basis", "first", "last", "rows", "stale", "beta"]);
});

test("search by ticker or name, filter by tag", () => {
  assert.deepEqual(filterRows(rows, { search: "micro" }).map((r) => r.ticker), ["MSFT"]);
  assert.deepEqual(filterRows(rows, { search: "googl" }).map((r) => r.ticker), ["GOOGL"]);
  assert.deepEqual(filterRows(rows, { tag: "ai" }).map((r) => r.ticker), ["NVDA", "MSFT"]);
  assert.deepEqual(allTags(rows), ["ai", "semis"]);
});

test("sort by any column, empty values last", () => {
  assert.deepEqual(sortRows(rows, "beta", 1).map((r) => r.ticker), ["MSFT", "NVDA", "GOOGL"]);
  assert.deepEqual(sortRows(rows, "beta", -1).map((r) => r.ticker), ["NVDA", "MSFT", "GOOGL"]);
  assert.deepEqual(sortRows(rows, "ticker", 1).map((r) => r.ticker), ["GOOGL", "MSFT", "NVDA"]);
});

test("the table shows a stock not stored here, and selection", () => {
  const html = tableHtml(rows, { selected: new Set(["MSFT"]) });
  assert.match(html, /not stored on this machine/);
  assert.match(html, /data-select="MSFT" checked/);
  assert.match(html, /href="#eq=NVDA"/);
});

test("300 stocks render quickly", () => {
  const many = Array.from({ length: 300 }, (_, i) => ({ ticker: `T${i}`, name: `Stock ${i}`, tags: [i % 2 ? "a" : "b"],
    beta: i / 100, last: "2026-12-04", source: "yahoo" }));
  const t0 = performance.now();
  const html = tableHtml(sortRows(filterRows(many, { tag: "a" }), "beta", -1));
  const ms = performance.now() - t0;
  assert.equal((html.match(/<tr data-ticker/g) || []).length, 150);
  assert.ok(ms < 500, `${ms} ms`);
  console.log(`300 stocks: filter, sort and table in ${ms.toFixed(1)} ms`);
});

test("timing models relabelled, trend models under More models", () => {
  const btn = (id, l) => `<button type="button" data-model="${id}" aria-pressed="false">${l}</button>`;
  const html = stockModels(btn("one", "One-factor") + btn("hm", "Henriksson-Merton market timing") +
    btn("tm", "Treynor-Mazuy market timing") + btn("trend", "Trend") + btn("trend_aqr", "Trend AQR"));
  assert.ok(html.includes(STOCK_MODEL_LABELS.hm) && html.includes(STOCK_MODEL_LABELS.tm));
  assert.ok(!html.includes("market timing"));
  const more = html.slice(html.indexOf("<details"));
  assert.ok(more.includes('data-model="trend"') && more.includes('data-model="trend_aqr"') && !more.includes(" open>"));
});

test("split, largest days, dollars, the address and the /fund redirect", () => {
  const s = splitRows({ rows: [{ name: "Market", share: 0.6 }, { name: "Size", share: -0.02 }], specific: 0.42, total: 1 });
  assert.ok(s.includes("−2.0%") && s.includes("42.0%") && s.includes("100.0%"));
  assert.ok(largestRows([{ date: "2026-01-02", residual: -0.05, in_sd: -3.1 }]).includes("−5.00%"));
  assert.equal(dollars(9.11e9), "$9.11 bn");
  assert.equal(tickerFromHash("#eq=brk.b"), "BRK.B");
  assert.equal(stockRedirect("#fund=stock-googl&view=daily"), "/research/equities#eq=GOOGL");
  assert.equal(stockRedirect("#fund=stock-brk-b"), "/research/equities#eq=BRK.B");
  assert.equal(stockRedirect("#fund=aqmix"), null);
});
