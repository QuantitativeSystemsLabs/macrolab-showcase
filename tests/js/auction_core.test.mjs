// Decision 96 (A-2): the auction calendar's pure formatting (static/js/auction_core.js) and the calendar's auction
// filter (static/js/calendar_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { shortTitle, somaParts, allottedAtHigh } from "../../static/js/auction_core.js";
import { fmtBn, fmtDollars, fmtBp, statusWords, auctionTitle, toCalendarEvent, rateLine, awardShares, comparisonLines,
  nextAuctions, panelLine, calendarHref, AUCTION_COUNTRIES, AUCTION_SELECTABLE, SHARE_DENOMINATOR } from "../../static/js/auction_core.js";
import { sanitizeFilters, defaultFilters, passes, TYPES } from "../../static/js/calendar_core.js";

const base = { security_id: "91282CPJ4", security_desc: "9-Year 10-Month Note", security_term: "9-Year 10-Month", kind: "note",
  reopening: "Yes", auction_date: "2026-01-12", close_time_local: "01:00 PM", close_time_ny: "2026-01-12T13:00:00-05:00",
  status: "result", offering_amount: "39000000000", high_yield: "4.173" };

test("billions to 1 decimal, exact dollars, bp to 1 decimal", () => {
  assert.equal(fmtBn("42000000000"), "$42.0 bn");
  assert.equal(fmtBn("95000019700"), "$95.0 bn");
  assert.equal(fmtBn(""), null);
  assert.equal(fmtDollars("42000000000"), "$42,000,000,000");
  assert.equal(fmtBp(-0.0058), "−0.6 bp");
  assert.equal(fmtBp(0.0004), "0.0 bp");          // decision 85(3): a zero is unsigned
  assert.equal(fmtBp(0.0125), "+1.3 bp");
});

test("status words and titles", () => {
  assert.equal(statusWords({ status: "planned" }), "planned (size not yet announced)");
  assert.equal(statusWords({ status: "announced", offering_amount: "42000000000" }), "announced: $42.0 bn");
  assert.equal(statusWords({ status: "result" }), "result");
  assert.equal(auctionTitle(base), "US 9-Year 10-Month Note auction (reopening)");
  assert.equal(auctionTitle({ ...base, reopening: "No", security_desc: "10-Year Note" }), "US 10-Year Note auction");
});

test("calendar entry in New York time, EST and EDT; untimed rows sort last", () => {
  const e = toCalendarEvent(base);
  assert.deepEqual([e.date_ny, e.time_ny, e.tz_ny, e.time_utc, e.uid], ["2026-01-12", "13:00", "EST", "2026-01-12T18:00:00.000Z",
    "auction-91282CPJ4-2026-01-12"]);
  assert.equal(toCalendarEvent({ ...base, close_time_ny: "2026-07-27T11:30:00-04:00" }).tz_ny, "EDT");
  const u = toCalendarEvent({ ...base, close_time_ny: "", close_time_local: "", status: "planned" });
  assert.equal(u.time_ny, "—");
  assert.equal(u.time_utc, "2026-01-13T05:00:00Z");      // the end of its New York day (decision 99, C2)
});

test("rate line by kind: TIPS real, bill investment rate beside the discount rate, FRN margin", () => {
  assert.equal(rateLine(base), "high yield 4.173%");
  assert.equal(rateLine({ ...base, kind: "tips", high_yield: "1.94" }), "high yield 1.940% (real)");
  assert.equal(rateLine({ kind: "bill", investment_rate: "4.283", high_rate: "4.180" }),
    "investment rate (bond-equivalent) 4.283% · discount rate 4.180%");
  assert.equal(rateLine({ kind: "frn", high_discount_margin: "0.099" }), "high discount margin 0.099%");
});

test("award shares of the competitive total, with the denominator stated", () => {
  const s = awardShares({ indirect_awarded: "60000000000", direct_awarded: "10000000000", primary_dealer_awarded: "30000000000" });
  assert.equal(s.total, 100e9);
  assert.deepEqual(s.parts.map((p) => p.text), ["indirect $60.0 bn (60.0%)", "direct $10.0 bn (10.0%)", "primary dealers $30.0 bn (30.0%)"]);
  assert.equal(s.denominator, SHARE_DENOMINATOR);
  assert.equal(awardShares({}).total, null);
});

