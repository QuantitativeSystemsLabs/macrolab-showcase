// Decision 183 (brief l3-rolling): the Rolling betas section's pure parts.
import test from "node:test";
import assert from "node:assert/strict";
import { rollingQuery, rollingLines } from "../../static/js/factors_rolling.js";

const l32 = { ex: "ZN", fs: ["equity", "real_yield"], frows: "shared", hon: true,
              rows: [{ code: "MES", kind: "c", side: "long", size: 2 }] };

test("the query: the instrument, or the book, with the page's factor set and sample", () => {
  const q = new URLSearchParams(rollingQuery("window=252&freq=daily&cl=false&excl=2020-01-01,2020-02-01,ALL,x", l32,
    { target: "instrument", freq: "weekly", window: 126 }));
  assert.equal(q.get("series"), "ZN");
  assert.equal(q.get("fs"), "equity,real_yield");
  assert.equal(q.get("freq"), "weekly");
  assert.equal(q.get("window"), "26");                       // weekly windows are 26 rows
  assert.equal(q.get("cl"), "false");
  assert.equal(q.getAll("excl").length, 1);
  assert.equal(q.get("hyp"), null);
  const b = new URLSearchParams(rollingQuery("", l32, { target: "book", freq: "daily", window: 63 }));
  assert.equal(b.get("hyp"), "MES:c:long:2");
  assert.equal(b.get("window"), "63");
  assert.equal(b.get("series"), null);
});

test("the lines: one per factor, hidden ones left out, bands kept", () => {
  const data = { betas: { equity: { name: "Equity", unit: "% per %", beta: [1, 2], lo: [0, 1], hi: [2, 3] },
                          oil: { name: "Oil", unit: "% per %", beta: [0.1, 0.2], lo: null, hi: null } } };
  const all = rollingLines(data);
  assert.deepEqual(all.map((l) => l.key), ["equity", "oil"]);
  assert.deepEqual(all[0].lo, [0, 1]);
  assert.equal(all[1].lo, null);
  assert.deepEqual(rollingLines(data, new Set(["equity"])).map((l) => l.key), ["oil"]);
});
