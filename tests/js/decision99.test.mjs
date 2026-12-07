// Decision 99, Part C: Japanese auctions on /calendar and in the /curves side panel (static/js/auction_core.js,
// static/js/calendar_core.js). Rows as GET /api/auctions?country=jp returns them (values from the stored MoF data).
// Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { fmtYen, yenExact, signed, jpTitle, jpShortTitle, statusWords, toCalendarEvent, untimedUtc, jpBrief,
  jpComparisonLines, jpDetailLines, nextAuctions, panelLine, calendarHref, JP_SOURCE_LINE, AUCTION_COUNTRIES,
  } from "../../static/js/auction_core.js";
import { sanitizeFilters, defaultFilters, passes, toStored } from "../../static/js/calendar_core.js";

const LABEL = "MoF JGB curve (end of day) vs auction (time not published)";
const ten = { country: "jp", kind: "jgb", security_id: "10-year JGB No. 384", security_desc: "10-Year JGB (384)",
  issue_number: "384", term: "10-Year", auction_date: "2026-11-05", issue_date: "2026-11-06", maturity_date: "2036-09-20",
  status: "result", coupon_rate: "3.1", competitive_bids: "6335.5", accepted: "1971.9", bid_to_cover: "3.2129",
  lowest_price: "102.32", stop_yield: "2.800", allotment_at_lowest_pct: "11.4317", average_price: "102.57",
  average_yield: "2.768", noncompetitive: "1.226", nonprice_1: "626.6",
  curve_comparison: { curve: "MoF JGB curve", auction_value: 2.8281220811492136, value: 2.8, years: 9.8795, label: LABEL,
    yield_basis: "solved from the lowest accepted price", curve_date: "2026-11-05", assumptions: ["settlement = the issue date", "full coupons c/2"] } };
const forty = { country: "jp", kind: "jgb", security_id: "40-year JGB (number not yet published)", security_desc: "40-year",
  term: "40-year", auction_date: "2026-11-25", announcement_date: "2026-11-18", issue_date: "2026-11-26",
  maturity_date: "2066-03-20", status: "announced", offering_amount: "300", reopening: "Yes" };
const fortyResult = { country: "jp", kind: "jgb", security_id: "40-year JGB No. 13", term: "40-year", issue_number: "13",
  auction_date: "2020-07-28", status: "result", coupon_rate: "0.5", lowest_price: "97.34", stop_yield: "0.575",
  curve_comparison: { curve: "MoF JGB curve", auction_value: 0.575, value: 0.5770, years: 39.65, label: LABEL,
    yield_basis: "published" } };
const bill1y = { country: "jp", kind: "tbill", security_id: "Treasury Discount Bill No. 1420", term: "1-year",
  issue_number: "1420", auction_date: "2026-11-18", issue_date: "2026-11-20", maturity_date: "2027-11-22", status: "result",
  lowest_price: "98.363", stop_yield: "1.6551", competitive_bids: "5663.70", accepted: "1467.28",
  curve_comparison: { curve: "MoF JGB curve", auction_value: 1.648307286406414, value: 1.6731802947464964, years: 1.0048,
    label: LABEL, simple_from_price: 1.655174221072527, days: 367, curve_date: "2026-11-18" } };
const bill3m = { country: "jp", kind: "tbill", security_id: "Treasury Discount Bill No. 1421", term: "3-month",
  issue_number: "1421", auction_date: "2026-11-20", status: "result", lowest_price: "99.6625", stop_yield: "1.2742",
  curve_comparison: { value: null, reason: "0.266 years is outside the curve's published maturities (1 to 40 years)" } };
