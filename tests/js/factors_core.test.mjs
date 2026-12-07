// Decision 116 (L3-1): /factors' pure helpers (static/js/factors_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { defaults, sanitize, validRange, apiQuery, encodeState, decodeState, fmtPct, fmtUsd, corrColour, DEFAULTS,
  SERIES, DIVERGING, divergingColour, contrastRatio, cellPx, scaleValue } from "../../static/js/factors_core.js";

test("defaults: 252 days daily, CL excluded, no ranges, regime 21-day against 5 years", () => {
  assert.deepEqual(defaults(), { window: 252, freq: "daily", cl: true, ranges: [], lookback: 21, rank: "5y",
    series: SERIES, matrix: "corr", from: "", to: "", asof: "", rfrom: "", rto: "", hfrom: "", hto: "",
    pair: [] });                                                        // 172(3): no pair by default
  // 134(4): a custom reading of 10 days is valid now; 0 days and a "2y" rank are not.
  assert.deepEqual(sanitize({ window: 1, freq: "hourly", cl: "yes", lookback: 0, rank: "2y" }), defaults());
});

test("132(4): a date-range window travels in the state, the query and the address", () => {
  const s = sanitize({ from: "2005-04-15", to: "2005-11-26" });
  assert.equal(s.from, "2005-04-15");
  assert.equal(s.to, "2005-11-26");
  const q = new URLSearchParams(apiQuery(s));
  assert.equal(q.get("from"), "2005-04-15");
  assert.equal(q.get("to"), "2005-11-26");
  const back = decodeState("?" + encodeState(s));
  assert.equal(back.from, "2005-04-15");
  assert.equal(back.to, "2005-11-26");
  assert.equal(sanitize({ from: "2005-04-15", to: "2004-01-01" }).to, "");            // To before From: dropped
  assert.equal(sanitize({ from: "15/04/2005" }).from, "");                              // not a date
  assert.equal(new URLSearchParams(apiQuery(defaults())).get("from"), null);           // presets send no range
  assert.equal(decodeState("?from=2000-01-03").from, "2000-01-03");                    // To optional
});

test("ranges are validated (116(3))", () => {
  assert.deepEqual(validRange({ start: "2020-04-01", end: "2020-04-30", scope: "CL", label: "covid" }),
    { start: "2020-04-01", end: "2020-04-30", scope: "CL", label: "covid" });
  assert.equal(validRange({ start: "2020-04-30", end: "2020-04-01", scope: "CL" }), null);
  assert.equal(validRange({ start: "2020-04-01", end: "2020-04-30", scope: "BTC" }), null);
  assert.equal(validRange({ start: "2020-04-01", end: "2020-04-30", scope: "all" }).label, "excluded range");
});

test("the API query carries every setting and each range", () => {
  const s = { ...defaults(), cl: false, ranges: [{ start: "2020-01-01", end: "2020-01-31", scope: "all", label: "Jan, test" }] };
  const q = new URLSearchParams(apiQuery(s, { regime: true }));
  assert.equal(q.get("window"), "252");
  assert.equal(q.get("cl"), "false");
  assert.deepEqual(q.getAll("excl"), ["2020-01-01,2020-01-31,all,Jan, test"]);
  assert.equal(q.get("lookback"), "21");
  assert.equal(q.get("rank"), "5y");
});

test("the address holds only non-defaults; ranges only when copied with them", () => {
  assert.equal(encodeState(defaults()), "");
  const s = { ...defaults(), window: 30, ranges: [{ start: "2020-01-01", end: "2020-01-02", scope: "ES", label: "x" }] };
  assert.equal(encodeState(s), "window=30");
  assert.match(encodeState(s, { withRanges: true }), /excl=2020-01-01%2C2020-01-02%2CES%2Cx/);
  assert.equal(decodeState(""), null);
  assert.equal(decodeState("?other=1"), null);
  const back = decodeState("?" + encodeState(s, { withRanges: true }));
  assert.deepEqual(back, sanitize(s));
  assert.equal(decodeState("?cl=0").cl, false);
  assert.equal(DEFAULTS.cl, true);
});

