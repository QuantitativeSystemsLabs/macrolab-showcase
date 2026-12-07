// Decision 100, Part D: German auctions on /calendar and in the /curves side panel (static/js/auction_core.js,
// static/js/calendar_core.js). Rows as GET /api/auctions?country=de returns them (values from the Bundesbank JSON of
// 2026-11-23 and 2026-11-24). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { fmtEurBn, eurExact, deTerm, deTitle, deShortTitle, statusWords, toCalendarEvent, deBrief, deDetailLines,
  deComparisonLines, nextAuctions, panelLine, calendarHref, AUCTION_COUNTRIES, DE_SOURCE_LINE } from "../../static/js/auction_core.js";
import { defaultFilters, passes, sanitizeFilters, toStored } from "../../static/js/calendar_core.js";

const bund = { country: "de", security_id: "DE000BU2Z072", tender_id: "X20260114", kind: "bund",
  security_desc: "3 % Federal bond issue of 2026 (2036)", product_class: "Reopening federal bonds", status: "announced",
  reopening: "Yes", auction_date: "2026-11-25", bid_from_local: "08:00 CET", close_time_local: "11:30 CET",
  close_time_utc: "2026-11-25T10:30:00Z", value_date: "2026-11-27", maturity_date: "2036-08-15", coupon_rate: "3",
  envisaged_increase: "5000", quotation: "Price" };
const bubill = { country: "de", security_id: "DE000BU0E394", tender_id: "X20260113", kind: "bubill",
  security_desc: "Bubills March 2026 issue (12 months), due 17.03.2027, residual 3 months",
  product_class: "Reopening treasury discount papers", status: "result", reopening: "Yes", auction_date: "2026-11-23",
  close_time_note: "time not published", value_date: "2026-11-25", maturity_date: "2027-03-17", total_bid_amount: "5936",
  competitive_bids: "5021", noncompetitive_bids: "915", allotment: "2621", stop_yield: "2.787", average_price: "99.14467",
  average_yield: "2.773", allotment_rate_marginal_pct: "100", allotment_rate_noncomp_pct: "100", bid_to_cover: "2.3",
  retention: "379", increase: "3000", previous_issue_volume: "13000", total_issue_volume: "16000",
  result_published_local: "2026-11-23 11:32 CET", quotation: "Yield",
  curve_comparison: { value: null, reason: "0.307 years is outside the curve's published maturities (1 to 30 years)",
    check: { ok: true, convention: "money-market yield, ACT/360: y = (100 / P - 1) x 360 / d", computed: 2.7729993, published: 2.773 } } };
const green = { ...bund, kind: "green", security_id: "DE0001030740", security_desc: "1.3 % Green Federal notes of 2026 (2031)",
  product_class: "New issue Green federal notes", reopening: "" };

test("100 D2: euros in billions to 1 decimal, the exact million euros on hover", () => {
  assert.equal(fmtEurBn("3000"), "€3.0 bn");
  assert.equal(fmtEurBn("2621"), "€2.6 bn");
  assert.equal(fmtEurBn(""), null);
  assert.equal(eurExact("2621"), "2,621 mn EUR");
});

test("100 D1: titles from the designation: term, kind, reopening", () => {
  assert.equal(deTerm(bund), "10-Year");
  assert.equal(deTitle(bund), "DE 10-Year Bund auction (reopening, 9 years 8 months remaining)");   // 101(8)
  assert.equal(deTitle(bubill), "DE 12-Month Bubill auction (reopening, 3 months remaining)");
  assert.equal(deTitle(green), "DE 5-Year Green Bobl auction");
  assert.equal(deShortTitle(bund, true), "10-Year Bund (reopening, 9 years 8 months remaining)");
  assert.equal(statusWords(bund), "announced: €5.0 bn");
  assert.equal(statusWords(bubill), "result");
});

test("100 D1: entries at the bid deadline in New York time; untimed after the timed ones", () => {
  const e = toCalendarEvent(bund);
  assert.deepEqual([e.country, e.date_ny, e.time_ny, e.tz_ny, e.time_utc], ["DE", "2026-11-25", "05:30", "EST",
    "2026-11-25T10:30:00.000Z"]);
  assert.equal(e.time_raw, "bid deadline 11:30 CET (Frankfurt)");
  const u = toCalendarEvent(bubill);
  assert.deepEqual([u.time_ny, u.untimed, u.time_utc], ["—", true, "2026-11-24T05:00:00Z"]);
  assert.equal(u.uid, "auction-de-DE000BU0E394-2026-11-23");
});

