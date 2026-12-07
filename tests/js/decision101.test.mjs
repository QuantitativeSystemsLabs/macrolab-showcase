// Decision 101, Part B: German titles with the remaining term (101(8)), an allotment's bid deadline from its tender's
// announcement, the computed stop yield (101(5)) and "ET" on the side panel's US lines (101(7)).
// Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { deTitle, deRemaining, deDetailLines, deComparisonLines, panelLine } from "../../static/js/auction_core.js";

const bubill = { country: "de", kind: "bubill", reopening: "Yes", security_id: "DE000BU0E394",
  security_desc: "Bubills March 2026 issue (12 months), due 17.03.2027, residual 3 months",
  product_class: "Reopening treasury discount papers", auction_date: "2026-11-23", maturity_date: "2027-03-17" };
const bund = { country: "de", kind: "bund", reopening: "Yes", security_id: "DE000BU2Z072", status: "result",
  security_desc: "3 % Federal bond issue of 2026 (2036)", product_class: "Reopening federal bonds", quotation: "Price",
  auction_date: "2026-11-25", value_date: "2026-11-27", maturity_date: "2036-08-15", coupon_rate: "3",
  bid_from_local: "08:00 CET", close_time_local: "11:30 CET", close_time_utc: "2026-11-25T10:30:00Z",
  stop_price: "101.20", average_price: "101.25", average_yield: "2.851" };

test("101(8): titles carry the remaining term of a reopening when it differs from the original", () => {
  assert.equal(deRemaining(bubill), "3 months");
  assert.equal(deTitle(bubill), "DE 12-Month Bubill auction (reopening, 3 months remaining)");
  assert.equal(deTitle(bund), "DE 10-Year Bund auction (reopening, 9 years 8 months remaining)");
  const fresh = { ...bund, reopening: "", security_desc: "2.5 % Federal bond issue of 2026 (2036)", value_date: "2026-08-15" };
  assert.equal(deTitle(fresh), "DE 10-Year Bund auction");
  const full = { ...bund, value_date: "2026-08-15" };                       // exactly the original 10 years left
  assert.equal(deTitle(full), "DE 10-Year Bund auction (reopening)");
});

test("101(8): an allotment shows the bid deadline its tender published, else the note", () => {
  const d = Object.fromEntries(deDetailLines(bund).map(([k, v]) => [k, v]));
  assert.equal(d.Bidding, "2026-11-25, bid deadline 11:30 CET (Frankfurt; from the tender's announcement)");
  const bare = Object.fromEntries(deDetailLines({ ...bund, close_time_local: "", close_time_utc: "" }).map(([k, v]) => [k, v]));
  assert.equal(bare.Bidding, "2026-11-25; bid deadline not published");                  // 106(1): no server note
  const unread = { ...bund, close_time_local: "", close_time_utc: "", bid_deadline_note: "bid deadline not stored (tender announcement not read)" };
  assert.equal(Object.fromEntries(deDetailLines(unread).map(([k, v]) => [k, v])).Bidding,
    "2026-11-25; bid deadline not stored (tender announcement not read)");
});

test("101(5): the stop yield computed from the lowest accepted price, and average − stop", () => {
  const c = { value: 2.84, model_price: 101.3, years: 9.72, auction_value: 2.851, label: "L", method: "m",
    check: { ok: true, convention: "c", computed: 2.851, published: 2.851 },
    stop_yield_computed: 2.8567, average_minus_stop_bp: -0.57 };
  const lines = deComparisonLines({ ...bund, curve_comparison: c }).map((l) => l.text);
  assert.ok(lines.includes("Stop yield (computed) 2.857%; average − stop: −0.6 bp"));
  const gated = deComparisonLines({ ...bund, curve_comparison: { value: null, reason: "r", check: { ok: false } } })
    .map((l) => l.text);
  assert.ok(!gated.some((t) => t.startsWith("Stop yield")));                // never where the gate fails
});

test("101(7): the side panel's US lines name their zone", () => {
  const us = { security_id: "91282CSA0", security_desc: "7-Year Note", security_term: "7-Year", kind: "note",
    auction_date: "2026-11-25", close_time_ny: "2026-11-25T11:30:00-05:00", status: "announced", offering_amount: "44000000000" };
  assert.equal(panelLine(us), "Wed 25 Nov 11:30 ET · 7-Year Note · $44.0 bn");
});