test("percent and dollars with the signed-zero rule (85(3))", () => {
  assert.equal(fmtPct(0.17850573), "17.85%");
  assert.equal(fmtPct(-0.40088), "−40.09%");
  assert.equal(fmtPct(-0.00001), "0.00%");
  assert.equal(fmtPct(0.00001, 2, { sign: true }), "0.00%");
  assert.equal(fmtPct(0.0123, 2, { sign: true }), "+1.23%");
  assert.equal(fmtUsd(-20775), "−$20,775");
  assert.equal(fmtUsd(-0.4), "$0");
  assert.equal(fmtPct(null), "—");
});

test("correlation colours", () => {
  assert.equal(corrColour(0), "#FFFFFF");
  assert.equal(corrColour(1), DIVERGING.pos);
  assert.equal(corrColour(-1), DIVERGING.neg);
});

test("register 13.58: the sample switch is gone; a stray sample= in a link or the API query is ignored", () => {
  assert.equal(new URLSearchParams(apiQuery(defaults())).get("sample"), null);
  assert.equal(decodeState("?sample=1"), null);
  assert.equal("sample" in defaults(), false);
});

test("118(6): fixed −1..+1 scale; endpoints, white midpoint, text contrast at least 4.5:1 on every cell colour", () => {
  assert.deepEqual(divergingColour(1), { bg: "#0B3D91", fg: "#FFFFFF" });
  assert.deepEqual(divergingColour(-1), { bg: "#C2410C", fg: "#FFFFFF" });
  assert.deepEqual(divergingColour(0), { bg: "#FFFFFF", fg: "#000000" });
  assert.equal(divergingColour(2).bg, "#0B3D91");                    // clipped
  let worst = Infinity;
  for (let i = -1000; i <= 1000; i++) {
    const { bg, fg } = divergingColour(i / 1000);
    worst = Math.min(worst, contrastRatio(bg, fg));
  }
  assert.ok(worst >= 4.5, `worst contrast ${worst}`);
  assert.equal(scaleValue(-161.4, "cov", 322.8), -0.5);
  assert.equal(scaleValue(0.3, "corr", 99), 0.3);
});

test("118(4): cell sizes; L fills the width", () => {
  assert.equal(cellPx("S", 4, 1000), 34);
  assert.equal(cellPx("M", 4, 1000), 50);
  assert.equal(cellPx("L", 4, 1000), 200);
  assert.equal(cellPx("L", 13, 300), 50);                           // never smaller than M
});

test("118(5): the picker in the API query and the address; all = absent, none = explicit", () => {
  const all = defaults();
  const q0 = new URLSearchParams(apiQuery(all, { regime: true }));
  assert.equal(q0.getAll("series").length, 0);
  assert.equal(encodeState(all), "");
  const s = { ...all, series: ["CL", "ES", "ZT", "6B"], matrix: "cov" };
  const q = new URLSearchParams(apiQuery(sanitize(s), { regime: true }));
  assert.deepEqual(q.getAll("series"), ["ES", "CL", "6B", "ZT"]);
  assert.equal(q.get("matrix"), "cov");
  assert.equal(encodeState(sanitize(s)), "ser=ES%2CCL%2C6B%2CZT&mx=cov");
  assert.deepEqual(decodeState("?ser=ES,CL,6B,ZT&mx=cov").series, ["ES", "CL", "6B", "ZT"]);
  const none = { ...all, series: [] };
  assert.equal(new URLSearchParams(apiQuery(none, { regime: true })).get("series"), "none");
  assert.deepEqual(decodeState("?ser=none").series, []);
  assert.equal(new URLSearchParams(apiQuery(none)).get("series"), null);   // book and VaR ignore the picker
});