const liq = { country: "jp", kind: "liquidity", security_id: "Liquidity Enhancement Auction (remaining maturities of 1-5 years)",
  security_desc: "Liquidity Enhancement Auction (remaining maturities of 1-5 years)", auction_date: "2026-11-20",
  issue_date: "2026-11-24", status: "result", competitive_bids: "2556.8", accepted: "699.1", bid_to_cover: "3.6573",
  highest_spread: "-0.017", average_spread: "-0.020", allotment_at_highest_spread_pct: "72.5368",
  curve_comparison: { value: null, reason: "priced as a yield spread" } };
const jgbi = { country: "jp", kind: "jgbi", security_id: "10-year Inflation-Indexed JGB No. 31", term: "10-year",
  issue_number: "31", auction_date: "2026-11-16", status: "result", lowest_price: "96.00", stop_yield: "1.072",
  curve_comparison: { value: null, reason: "MacroLab stores no Japanese real curve" } };
const climate = { country: "jp", kind: "climate", security_id: "5-year Climate Transition Bond No. 6", term: "5-year",
  issue_number: "6", auction_date: "2026-11-02", status: "result", lowest_price: "99.81", stop_yield: "2.240",
  curve_comparison: { curve: "MoF JGB curve", auction_value: 2.26, value: 2.25, years: 4.88, label: LABEL,
    yield_basis: "published", note: "Climate Transition Bond vs the conventional JGB curve" } };

test("99 C3: yen in billions to 1 decimal, the exact stored value for the hover, true minus signs", () => {
  assert.equal(fmtYen("2600"), "¥2,600.0 bn");
  assert.equal(fmtYen("1971.9"), "¥1,971.9 bn");
  assert.equal(fmtYen(""), null);
  assert.equal(yenExact("1.226"), "1.226 billion yen");
  assert.equal(yenExact("6335.5"), "6,335.5 billion yen");
  assert.equal(signed("-0.017"), "−0.017");
  assert.equal(signed("0.032"), "0.032");
});

test("99 C2: titles: JGB, reopening, bill, liquidity, inflation-indexed, climate", () => {
  assert.equal(jpTitle(ten), "JP 10-Year JGB No. 384 auction");
  assert.equal(jpTitle(forty), "JP 40-Year JGB auction (reopening)");
  assert.equal(jpTitle({ ...forty, reopening: "" }), "JP 40-Year JGB auction");
  assert.equal(jpTitle(bill3m), "JP 3-Month Treasury Discount Bill No. 1421 auction");
  assert.equal(jpTitle(liq), "JP Liquidity Enhancement Auction (remaining 1–5 years)");
  assert.equal(jpTitle({ ...liq, security_desc: "", security_id: "Liquidity Enhancement Auction" }), "JP Liquidity Enhancement Auction");
  assert.equal(jpTitle({ ...jgbi, reopening: "" }), "JP 10-Year Inflation-Indexed JGB No. 31 auction");
  assert.equal(jpTitle(climate), "JP 5-Year Climate Transition Bond No. 6 auction");
  assert.equal(jpShortTitle(forty, true), "40-Year JGB (reopening)");
});

test("99 C2: status words; announcements say about", () => {
  assert.equal(statusWords(forty), "announced: about ¥300.0 bn");
  assert.equal(statusWords({ ...forty, status: "planned", offering_amount: "" }), "planned (size not yet announced)");
  assert.equal(statusWords(ten), "result");
});

test("99 C2: untimed entries sort after the timed US entries of the same New York date", () => {
  const jpEv = toCalendarEvent(forty);
  assert.deepEqual([jpEv.country, jpEv.time_ny, jpEv.untimed, jpEv.time_utc], ["JP", "—", true, "2026-11-26T05:00:00Z"]);
  assert.equal(jpEv.uid, "auction-jp-40-year-jgb-number-not-yet-published-2026-11-25");
  const us = toCalendarEvent({ security_id: "91282CSA0", security_desc: "7-Year Note", security_term: "7-Year", kind: "note",
    auction_date: "2026-11-25", close_time_ny: "2026-11-25T11:30:00-05:00", status: "announced", offering_amount: "44000000000" });
  const late = toCalendarEvent({ security_id: "X", security_desc: "4-Week Bill", kind: "bill", auction_date: "2026-11-25",
    close_time_ny: "2026-11-25T23:30:00-05:00", status: "planned" });
  const order = [jpEv, late, us].sort((a, b) => (a.time_utc < b.time_utc ? -1 : 1)).map((e) => e.country + e.security_id);
  assert.deepEqual(order, ["US91282CSA0", "USX", `JP${forty.security_id}`]);
  assert.equal(untimedUtc("2026-07-01"), "2026-07-02T05:00:00Z");
});