test("the curve comparison sentence: value, difference, label with curve date and held at end; reasons", () => {
  const c = { curve: "US par curve", auction_value: 4.173, value: 4.178757769708707, years: 9.8316, curve_date: "2026-01-12",
    label: "end-of-day par curve vs auction close 13:00 ET" };
  const [main, diff, label] = comparisonLines({ ...base, curve_comparison: c });
  assert.equal(main, "MacroLab curve on the day: 4.179% (US par curve, 9.83 years, PCHIP)");
  assert.equal(diff, "auction − curve: −0.6 bp");
  assert.equal(label, "end-of-day par curve vs auction close 13:00 ET");
  const moved = comparisonLines({ ...base, curve_comparison: { ...c, curve_date: "2026-01-09", held_at_end: "0.077 years is within 0.01 years of the curve's shortest published maturity (0.0833333 years): read there" } });
  assert.match(moved[2], /\(curve of 2026-01-09\); 0\.077 years is within 0\.01 years/);
  assert.deepEqual(comparisonLines({ ...base, kind: "frn", curve_comparison: { value: null, reason: "floating-rate note: no curve comparison (decision 95(7))" } }),
    ["No curve comparison: floating-rate note: no curve comparison (decision 95(7))."]);
  assert.deepEqual(comparisonLines({ ...base, status: "announced", curve_comparison: null }), []);
  for (const line of [main, diff, label]) assert.ok(!/tail/i.test(line));
});

test("the side panel: next 3 by close time, ties by CUSIP; its line", () => {
  const mk = (cusip, iso, status = "announced") => ({ ...base, security_id: cusip, status, close_time_ny: iso, auction_date: iso.slice(0, 10),
    security_desc: "7-Year Note", security_term: "7-Year", reopening: "No", offering_amount: "44000000000" });
  const rows = [mk("B", "2026-11-25T13:00:00-05:00"), mk("A", "2026-11-25T13:00:00-05:00"), mk("C", "2026-11-24T11:30:00-05:00"),
    mk("D", "2026-11-30T11:30:00-05:00"), mk("OLD", "2026-11-20T13:00:00-05:00"), { ...mk("R", "2026-11-26T13:00:00-05:00"), status: "result" }];
  const now = Date.parse("2026-11-24T15:00:00Z");
  assert.deepEqual(nextAuctions(rows, now).map((r) => r.security_id), ["C", "A", "B"]);
  assert.equal(panelLine(rows[0]), "Wed 25 Nov 13:00 ET · 7-Year Note · $44.0 bn");
  assert.equal(panelLine({ ...rows[0], status: "planned", offering_amount: "" }), "Wed 25 Nov 13:00 ET · 7-Year Note · size not yet announced");
  assert.equal(calendarHref(rows[0], "2026-11-22"), "/calendar?week=2026-11-22&date=2026-11-25#auction-B-2026-11-25");
});

test("countries: US, JP and DE selectable (decisions 99, 100); UK, FR, IT not available with reasons", () => {
  assert.deepEqual(AUCTION_SELECTABLE, ["US", "DE", "JP"]);
  const by = Object.fromEntries(AUCTION_COUNTRIES.map((c) => [c.code, c]));
  assert.equal(by.DE.state, "data");
  assert.equal(by.JP.state, "data");
  for (const c of ["UK", "FR", "IT"]) assert.ok(by[c].state === "na" && by[c].reason.startsWith("not available"));
  assert.match(by.UK.reason, /96\(4\)/);
});

test("calendar filter: the new type starts ticked for old saved filters; auctions pass by type and country", () => {
  assert.ok(TYPES.includes("auction"));
  const old = { currency: ["USD"], impact: ["High"], type: ["inflation"], country: ["DE"],
    known_types: ["inflation", "growth", "labour", "central bank and speeches", "surveys", "housing", "other"] };
  const f = sanitizeFilters(old);
  assert.ok(f.type.includes("auction") && f.auction_country.includes("US"));
  const ev = { kind: "auction", country: "US", type: "auction" };
  assert.ok(passes(ev, f));
  assert.ok(!passes(ev, { ...f, type: ["inflation"] }));
  assert.ok(!passes(ev, { ...f, auction_country: [] }));
  assert.deepEqual(defaultFilters().auction_country, ["US", "JP", "DE"]);
  assert.deepEqual(sanitizeFilters({ ...old, auction_country: ["UK"] }).auction_country, ["US", "JP", "DE"]);    // only countries with data
});

// --- decision 97 -------------------------------------------------------------------------------------------------

