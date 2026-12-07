// Decision 107, Part C (/calendar): the week control (V1) and US bill titles by current term (107(11)).
// Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { weekForDate, stepWeek, weekNav } from "../../static/js/calendar_core.js";
import { auctionTitle, shortTitle } from "../../static/js/auction_core.js";

const WEEKS = ["2026-11-15", "2026-11-22"];

test("107(1) V1: date to week, a Sunday and a Saturday, and out of range", () => {
  assert.deepEqual(weekForDate("2026-11-22", WEEKS), { week: "2026-11-22", note: "" });    // a Sunday: its own week
  assert.deepEqual(weekForDate("2026-11-28", WEEKS), { week: "2026-11-22", note: "" });    // a Saturday: the same week
  assert.equal(weekForDate("2026-11-21", WEEKS).week, "2026-11-15");
  const after = weekForDate("2026-12-20", WEEKS);
  assert.equal(after.week, "2026-11-22");
  assert.match(after.note, /after the stored weeks 2026-11-15 to 2026-11-22: showing the latest stored week/);
  assert.equal(weekForDate("2026-10-01", WEEKS).week, "2026-11-15");
  assert.equal(weekForDate("2026-10-01", []).week, "2026-09-27");
});

test("107(1) V1: one-week steps, greyed beyond the stored weeks", () => {
  assert.equal(stepWeek("2026-11-22", -1, WEEKS), "2026-11-15");
  assert.equal(stepWeek("2026-11-22", 1, WEEKS), "2026-11-22");                            // clamped to the last stored week
  assert.deepEqual(weekNav("2026-11-22", WEEKS), { prev: true, next: false });
  assert.deepEqual(weekNav("2026-11-15", WEEKS), { prev: false, next: true });
});

test("107(11): bills by current term, notes unchanged", () => {
  const bill = (o) => ({ country: "us", security_type: "Bill", ...o });
  assert.equal(auctionTitle(bill({ security_desc: "4-Week Bill", security_term: "4-Week", original_security_term: "17-Week", reopening: "Yes" })),
    "US 4-Week Bill auction (reopening of a 17-week bill)");
  assert.equal(shortTitle(bill({ security_desc: "8-Week Bill", security_term: "8-Week", original_security_term: "17-Week", reopening: "Yes" })),
    "8-Week Bill (reopening of a 17-week bill)");
  assert.equal(auctionTitle(bill({ security_desc: "17-Week Bill", security_term: "17-Week", original_security_term: "17-Week", reopening: "No" })),
    "US 17-Week Bill auction");
  assert.equal(auctionTitle({ country: "us", security_type: "Note", security_desc: "9-Year 10-Month Note", security_term: "9-Year 10-Month",
    original_security_term: "10-Year", reopening: "Yes" }), "US 10-Year Note auction (reopening, 9-Year 10-Month remaining)");
});

import { sanitizeFilters, TYPES } from "../../static/js/calendar_core.js";

test("109(4c): 'unlisted' is a type, ticked by default and for filters saved before it existed", () => {
  assert.ok(TYPES.includes("unlisted"));
  const old = { type: ["inflation", "growth"], known_types: ["inflation", "growth", "labour", "central bank and speeches", "surveys", "housing", "other", "auction"] };
  assert.ok(sanitizeFilters(old).type.includes("unlisted"));
});
