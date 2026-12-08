// Decision 210: the shared picker's pure helpers and the bulk import's table helpers.
import { test } from "node:test";
import assert from "node:assert/strict";
import { searchItems, parsePaste, resolvePaste, groupOptions, chipsLayout, pasteSentence } from "../../static/js/picker_core.js";
import { looksLong, bulkCells, bulkReady } from "../../static/js/import_core.js";
import { topWeights, topContributions, inputsStartingAfter } from "../../static/js/portfolio_core.js";

const ITEMS = [
  { key: "eq-msft", label: "MSFT", name: "Microsoft", type: "stock", sector: "Technology" },
  { key: "eq-nvda", label: "NVDA", name: "NVIDIA", type: "stock", sector: "Semiconductors" },
  { key: "ES", label: "ES", name: "E-mini S&P 500", type: "future", sector: "" },
  { key: "spy", label: "SPY", name: "SPDR S&P 500 ETF", type: "etf", sector: "" },
  { key: "im-fund", label: "FUND", name: "My fund", type: "imported", sector: "" },
];

test("210(1): search by ticker, name, type or sector; the exact ticker first", () => {
  assert.deepEqual(searchItems(ITEMS, "es").shown.map((i) => i.key)[0], "ES");
  assert.deepEqual(searchItems(ITEMS, "semicond").shown.map((i) => i.key), ["eq-nvda"]);
  assert.deepEqual(searchItems(ITEMS, "stock").shown.map((i) => i.key), ["eq-msft", "eq-nvda"]);
  assert.deepEqual(searchItems(ITEMS, "s&p 500").shown.map((i) => i.key).sort(), ["ES", "spy"]);
  assert.equal(searchItems(ITEMS, "").total, 5);
  assert.equal(searchItems(ITEMS, "", 2).shown.length, 2);
  assert.deepEqual(searchItems(ITEMS, "", 50, new Set(["ES"])).shown.map((i) => i.key).includes("ES"), false);
});

test("210(1): a pasted list: any separator, case ignored, unmatched named", () => {
  assert.deepEqual(parsePaste("msft, NVDA;es\tfoo\nmsft"), ["msft", "NVDA", "es", "foo"]);
  const r = resolvePaste(parsePaste("msft nvda zzz es"), ITEMS);
  assert.deepEqual(r, { keys: ["eq-msft", "eq-nvda", "ES"], unmatched: ["zzz"] });
  assert.equal(pasteSentence(3, ["zzz"]), "Added 3 series. Not found: zzz.");
  assert.equal(pasteSentence(2, []), "Added 2 series.");
});

test("210(1): groups in one click: types, sectors, a saved book, a saved list", () => {
  const g = groupOptions(ITEMS, { groups: [{ type: "stock", label: "All stocks" }, { type: "fund", label: "All funds and ETFs" },
    { type: "factor", label: "All factors" }], books: [{ id: "b", name: "Book", keys: ["ES", "zzz"] }],
    lists: [{ id: "l", name: "Mine", keys: ["eq-msft"] }] });
  const by = Object.fromEntries(g.map((x) => [x.id, x.keys]));
  assert.deepEqual(by["type:stock"], ["eq-msft", "eq-nvda"]);
  assert.deepEqual(by["type:fund"], ["spy"]);
  assert.equal(by["type:factor"], undefined);
  assert.deepEqual(by["sector:Technology"], ["eq-msft"]);
  assert.deepEqual(by["book:b"], ["ES"]);
  assert.deepEqual(by["list:l"], ["eq-msft"]);
});

test("210(1): chips fold to +N more past 24", () => {
  const sel = Array.from({ length: 30 }, (_, i) => `k${i}`);
  assert.deepEqual(chipsLayout(sel).more, 6);
  assert.equal(chipsLayout(sel).shown.length, 24);
  assert.equal(chipsLayout(sel, 24, true).more, 0);
});

test("210(4): a long file is told by its ticker column; the bulk table's cells", () => {
  assert.equal(looksLong("date,ticker,close"), true);
  assert.equal(looksLong("\uFEFFDate;Symbol;Return"), true);
  assert.equal(looksLong("date,close,volume"), false);
  const c = bulkCells({ file: "a.csv", ticker: "AAA", rows: 10, first: "2024-01-02", last: "2024-01-16", frequency: "daily",
    input: "price", warning: "", refused: 1, needs: [] });
  assert.equal(c.what, "AAA (a.csv)");
  assert.equal(c.warning, "1 row refused");
  assert.equal(bulkReady({ needs: ["choose the day order"] }), false);
  assert.equal(bulkReady({ error: "x" }), false);
});

test("210(3): above 30 inputs the 25 largest and two folded bands; at 30 or fewer every input", () => {
  const keys = Array.from({ length: 40 }, (_, i) => `k${i}`);
  const w = [keys.map((_, i) => (i % 2 ? -1 : 1) * (i + 1) / 1000)];
  const j = { config: { inputs: keys }, weights: w, weight_order: keys.slice().reverse() };
  const v = topWeights(j, keys, false);
  assert.equal(v.keys.length, 27);
  assert.equal(v.folded, 15);
  const rest = keys.slice(0, 15).map((_, i) => w[0][i]);
  assert.ok(Math.abs(v.weights[0][25] - rest.filter((x) => x > 0).reduce((a, b) => a + b, 0)) < 1e-15);
  assert.ok(Math.abs(v.weights[0][26] - rest.filter((x) => x < 0).reduce((a, b) => a + b, 0)) < 1e-15);
  assert.equal(topWeights(j, keys, true).keys.length, 40);
  const small = { config: { inputs: keys.slice(0, 30) }, weights: [w[0].slice(0, 30)], weight_order: keys.slice(0, 30) };
  assert.equal(topWeights(small, keys.slice(0, 30)).weights, small.weights);
  const rows = keys.map((k) => ({ key: k }));
  assert.equal(topContributions(rows, j.weight_order).rows.length, 25);
  assert.equal(topContributions(rows, j.weight_order).rows[0].key, "k39");
  assert.equal(topContributions(rows.slice(0, 30), j.weight_order).hidden, 0);
  assert.deepEqual(inputsStartingAfter(["a", "b", "c"], { a: "2000-01-01", b: "2010-05-01", c: null }, "2005-12-31"), ["b"]);
});