test("99 C3: the comparison sentence for a coupon JGB, with the assumptions on hover", () => {
  const [first, label] = jpComparisonLines(ten);
  assert.equal(first.text, "Compound yield (semi-annual) 2.828% (from the lowest accepted price); MacroLab curve on the day: "
    + "2.800% (MoF JGB curve, 9.88 years, PCHIP); auction − curve: +2.8 bp");
  assert.equal(first.title, "settlement = the issue date; full coupons c/2");
  assert.deepEqual(label, { text: LABEL, note: true });
});

test("100(1): the 40-year: the published compound yield compared as published", () => {
  const [first] = jpComparisonLines(fortyResult);
  assert.match(first.text, /^Compound yield \(as published, yield auction\) 0\.575%; MacroLab curve on the day: 0\.577% /);
  assert.match(first.text, /auction − curve: −0\.2 bp$/);
  assert.match(first.title, /decision 100\(1\)-\(2\)/);
  const d = Object.fromEntries(jpDetailLines(fortyResult).map(([k, v]) => [k, v]));
  assert.equal(d["Highest accepted yield"], "0.575% (semi-annual compound, as published); price 97.34 (per ¥100 face)");
  const h = Object.fromEntries(jpDetailLines({ ...fortyResult, source: "history file", security_desc: "40-year (13), 40年債",
    offering_amount: "300" }).map(([k, v]) => [k, v]));
  assert.equal(h.Issue, "40-Year JGB No. 13, coupon 0.5%");
  assert.equal(h.Offering, "¥300.0 bn (history file)");
});

test("99 C3: bills: a 1-year bill is compared, a 3-month bill gives the reason", () => {
  const [first] = jpComparisonLines(bill1y);
  assert.equal(first.text, "Simple yield 1.6552% from the price → 1.648% (semi-annual compounding, 365-day basis, 367 days); "
    + "MacroLab curve on the day: 1.673% (MoF JGB curve, 1.00 years, PCHIP); auction − curve: −2.5 bp");
  assert.deepEqual(jpComparisonLines(bill3m),
    [{ text: "No curve comparison: 0.266 years is outside the curve's published maturities (1 to 40 years)." }]);
});

test("99 C3: liquidity and inflation-indexed give their reasons; the liquidity details show the spreads", () => {
  assert.deepEqual(jpComparisonLines(liq), [{ text: "No curve comparison: priced as a yield spread." }]);
  assert.deepEqual(jpComparisonLines(jgbi), [{ text: "No curve comparison: MacroLab stores no Japanese real curve." }]);
  const d = Object.fromEntries(jpDetailLines(liq).map(([k, v]) => [k, v]));
  assert.equal(d["Highest accepted spread"], "−0.017% (spread from the reference rate)");
  assert.equal(d["Average accepted spread"], "−0.020% (spread from the reference rate)");
  assert.equal(d["Allotment at the highest spread"], "72.5368%");
  assert.equal(jpBrief(liq), "highest spread −0.017%");
});

