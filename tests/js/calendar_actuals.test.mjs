// Decision 110 (B1-B3): the actual's colour, the cross-check mark, the revised previous, the row signature and the
// polling rule (static/js/calendar_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { bwClass, crossMark, previousText, rowSig, shouldPoll } from "../../static/js/calendar_core.js";

test("better/worse as published: 1 better, 2 worse, 0 neither", () => {
  assert.equal(bwClass(1), "bw-better");
  assert.equal(bwClass(2), "bw-worse");
  assert.equal(bwClass(0), "");
  assert.equal(bwClass(null), "");
});

test("cross-check mark with basis, official value and source in the hover", () => {
  const m = crossMark({ mark: "✓", basis: "first release", period: "2026-10", official_text: "3.6%",
                        source_label: "ONS MM23 D7G7, released 18 Nov 2026", revision_check: null });
  assert.equal(m.text, "✓");
  assert.equal(m.cls, "xc-ok");
  assert.equal(m.title, "Equals the official value (first release, 2026-10) · MacroLab: 3.6% (ONS MM23 D7G7, released 18 Nov 2026)");
  const p = crossMark({ mark: "pending", basis: "latest official", period: "2026-Q3", official_text: "3.4%",
                        source_label: "A191RL1Q225SBEA, latest stored official value",
                        note: "the official value stored predates this release",
                        revision_check: { mark: "✓", period: "2026-09", official_text: "3.5%", basis: "release of 2026-11-18" } });
  assert.equal(p.text, "pending");
  assert.match(p.title, /^Official value pending \(latest official, 2026-Q3\)/);
  assert.match(p.title, /predates this release · Revised previous ✓ \(2026-09: MacroLab 3\.5%, release of 2026-11-18\)$/);
  assert.equal(crossMark({ mark: "≠", basis: "first release", period: "2026-10" }).cls, "xc-diff");
  assert.equal(crossMark(null), null);
});

test("previous shows the page's revision", () => {
  assert.equal(previousText({ previous_text: "1.8%", actual: { revision: { text: "1.9%" } } }), "1.8% → 1.9%");
  assert.equal(previousText({ previous_text: "1.8%", actual: { revision: null } }), "1.8%");
  assert.equal(previousText({ previous_text: "", actual: null }), "—");
});

test("a row's signature changes with its live fields only", () => {
  const e = { impact: "High", forecast_text: "0.3%", previous_text: "0.2%", actual: null, cross_check: null, macrolab: null };
  const s = rowSig(e);
  assert.equal(rowSig({ ...e, title: "renamed elsewhere" }), s);
  assert.notEqual(rowSig({ ...e, actual: { text: "0.4%", better_worse: 1 } }), s);
});

test("polls only while a release time is within 6 minutes or being read", () => {
  assert.equal(shouldPoll({ active: [{ seconds_to_release: 900 }] }), false);
  assert.equal(shouldPoll({ active: [{ seconds_to_release: 360 }] }), true);
  assert.equal(shouldPoll({ active: [{ seconds_to_release: -120 }] }), true);
  assert.equal(shouldPoll({ active: [] }), false);
  assert.equal(shouldPoll(null), false);
});
