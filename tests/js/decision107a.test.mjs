// Decision 107, Part A (/curves layout): freshness wording and dot (A4, A5), the active section link (A2), the readings
// panel default (A1). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { freshnessText, freshDot } from "../../static/js/curves_refresh.js";
import { activeSection } from "../../static/js/scroll_core.js";
import { readingsOpen, saveReadings, READINGS_KEY } from "../../static/js/curves_panel.js";

const fr = { source: "fr_tec", name: "France (CNO-TEC)", rule: "r", rule_basis: "stated", cloud: false,
  last_stored: "2026-11-24", expected_latest: "2026-11-25", last_check_local: "2026-11-25 06:31" };

test("107(11) A5: expected but not yet published, with and without a re-check left", () => {
  const a = freshnessText({ ...fr, status: "no newer date published", recheck_after_local: "2026-11-25 09:31" });
  assert.equal(a.text, "Data to Tue 24 Nov 2026 · expected 25 Nov · not yet published (checked 06:31; re-check after 09:31)");
  const b = freshnessText({ ...fr, status: "no newer date published", recheck_after_local: null });
  assert.equal(b.text, "Data to Tue 24 Nov 2026 · expected 25 Nov · not yet published (checked 06:31; no re-check left today)");
  const c = freshnessText({ ...fr, status: "up to date", last_stored: "2026-11-25" });
  assert.match(c.text, /expected 25 Nov · up to date · checked 06:31$/);         // "up to date" only when stored = expected
  assert.ok(!a.text.includes("up to date"));
});

test("107(4) A4: dot colour per status", () => {
  assert.equal(freshDot({ status: "up to date" }), "green");
  assert.equal(freshDot({ status: "no newer date published" }), "amber");
  assert.equal(freshDot({ status: "behind" }), "red");
  assert.equal(freshDot({ status: "failed" }), "red");
  assert.equal(freshDot({ status: "scheduled checks" }), "grey");
  assert.equal(freshDot({ status: "paused" }), "grey");
  assert.equal(freshDot(undefined), "grey");
});

test("107(9) A2: the active section is the last one past the pinned row", () => {
  assert.equal(activeSection([-500, 64, 900], 31), 1);           // an anchor jump lands 64 px down: that section
  assert.equal(activeSection([200, 900, 1500], 31), 0);          // above every section: the first link
  assert.equal(activeSection([-900, -100, null, 70], 31), 3);    // a missing section is skipped
});

test("107(2) A1: the readings panel is closed unless this browser opened it", () => {
  const mem = new Map();
  const store = { getItem: (k) => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, v) };
  assert.equal(readingsOpen(store), false);
  saveReadings(store, true);
  assert.equal(mem.get(READINGS_KEY), "open");
  assert.equal(readingsOpen(store), true);
  assert.equal(readingsOpen({ getItem() { throw new Error("no storage"); } }), false);
});