test("99 C3: coupon details: amounts in yen, prices with their simple yields, bid-to-cover computed", () => {
  const lines = jpDetailLines(ten);
  const d = Object.fromEntries(lines.map(([k, v]) => [k, v]));
  assert.equal(d.Issue, "10-Year JGB (384), issue 2026-11-06, maturity 2036-09-20, coupon 3.1%");
  assert.equal(d.Auction, "2026-11-05 (Tokyo); time not published");
  assert.equal(d["Bids and accepted"], "¥6,335.5 bn competitive bids · ¥1,971.9 bn accepted");
  assert.equal(lines.find(([k]) => k === "Bids and accepted")[2], "competitive bids 6,335.5 billion yen; accepted 1,971.9 billion yen");
  assert.equal(d["Lowest accepted price"], "102.32 (per ¥100 face); yield 2.800% (simple yield, Japanese convention)");
  assert.equal(d["Weighted average price"], "102.57; yield 2.768%");
  assert.equal(d["Allotment at the lowest price"], "11.4317%");
  assert.equal(d["Non-price-competitive"], "I ¥626.6 bn · II —");
  assert.equal(d["Bid-to-cover"], "3.21 (computed by MacroLab: competitive bids / accepted)");
  assert.equal(JP_SOURCE_LINE, "Source: Ministry of Finance, Japan (Public Data License 1.0)");
  assert.equal(jpComparisonLines(climate)[2].text, "Climate Transition Bond vs the conventional JGB curve");
  assert.match(jpComparisonLines(climate)[0].text, /^Compound yield \(as published, yield auction\) 2\.260%/);
});

test("99 C4: the side panel merges US and JP by date, untimed JP after timed US, the next 3", () => {
  const usRow = { security_id: "91282CSA0", security_desc: "7-Year Note", security_term: "7-Year", kind: "note",
    auction_date: "2026-11-25", close_time_ny: "2026-11-25T11:30:00-05:00", status: "announced", offering_amount: "44000000000" };
  const usNext = { ...usRow, security_id: "912797AA0", security_desc: "17-Week Bill", security_term: "17-Week", kind: "bill",
    auction_date: "2026-11-26", close_time_ny: "2026-11-26T11:30:00-05:00" };
  const jpLater = { ...forty, security_id: "2-year JGB (number not yet published)", term: "2-year", auction_date: "2026-11-30",
    offering_amount: "2800", reopening: "" };
  const now = Date.parse("2026-11-25T12:00:00Z");
  const next = nextAuctions([jpLater, usNext, forty, usRow], now, 3);
  assert.deepEqual(next.map((r) => r.security_id), ["91282CSA0", forty.security_id, "912797AA0"]);
  assert.equal(panelLine(forty), "Wed 25 Nov · JP 40-Year JGB (reopening) · about ¥300.0 bn · time not published");
  assert.equal(calendarHref(forty, "2026-11-22"),
    "/calendar?week=2026-11-22&date=2026-11-25#auction-jp-40-year-jgb-number-not-yet-published-2026-11-25");
});

test("99 C1: the JP filter: selectable with the MoF credit, ticked by default and for old saved filters", () => {
  const jp = AUCTION_COUNTRIES.find((c) => c.code === "JP");
  assert.deepEqual([jp.state, jp.reason], ["data", "Ministry of Finance, Japan (Public Data License 1.0)"]);
  assert.deepEqual(defaultFilters().auction_country, ["US", "JP", "DE"]);
  const a2 = { currency: ["USD"], impact: ["High"], type: ["auction"], country: ["DE"], auction_country: ["US"],
    known_types: ["inflation", "growth", "labour", "central bank and speeches", "surveys", "housing", "other", "auction"] };
  assert.deepEqual(sanitizeFilters(a2).auction_country, ["US", "JP", "DE"]);     // saved before JP and DE existed
  const chosen = sanitizeFilters(toStored({ ...sanitizeFilters(a2), auction_country: ["US"] }));
  assert.deepEqual(chosen.auction_country, ["US"]);                              // JP unticked by the reader stays off
  const f = defaultFilters();
  const ev = toCalendarEvent(forty);
  assert.ok(passes(ev, f) && !passes(ev, { ...f, auction_country: ["US"] }));
});
