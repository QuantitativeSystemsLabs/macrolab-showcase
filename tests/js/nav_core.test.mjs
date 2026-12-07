// The shared header's freshness dot and the home page's group lines (static/js/nav_core.js, decision 69(3), B1;
// decision 109(6): the dot uses the card-dot statuses). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { dotState, groupLines } from "../../static/js/nav_core.js";

const S = (source, group, status) => ({ source, group, status });
const healthy = [S("us", "curves", "up to date"), S("de", "curves", "up to date"),
                 S("fed", "policy", "scheduled checks"), S("ons", "macro", "scheduled checks"),
                 S("calendar", "calendar", "scheduled checks")];

test("green when every dated source is up to date; scheduled sources never change it", () => {
  assert.equal(dotState(healthy), "green");
  assert.equal(dotState(healthy.filter((s) => s.status === "scheduled checks")), "green");
});

test("109(6): amber for awaiting the next cloud refresh and for not yet published", () => {
  assert.equal(dotState([...healthy, S("us_real", "curves", "awaiting cloud refresh")]), "amber");
  assert.equal(dotState([...healthy, S("fr_tec", "curves", "no newer date published")]), "amber");
});

test("109(6): red for behind and for failed, over any amber", () => {
  assert.equal(dotState([...healthy, S("us_real", "curves", "behind")]), "red");
  assert.equal(dotState([...healthy, S("ecb", "policy", "failed")]), "red");
  assert.equal(dotState([...healthy, S("fr_tec", "curves", "no newer date published"), S("us_real", "curves", "behind")]), "red");
});

test("unknown without sources", () => {
  assert.equal(dotState([]), "unknown");
  assert.equal(dotState(null), "unknown");
});

test("one line per group, in order, naming waiting, behind and failed sources", () => {
  const lines = groupLines([...healthy, S("us_real", "curves", "behind"), S("fr_tec", "curves", "no newer date published"),
    S("ecb", "policy", "failed")]);
  assert.deepEqual(lines.map((l) => l.group), ["curves", "policy", "macro", "calendar"]);
  assert.equal(lines[0].text, "Curves: 2 current, 1 awaiting data (fr_tec), 1 behind (us_real)");
  assert.equal(lines[0].state, "red");
  assert.equal(lines[1].text, "Policy rates: 1 current, 1 failed (ecb)");
  assert.equal(lines[1].state, "red");
  assert.equal(lines[3].text, "Calendar: 1 current");
  assert.equal(groupLines([...healthy, S("ea", "curves", "awaiting cloud refresh")])[0].state, "amber");
});

test("paused sources (decision 73) are listed and never turn the dot red or amber", () => {
  const xs = [S("us", "curves", "up to date"), S("fed", "policy", "paused"), S("boe", "policy", "scheduled checks"),
              S("us_macro", "macro", "paused")];
  assert.equal(dotState(xs), "green");
  const lines = groupLines(xs);
  assert.equal(lines[1].text, "Policy rates: 1 current, 1 paused (fed)");
  assert.equal(lines[1].state, "green");
  assert.equal(lines[2].text, "Macro panels: 0 current, 1 paused (us_macro)");
});
