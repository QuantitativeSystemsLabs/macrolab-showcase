// Decision 143(8): the /fund staleness line's rendering (static/js/fund_status.js); the rule itself is the server's
// (lab1_refresh.data_status), tested in tests/test_decision143.py.

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { statusLine } from "../../static/js/fund_status.js";

const read = (p) => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");

test("current: the muted line; behind: the warning colour, the input named", () => {
  const cur = statusLine({ state: "current", text: "Data through 2026-11-25: fund 2026-11-25; factors 2026-11-25" });
  assert.deepEqual(cur, { text: "Data through 2026-11-25: fund 2026-11-25; factors 2026-11-25", cls: "fund-status" });
  const behind = statusLine({ state: "behind", text: "Data through 2026-11-19: fund 2026-11-25; factors 2026-11-19; behind: VIX (2026-11-19)" });
  assert.equal(behind.cls, "fund-status fund-status-behind");
  assert.ok(behind.text.endsWith("behind: VIX (2026-11-19)"));
  assert.equal(statusLine(null), null);
});

test("the H.15 lag is the server's rule: a current answer with a one-day-older DGS10 renders muted", () => {
  const s = statusLine({ state: "current", text: "Data through 2026-11-24: fund 2026-11-25; factors 2026-11-24" });
  assert.equal(s.cls, "fund-status");
});

test("the line's place and style", () => {
  assert.ok(read("static/index.html").includes('<p class="caption fund-status" id="fund-data-status" hidden></p>'));
  assert.ok(read("static/js/main.js").includes("/data-status`"));
  assert.ok(read("static/css/tearsheet.css").includes(".fund-status.fund-status-behind { color: var(--neg); }"));
});
