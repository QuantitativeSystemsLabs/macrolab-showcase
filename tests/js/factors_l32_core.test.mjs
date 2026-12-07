// Decision 119 (L3-2a): /factors' exposure, hypothetical book and stress helpers (static/js/factors_l32_core.js).

import { test } from "node:test";
import assert from "node:assert/strict";

import { l32Defaults, sanitizeL32, validRow, encodeL32, decodeL32, stressQuery, bookExposureQuery, exposureQuery,
  PRESETS, MODE3 } from "../../static/js/factors_l32_core.js";

test("defaults: ES, hypothetical book off, mode 1 on Equity, the 119(7) presets and Mode 3 defaults", () => {
  const d = l32Defaults();
  assert.equal(d.ex, "NQ");                                        // 146(3)
  assert.equal(d.hon, false);
  assert.deepEqual(d.shocks, { equity: -10, real_yield: 50, breakeven: -25, slope: 25, dollar: 3, oil: -20, gold: -5 });
  assert.deepEqual([d.m, d.lam, d.rho], [MODE3.m, MODE3.lam, MODE3.rho]);
  assert.equal(encodeL32(d).toString(), "");
});

test("hypothetical rows: any positive size; contracts whole; no cap", () => {
  assert.deepEqual(validRow({ code: "ES", kind: "c", side: "long", size: 2000 }), { code: "ES", kind: "c", side: "long", size: 2000 });
  assert.equal(validRow({ code: "MES", kind: "c", side: "long", size: 1.5 }), null);
  assert.equal(validRow({ code: "ZN", kind: "usd", side: "short", size: 0 }), null);
  assert.deepEqual(validRow({ code: "ZN", kind: "usd", side: "short", size: 1e9 }).size, 1e9);
});

test("the address round-trips the book, the account values and the stress inputs; only non-defaults", () => {
  const s = { ...l32Defaults(), ex: "ZN", hon: true, rows: [{ code: "MES", kind: "c", side: "long", size: 2 },
    { code: "ZN", kind: "c", side: "short", size: 1 }], hacct: 100000, mode: 2, factors: ["real_yield"],
  shocks: { ...PRESETS, real_yield: 75 }, acct: 250000 };
  const q = encodeL32(s).toString();
  assert.equal(q, "ex=ZN&hon=1&hyp=MES%3Ac%3Along%3A2%2CZN%3Ac%3Ashort%3A1&hacct=100000&sm=2&sf=real_yield&sk=real_yield%3A75&acct=250000");
  assert.deepEqual(decodeL32("?" + q), sanitizeL32(s));
  assert.equal(decodeL32("?window=30"), null);
});

test("the API queries: the hypothetical rows only when on; mode 3 parameters only for mode 3", () => {
  const base = "window=252&freq=daily&cl=true";
  const off = { ...l32Defaults(), rows: [{ code: "ES", kind: "c", side: "long", size: 1 }] };
  assert.equal(new URLSearchParams(stressQuery(base, off)).get("hyp"), null);
  const on = { ...off, hon: true, hacct: 1000000, mode: 3 };
  const q = new URLSearchParams(stressQuery(base, on));
  assert.deepEqual([q.get("hyp"), q.get("hacct"), q.get("mode"), q.get("m"), q.get("lam"), q.get("rho")],
    ["ES:c:long:1", "1000000", "3", "1.5", "0.5", "0.8"]);
  assert.equal(new URLSearchParams(stressQuery(base, { ...on, mode: 1 })).get("m"), null);
  assert.equal(new URLSearchParams(bookExposureQuery(base, on)).get("hyp"), "ES:c:long:1");
  const e = new URLSearchParams(exposureQuery(base, { ...on, ex: "NQ" }));
  assert.equal(e.get("series"), "NQ");
});
