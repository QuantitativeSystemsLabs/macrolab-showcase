// Decision 142, Part B: the weekly export line (static/js/export_line.js) on /factors and the home page, and the
// weekly-rows note of 142(1) in /factors' visible window line (factors_read.windowLine).

import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import { exportLine, EXPORT_CLASS } from "../../static/js/export_line.js";
import { windowLine, WEEKLY_ROWS_PREFIX } from "../../static/js/factors_read.js";

const read = (p) => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");
const DUE = "Weekly export due: the 2026-11-27 settlement is available; the store ends 2026-11-24. Export after the close " +
  "(back-adjust on and off), put the files in the inbox and run import-futures.";

test("the export line: due as a reminder, overdue as a warning, nothing when current", () => {
  assert.deepEqual(exportLine({ state: "due", text: DUE }), { text: DUE, cls: "export-due", state: "due" });
  const over = exportLine({ state: "overdue", text: "Weekly export overdue since 2026-11-27: the store ends 2026-11-24 (1 business day overdue)." });   // 143(1)
  assert.equal(over.cls, "export-overdue");
  assert.equal(exportLine({ state: "current", text: "" }), null);
  assert.equal(exportLine(null), null);
  assert.deepEqual(EXPORT_CLASS, { due: "export-due", overdue: "export-overdue" });
  assert.ok(read("static/css/tearsheet.css").includes(".export-line.export-overdue { color: var(--neg); }"));
});

test("the line's places: /factors beside the page status, the home page's Factor Lab tile", () => {
  // 209(2) supersedes the reminder's markup: the quiet data-status line, on /factors and the home tile
  assert.ok(read("static/factors.html").includes('<p class="caption data-status" id="fx-export-line">'));
  assert.ok(read("static/home.html").includes('<span class="caption data-status" id="home-factor-export" hidden></span>'));
  assert.ok(read("static/js/factors.js").includes('renderDataStatus($("fx-export-line"), s)'));
  assert.ok(read("static/js/home.js").includes('fetch("/api/factors/export-status")'));
});

test("the weekly-rows note shows in the window line on weekly only", () => {
  const note = `${WEEKLY_ROWS_PREFIX}; the week ending 2026-11-27 is not complete in the store (last date 2026-11-24)`;
  const s = { window: 252, frequency: "weekly", n: 51, start: "2025-12-05", end: "2026-11-20", notes: ["weekly returns compound …", note] };
  assert.equal(windowLine(s), `Window: 252 trading days, weekly returns · N = 51 (2025-12-05 to 2026-11-20) · ${note}`);
  assert.ok(!windowLine({ ...s, frequency: "daily" }).includes(WEEKLY_ROWS_PREFIX));
  assert.ok(!windowLine({ ...s, notes: [] }).includes(WEEKLY_ROWS_PREFIX));
});

test("143(1): the overdue count reads \"overdue\", one and several business days", () => {
  for (const [k, words] of [[1, "1 business day overdue"], [3, "3 business days overdue"]]) {
    const text = `Weekly export overdue since 2026-11-27: the store ends 2026-11-24 (${words}).`;
    const line = exportLine({ state: "overdue", text });
    assert.equal(line.text, text);
    assert.ok(!line.text.includes("behind") && line.cls === "export-overdue", String(k));
  }
});