test("97(4): titles by original term, the remaining term after it", () => {
  const reo = { security_desc: "9-Year 10-Month Note", security_term: "9-Year 10-Month", original_security_term: "10-Year",
    reopening: "Yes", security_type: "Note" };
  assert.equal(auctionTitle(reo), "US 10-Year Note auction (reopening, 9-Year 10-Month remaining)");
  assert.equal(shortTitle(reo), "10-Year Note (reopening, 9-Year 10-Month remaining)");
  assert.equal(auctionTitle({ security_desc: "13-Week Bill", security_term: "13-Week", original_security_term: "13-Week", reopening: "Yes" }),
    "US 13-Week Bill auction (reopening)");
  assert.equal(auctionTitle({ security_desc: "10-Year TIPS", security_term: "10-Year", reopening: "No" }), "US 10-Year TIPS auction");
  assert.equal(auctionTitle({ security_desc: "1-Year 11-Month FRN", security_term: "1-Year 11-Month", original_security_term: "2-Year",
    reopening: "Yes" }), "US 2-Year FRN auction (reopening, 1-Year 11-Month remaining)");
  // an upcoming-only row carries no original term: its published term
  assert.equal(auctionTitle({ security_desc: "6-Week Bill", security_term: "6-Week", reopening: "Yes" }), "US 6-Week Bill auction (reopening)");
});

test("97(1): SOMA outside the offering; bid-to-cover reproduced from the stored amounts", () => {
  // 10-year reopening 91282CPJ4, 2026-01-12, and the 2-year FRN 91282CPX3, 2026-01-28 (data/auctions/us.csv)
  const note = somaParts({ tendered: "110943804200", accepted: "50351940000", soma_awarded: "11351931000" });
  assert.equal(note.ratio.toFixed(2), "2.55");
  assert.equal(note.line, "$11.4 bn (outside the offering)");
  assert.equal(note.b2cTitle, "(tendered − SOMA) / (accepted − SOMA) = (110.9 − 11.4) / (50.4 − 11.4) = 2.55");
  const frn = somaParts({ tendered: "97005496900", accepted: "32114030900", soma_awarded: "2114023300" });
  assert.equal(frn.ratio.toFixed(2), "3.16");
  assert.equal(somaParts({ tendered: "1", accepted: "1", soma_awarded: "" }).line, null);
});

test("97(5): allotted at high by kind, FRNs from the discount margin field", () => {
  assert.equal(allottedAtHigh({ kind: "frn", allotted_at_high_dm_pct: "15.48" }), "15.48%");
  assert.equal(allottedAtHigh({ kind: "note", allotted_at_high_pct: "93.91" }), "93.91%");
  assert.equal(allottedAtHigh({ kind: "bill", allotted_at_high_rate_pct: "20.69" }), "20.69%");
  assert.equal(allottedAtHigh({ kind: "frn" }), null);
});

test("98(2)-(3): the bill conversion line and the curve-inputs line", async () => {
  const { conversionLine, CURVE_INPUTS_LINE } = await import("../../static/js/auction_core.js");
  const c = { curve: "US par curve", value: 4.3697, auction_value: 4.3001, years: 0.2464, curve_date: "2026-11-23",
    label: "end-of-day par curve vs auction close 11:30 ET", published_investment_rate: 4.283,
    conversion: "investment rate converted to semi-annual compounding", days: 90, year_basis: 365 };
  const lines = comparisonLines({ auction_date: "2026-11-23", status: "result", curve_comparison: c });
  assert.equal(lines[1], "auction − curve: −7.0 bp");
  assert.equal(lines[3], "Investment rate 4.283% → 4.300% (investment rate converted to semi-annual compounding; 90 days, 365-day year)");
  assert.equal(lines[4], CURVE_INPUTS_LINE);
  assert.equal(CURVE_INPUTS_LINE, "Curve: Treasury par curve from bid-side indicative quotes at about 3:30 PM ET (Treasury methodology); a gap of a basis point or two is expected from bid-side quoting and timing.");
  assert.equal(conversionLine({ published_investment_rate: 4.498, conversion: "no conversion needed (over 182 days)", days: 183, year_basis: 365 }),
    "Investment rate 4.498% compared as published (no conversion needed (over 182 days); 183 days)");
  const hidden = comparisonLines({ status: "result", curve_comparison: { value: null, reason: "bill comparison under review (decision 98(2))",
    published_investment_rate: 4.283, converted_value: 4.3001, conversion: "investment rate converted to semi-annual compounding", days: 90, year_basis: 365 } });
  assert.equal(hidden[0], "No curve comparison: bill comparison under review (decision 98(2)).");
});
