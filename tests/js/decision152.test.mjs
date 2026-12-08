// Decision 152: the decision 151 answers on /factors.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { activeBook, chainParts, chainText, breakdownRows, emptyText, MARK, NO_BOOK } from "../../static/js/factors_chain.js";
import { modelSummary } from "../../static/js/factors_l32_core.js";
import { encodeState, decodeState, defaults } from "../../static/js/factors_core.js";

const html = readFileSync(fileURLToPath(new URL("../../static/factors.html", import.meta.url)), "utf8");

test("152(1) as amended by register 13.58: no hypothetical rows is no book; the strip reads dashes", () => {
  assert.equal(chainText(chainParts(activeBook({ hon: false, rows: [] }, null), null, null, null, 0)),
    "Book: — → Exposure: — → Stress: — → VaR 95%: —");
  assert.equal(activeBook({ hon: false, rows: [] }, null).empty, NO_BOOK);
});

test("152(2)-(3): breakdown rows carry both columns, ‡ exactly where they differ by $0.005 or more", () => {
  const bd = { rows: [
    { factor: "equity", name: "Equity", unit: "% return", kind: "shock", move: -10, exposure_usd: 750.12, book_exposure_usd: 434.74, pnl_usd: -7501.2 },
    { factor: "dollar", name: "Dollar", unit: "% return", kind: "implied", move: 1, exposure_usd: -21.6, book_exposure_usd: -21.604, pnl_usd: -21.6 },
    { factor: "oil", name: "Oil", unit: "% return", kind: "shock", move: -20, exposure_usd: 256.02, book_exposure_usd: 256.03, pnl_usd: -5120.4 }] };
  const rows = breakdownRows(bd);
  assert.deepEqual(rows.map((r) => r.marked), [true, false, true]);
  assert.equal(MARK, "‡");
  assert.ok(rows.every((r) => r.kind !== "adjustment"));
});

test("152(5): the window and frequency sit in the bar; the collapsed row names them; the address form is unchanged", () => {
  const bar = html.slice(html.indexOf('id="fx-modelbar"'), html.indexOf("</section>", html.indexOf('id="fx-modelbar"')));
  for (const id of ["fx-window", "fx-window-days", "fx-from", "fx-to", "fx-ex-series", "fx-fs-boxes", "fx-fs-rows"]) {
    assert.ok(bar.includes(`id="${id}"`), id);
    assert.equal(html.split(`id="${id}"`).length, 2, id);
  }
  assert.ok(bar.includes('name="fx-freq"'));
  // 209(4): three groups, Book, Risk model (the factor set), Instrument and window (instrument, window, frequency)
  assert.ok(bar.indexOf('id="fx-fs-boxes"') < bar.indexOf('id="fx-ex-series"') && bar.indexOf('id="fx-ex-series"') < bar.indexOf('id="fx-window"')
    && bar.indexOf('id="fx-window"') < bar.indexOf('name="fx-freq"'));
  assert.equal(modelSummary("NQ", ["equity"], { window: 252, freq: "daily", from: "", to: "" }), "Model: NQ · 1 of 7 · 252d daily");
  assert.equal(modelSummary("NQ", ["equity"], { window: 252, freq: "weekly", from: "2025-12-01", to: "2026-11-27" }),
    "Model: NQ · 1 of 7 · 2025-12-01 to 2026-11-27 weekly");
  const s = { ...defaults(), window: 60, freq: "weekly" };
  const p = new URLSearchParams(encodeState(s));
  assert.equal(p.get("window"), "60"); assert.equal(p.get("freq"), "weekly");
  assert.equal(decodeState(`?${p}`).freq, "weekly");
});
