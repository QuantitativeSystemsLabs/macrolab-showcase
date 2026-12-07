// Decision 159(3): the data line names AQR's lag once and keeps the lagging style (the text comes from the server).
import { test } from "node:test";
import assert from "node:assert/strict";
import { statusLine } from "../../static/js/fund_status.js";

test("159(3): AQR's lag segment shows in the lagging style, with no second 'behind:' entry", () => {
  const text = "Data through 2026-10-31: fund 2026-10-31; factors 2026-11-25; AQR TSMOM 2026-05 (published with a lag; 5 months behind the fund)";
  const s = statusLine({ state: "behind", text, aqr_lag_months: 5 });
  assert.equal(s.cls, "fund-status fund-status-behind");
  assert.equal(s.text.match(/AQR TSMOM/g).length, 1);
  assert.ok(!/behind: AQR/.test(s.text));
  assert.equal(statusLine({ state: "current", text: "…; AQR TSMOM 2026-10" }).cls, "fund-status");
});
