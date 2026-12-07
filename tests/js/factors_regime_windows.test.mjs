// Decision 134(4): the regime monitor's reading and ranking in the state, the address and the API query.
import { test } from "node:test";
import assert from "node:assert/strict";
import { defaults, sanitize, encodeState, decodeState, apiQuery, validRank } from "../../static/js/factors_core.js";
import { regimeHead, regimeLine, rankWords, pctlText } from "../../static/js/factors_read.js";

test("the defaults put nothing in the address", () => {
  assert.equal(encodeState(defaults()), "");
});

test("a custom reading and ranking round-trip through the address", () => {
  const cases = [
    { lookback: 63, rank: "1y" },
    { lookback: 10, asof: "2024-06-28", rank: "c6m" },
    { rfrom: "2008-09-15", rto: "2008-10-10", rank: "c5y" },
    { rfrom: "2008-09-15", rank: "full" },
    { lookback: 21, rank: "range", hfrom: "2021-01-01", hto: "2026-11-24" },
  ];
  for (const c of cases) {
    const s = sanitize({ ...defaults(), ...c });
    const back = decodeState("?" + encodeState(s));
    for (const k of ["lookback", "asof", "rfrom", "rto", "rank", "hfrom", "hto"]) assert.equal(back[k], s[k], `${k} in ${JSON.stringify(c)}`);
  }
});

test("bad values fall back; a range rank needs its From; L below 2 refused unless a preset", () => {
  assert.equal(sanitize({ ...defaults(), lookback: 0 }).lookback, 21);
  assert.equal(sanitize({ ...defaults(), lookback: 1 }).lookback, 1);     // the 1-day preset
  assert.equal(sanitize({ ...defaults(), rank: "range" }).rank, "5y");
  assert.equal(sanitize({ ...defaults(), rank: "c0y" }).rank, "5y");
  assert.ok(validRank("c60d") && validRank("full") && !validRank("7y"));
  assert.equal(sanitize({ ...defaults(), rfrom: "2008-10-10", rto: "2008-09-15" }).rto, "");
});

test("the API query carries the reading and the ranking", () => {
  const q = new URLSearchParams(apiQuery(sanitize({ ...defaults(), rfrom: "2008-09-15", rto: "2008-10-10", rank: "range",
    hfrom: "2003-10-10", hto: "2008-10-10" }), { regime: true }));
  assert.equal(q.get("rfrom"), "2008-09-15"); assert.equal(q.get("rto"), "2008-10-10");
  assert.equal(q.get("rank"), "range"); assert.equal(q.get("hfrom"), "2003-10-10");
  assert.equal(q.get("asof"), null);
});

test("the words", () => {
  assert.equal(regimeHead({ lookback: 21, rank: "5y", reading: { kind: "days" }, ranking: { kind: "preset" } }), "21 days against 5 years");
  assert.equal(rankWords("c6m"), "6 months (calendar time)");
  assert.equal(regimeLine({ lookback: 20, rank: "full", reading: { kind: "range", start: "2008-09-15", end: "2008-10-10" },
    ranking: { kind: "full", text: "the full history" } }), "Realised volatility over 2008-09-15 to 2008-10-10, ranked against the full history.");
});

test("a percentile near 100% is not rounded up to 100%", () => {
  assert.equal(pctlText(0.99920), "99.9%");
  assert.equal(pctlText(1), "100%");
  assert.equal(pctlText(0.9651), "97%");
  assert.equal(pctlText(0.001), "0.1%");
});

import { bookExposureQuery, stressQuery, l32Defaults, encodeL32, decodeL32 } from "../../static/js/factors_l32_core.js";
import { readingWords } from "../../static/js/factors_read.js";
test("135(4): one account value for Stress and the bars, in the address; never in the Risk/VaR query", () => {
  const s = { ...l32Defaults(), acct: 250000 };
  assert.equal(new URLSearchParams(bookExposureQuery("window=252", s)).get("acct"), "250000");
  assert.equal(new URLSearchParams(stressQuery("window=252", s)).get("acct"), "250000");
  assert.equal(new URLSearchParams(apiQuery(defaults())).get("acct"), null);
  assert.equal(decodeL32("?" + encodeL32(s).toString()).acct, 250000);
  assert.equal(new URLSearchParams(bookExposureQuery("window=252", l32Defaults())).get("acct"), null);
});
test("135(3): the 1-day preset reads as a move", () => {
  assert.equal(readingWords({ lookback: 1, reading: { kind: "days" } }), "1-day move (|return| × √252); not a volatility estimate");
});
