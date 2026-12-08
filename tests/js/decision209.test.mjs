// Decision 209(2): the futures data status, one quiet line on Portfolio Risk and the home page's tile.
import { test } from "node:test";
import assert from "node:assert/strict";
import { dataStatus, NO_FUTURES } from "../../static/js/export_line.js";

const TAIL = "MacroLab expects a new weekly futures export each week (after Friday's close); import it on the Import data page.";

test("209(2): the wording and the neutral level up to a week behind", () => {
  const s = dataStatus({ state: "overdue", E: "2026-12-04", store_last: "2026-12-03" });
  assert.equal(s.text, `Futures prices: stored to 3 Dec 2026. ${TAIL}`);
  assert.equal(s.level, "neutral");
  assert.equal(dataStatus({ state: "current", E: "2026-12-04", store_last: "2026-12-04" }).level, "neutral");
  assert.equal(dataStatus({ state: "overdue", E: "2026-12-04", store_last: "2026-11-27" }).level, "neutral");   // 7 days
});

test("209(2): amber after a week, red only past three weeks", () => {
  assert.equal(dataStatus({ state: "overdue", E: "2026-12-04", store_last: "2026-11-26" }).level, "amber");     // 8 days
  assert.equal(dataStatus({ state: "overdue", E: "2026-12-04", store_last: "2026-11-13" }).level, "amber");     // 21 days
  assert.equal(dataStatus({ state: "overdue", E: "2026-12-04", store_last: "2026-11-12" }).level, "red");       // 22 days
});

test("209(2): no futures stored, and no answer", () => {
  assert.equal(dataStatus({ state: "none", E: "2026-12-04", store_last: null }).text, NO_FUTURES);
  assert.equal(NO_FUTURES, "No futures prices stored: Portfolio Risk works on stocks, funds and imported series; futures " +
    "need a weekly export (see Import data).");
  assert.equal(dataStatus(null), null);
});