test("100 D2: result details as published, the cover ratio, the retention label, the result time", () => {
  const d = Object.fromEntries(deDetailLines(bubill).map(([k, v]) => [k, v]));
  assert.equal(d.Bids, "€5.9 bn total · €5.0 bn competitive · €0.9 bn non-competitive");
  assert.equal(d.Allotment, "€2.6 bn");
  assert.equal(d["Highest accepted yield"], "2.787%");
  assert.equal(d["Weighted average price"], "99.14467; yield 2.773%");
  assert.equal(d["Allotment rates"], "100% at the highest accepted yield · 100% non-competitive");
  assert.equal(d["Bid-to-cover"], "2.3 (published cover ratio)");
  assert.equal(d["Retention Quote (Own Account of the Federal Government)"], "379 mn EUR");
  assert.equal(d["Result published"], "2026-11-23 11:32 CET");
  assert.equal(deBrief(bubill), "highest accepted yield 2.787% · average yield 2.773%");
  const [reason, chk] = deComparisonLines(bubill);
  assert.equal(reason.text, "No curve comparison: 0.307 years is outside the curve's published maturities (1 to 30 years).");
  assert.match(chk.text, /^Convention check: money-market yield, ACT\/360: .* reproduces the published average yield \(2\.7730% vs 2\.773%\)\.$/);
  assert.equal(DE_SOURCE_LINE, "Source: Deutsche Bundesbank");
  const b = Object.fromEntries(deDetailLines(bund).map(([k, v]) => [k, v]));
  assert.equal(b.Bidding, "2026-11-25 08:00–11:30 CET (Frankfurt)");
  assert.match(b.Security, /coupon 3% \(annual\)/);
});

test("100 C4/D2: a comparison sentence and the reason for inflation-linked", () => {
  const row = { ...bund, status: "result", average_yield: "2.861", curve_comparison: { value: 2.85, model_price: 101.24,
    years: 9.72, auction_value: 2.861, curve_date: "2026-11-25", label: "Bundesbank zero curve (Svensson), bond priced off "
      + "the curve vs auction (result published 11:32 CET)", method: "m", check: { ok: true, convention: "c", computed: 2.861, published: 2.861 } } };
  const [main, label] = deComparisonLines(row);
  assert.equal(main.text, "Bond priced off the curve: 101.240, yield 2.850% (9.72 years); auction weighted average yield "
    + "2.861%; auction − curve: +1.1 bp");
  assert.match(label.text, /^Bundesbank zero curve \(Svensson\), bond priced off the curve vs auction/);
  assert.deepEqual(deComparisonLines({ ...row, curve_comparison: { value: null, reason: "MacroLab stores no German real curve" } }),
    [{ text: "No curve comparison: MacroLab stores no German real curve." }]);
});

test("100 D3: the side panel merges DE by its bid deadline; untimed lines after timed ones", () => {
  const usRow = { security_id: "91282CSA0", security_desc: "7-Year Note", security_term: "7-Year", kind: "note",
    auction_date: "2026-11-25", close_time_ny: "2026-11-25T11:30:00-05:00", status: "announced", offering_amount: "44000000000" };
  const jp40 = { country: "jp", kind: "jgb", security_id: "40-year JGB (number not yet published)", term: "40-year",
    auction_date: "2026-11-25", status: "announced", offering_amount: "300", reopening: "Yes" };
  const next = nextAuctions([jp40, usRow, bund], Date.parse("2026-11-25T01:00:00Z"), 3);
  assert.deepEqual(next.map((r) => r.security_id), ["DE000BU2Z072", "91282CSA0", jp40.security_id]);
  assert.equal(panelLine(bund), "Wed 25 Nov 11:30 CET · DE 10-Year Bund (reopening, 9 years 8 months remaining) · €5.0 bn");
  assert.equal(calendarHref(bund, "2026-11-22"), "/calendar?week=2026-11-22&date=2026-11-25#auction-de-DE000BU2Z072-2026-11-25");
});

test("100 D1: the DE filter: selectable with the Bundesbank credit, ticked by default and for old saved filters", () => {
  const c = AUCTION_COUNTRIES.find((x) => x.code === "DE");
  assert.deepEqual([c.state, c.reason], ["data", "Deutsche Bundesbank (Bund Bidding System)"]);
  assert.deepEqual(defaultFilters().auction_country, ["US", "JP", "DE"]);
  const jpEra = { type: ["auction"], auction_country: ["US", "JP"], known_auction_countries: ["US", "JP"],
    known_types: ["inflation", "growth", "labour", "central bank and speeches", "surveys", "housing", "other", "auction"] };
  assert.deepEqual(sanitizeFilters(jpEra).auction_country, ["US", "JP", "DE"]);   // saved before DE existed
  assert.deepEqual(sanitizeFilters(toStored({ ...defaultFilters(), auction_country: ["US"] })).auction_country, ["US"]);
  const ev = toCalendarEvent(bund);
  assert.ok(passes(ev, defaultFilters()) && !passes(ev, { ...defaultFilters(), auction_country: ["US", "JP"] }));
});
