// Decision 106(1): the calendar's German deadline texts follow the server's join result (bid_deadline_note)
// (static/js/auction_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { deDeadlineNote, deCalendarEvent, deDetailLines } from "../../static/js/auction_core.js";

const bill = { country: "de", kind: "bubill", reopening: "Yes", security_id: "DE000BU0E394", status: "result",
  tender_id: "X20260113", security_desc: "Bubills March 2026 issue (12 months), due 17.03.2027, residual 3 months",
  product_class: "Reopening treasury discount papers", auction_date: "2026-11-23", close_time_local: "", close_time_utc: "",
  value_date: "2026-11-25", maturity_date: "2027-03-17" };
const NOT_STORED = "bid deadline not stored (tender announcement not read)";

test("106(1): not stored, not published, and the fallback", () => {
  assert.equal(deDeadlineNote({ ...bill, bid_deadline_note: NOT_STORED }), "not stored (tender announcement not read)");
  assert.equal(deDeadlineNote({ ...bill, bid_deadline_note: "bid deadline not published" }), "not published");
  assert.equal(deDeadlineNote(bill), "not published");                              // no server note: never a usual time
});

test("106(1): the untimed calendar entry and the Bidding line say 'not stored'", () => {
  const row = { ...bill, bid_deadline_note: NOT_STORED };
  assert.equal(deCalendarEvent(row).time_raw, `${NOT_STORED} (auction 2026-11-23, Frankfurt)`);
  assert.equal(Object.fromEntries(deDetailLines(row)).Bidding, `2026-11-23; ${NOT_STORED}`);
});
