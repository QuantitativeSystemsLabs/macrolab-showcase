// Decision 198 (brief equity-book): the page's model switch, its queries and address, and the book's measure rows.
import { test } from "node:test";
import assert from "node:assert/strict";
import * as core from "../../static/js/factors_l32_core.js";
import { exposureRows, betaRows, sectorRows, liquidityRows, liquidityLine, modelBasedRows, episodeRows } from
  "../../static/js/factors_book.js";

test("198(1): a model switch swaps the factor list and presets; Macro restores today's", () => {
  core.setRiskModel({ key: "ff3", factors: [{ key: "mkt_rf" }, { key: "smb" }, { key: "hml" }],
    presets: { mkt_rf: -10, smb: -3, hml: -3 } });
  assert.deepEqual(core.FACTOR_KEYS, ["mkt_rf", "smb", "hml"]);
  assert.deepEqual(core.PRESETS, { mkt_rf: -10, smb: -3, hml: -3 });
  assert.deepEqual([...core.PAGE_FS], ["mkt_rf", "smb", "hml"]);
  assert.deepEqual(core.sanitizeFs(["equity"]), ["mkt_rf", "smb", "hml"]);       // a Macro factor is not in FF3
  assert.equal(core.ACTIVE_MODEL, "ff3");
  core.setRiskModel({ key: "macro" });
  assert.deepEqual(core.FACTOR_KEYS, [...core.MACRO_KEYS]);
  assert.deepEqual([...core.PAGE_FS], ["equity"]);
});

test("198(1): queries name the model; Macro is not named; the series query only names a chosen model", () => {
  core.setRiskModel({ key: "macro" });
  const s = { ...core.l32Defaults(), hon: true, rows: [{ code: "msft", kind: "sh", side: "long", size: 150 }] };
  assert.ok(!new URLSearchParams(core.exposureQuery("", s)).has("model"));
  core.setRiskModel({ key: "carhart", factors: [{ key: "mkt_rf" }], presets: { mkt_rf: -10 } });
  assert.equal(new URLSearchParams(core.exposureQuery("", s)).get("model"), "carhart");
  assert.ok(!new URLSearchParams(core.seriesQuery(s)).has("model"));
  assert.equal(new URLSearchParams(core.seriesQuery({ ...s, rm: "etf" })).get("model"), "etf");
  assert.equal(new URLSearchParams(core.varQuery("", { ...s, frac: true })).get("frac"), "1");
  const b = new URLSearchParams(core.bookQuery("", { ...s, blume: true, part: 10 }));
  assert.equal(b.get("blume"), "1"); assert.equal(b.get("part"), "10");
  core.setRiskModel({ key: "macro" });
});

test("198(2): shares rows are valid rows; the address carries the model, a named book and the settings", () => {
  assert.deepEqual(core.validRow({ code: "brk.b", kind: "sh", side: "long", size: 2.5 }),
    { code: "brk.b", kind: "sh", side: "long", size: 2.5 });
  const s = { ...core.l32Defaults(), rm: "sector", book: "my-book", frac: true, blume: true, part: 15,
    rows: [{ code: "ES", kind: "c", side: "long", size: 2 }] };
  const p = core.encodeL32(s);
  assert.equal(p.get("book"), "my-book"); assert.ok(!p.has("hyp"));            // a named book travels by identifier
  const back = core.decodeL32("?" + p.toString());
  assert.equal(back.rm, "sector"); assert.equal(back.book, "my-book");
  assert.equal(back.frac, true); assert.equal(back.blume, true); assert.equal(back.part, 15);
});

test("198(3): the measure rows read as numbers, never null or NaN", () => {
  const m = { account_usd: 10000, exposure: { long_usd: 700, short_usd: -300, gross_usd: 1000, net_usd: 400, long: 0.07,
    short: -0.03, gross: 0.1, net: 0.04 }, beta: { beta_adjusted_net_usd: 750, beta_adjusted_net: 0.075, basis: "raw",
    left_out: [{ key: "C", label: "C", reason: "too few rows" }],
    rows: [{ key: "A", label: "A", notional_usd: 600, beta: 1.5, rows: 252, beta_usd: 900 },
      { key: "C", label: "C", notional_usd: 100, beta: null, rows: 30, reason: "too few rows" }] },
    sectors: [{ sector: "Equity", gross_usd: 1000, net_usd: 400, gross_share: 1, keys: ["A"] }],
    concentration: { top10_share: 1, largest_share: 0.6, largest: "A" },
    liquidity: { participation: 0.2, rows: [{ key: "A", label: "A", notional_usd: 600, adv_usd: 1000, days: 3 },
      { key: "B", label: "B", notional_usd: -300, adv_usd: null, days: null, reason: "no volume stored" }],
      slowest: { label: "A", days: 3 }, share_within: { 1: 0.333, 5: 1, 10: 1 }, no_volume: [{ key: "B", label: "B" }] } };
  const all = JSON.stringify([exposureRows(m), betaRows(m), sectorRows(m), liquidityRows(m), liquidityLine(m)]);
  assert.ok(!/null|undefined|NaN/.test(all), all);
  assert.equal(betaRows(m)[1].cells[2], "too few rows");
  assert.match(liquidityLine(m), /Slowest holding: A, 3\.0 days/);
  assert.match(liquidityLine(m), /No volume stored: B/);
  assert.deepEqual(modelBasedRows(null), []);
});

test("198(5): episode rows show the figures or the refusal sentence", () => {
  const j = { episodes: [{ key: "2020", name: "February–March 2020", from: "2020-02-19", to: "2020-03-23",
    factor: { computed: true, total_usd: -100, worst_day_usd: -40, worst_day: "2020-03-16", max_fall_usd: -120 },
    direct: { computed: false, message: "Direct replay needs every holding's returns over the episode: covered 1 of 2 holdings, 75% of gross." } }] };
  const r = episodeRows(j)[0];
  assert.equal(r.cells[0], "February–March 2020");
  assert.match(r.cells[5], /^Direct replay needs/);
  assert.ok(!/null|undefined|NaN/.test(JSON.stringify(r.cells)));
});
