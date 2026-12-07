// Decision 85: the signed-difference formatter (85(3), static/js/format.js) and L2-8 step 3, the hover card's rows
// (84(4), chart_core.hoverRows). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { hoverRows } from "../../static/js/chart_core.js";
import { fmtSigned } from "../../static/js/format.js";

test("fmtSigned: round half away from zero first, sign only when non-zero", () => {
  assert.equal(fmtSigned(0.004, 2, "pp"), "0.00 pp");
  assert.equal(fmtSigned(-0.004, 2, "pp"), "0.00 pp");
  assert.equal(fmtSigned(0.005, 2, "pp"), "+0.01 pp");
  assert.equal(fmtSigned(-0.005, 2, "pp"), "−0.01 pp");
  assert.equal(fmtSigned(-0.0, 2, "pp"), "0.00 pp");
  assert.equal(fmtSigned(1.005, 2), "+1.01");                                  // binary noise cleaned before rounding
  assert.equal(fmtSigned(-4.97, 2, "bp"), "−4.97 bp");
  assert.equal(fmtSigned(0.4, 0, "bp"), "0 bp");
  assert.equal(fmtSigned(null, 2, "pp"), "—");
});

const pts = (pairs, extra = {}) => pairs.map(([years, value]) => ({ years, value, ...extra }));

const series = [
  { kind: "overlay", label: "2026-10-20 (1M earlier)", color: "var(--muted)", dash: "5 4", digits: 2, points: pts([[2, 3.6], [10, 4.1]]) },
  { kind: "pin", label: "2026-08-20 (pinned)", hoverLabel: "2026-08-20", pinDate: "2026-08-20", color: "var(--pin-3)", dash: "8 3 2 3", digits: 2, points: pts([[2, 3.7], [10, 4.2], [0.333, 3.9]]) },
  { kind: "main", label: "2026-11-20", color: "var(--accent)", digits: 2, points: pts([[2, 3.5], [10, 4.0], [0.333, 3.8]]) },
  { kind: "pin", label: "2025-11-20 (pinned)", hoverLabel: "2025-11-20", pinDate: "2025-11-20", color: "var(--pin-1)", dash: "6 3", digits: 2, points: pts([[2, 4.2], [10, 4.4]]) },
  { kind: "real", label: "real (par, TIPS) 2026-11-20", color: "var(--cv-us)", dash: "6 3", digits: 2, points: pts([[10, 1.9]]) },
];

test("order: main, then pins by date, then overlays; values and decimals unchanged", () => {
  const rows = hoverRows(series, 10);
  assert.deepEqual(rows.map((r) => [r.group, r.label, r.value]), [
    ["main", "2026-11-20", 4.0],
    ["pin", "2025-11-20", 4.4],
    ["pin", "2026-08-20", 4.2],
    ["overlay", "2026-10-20 (1M earlier)", 4.1],
    ["overlay", "real (par, TIPS) 2026-11-20", 1.9],
  ]);
  assert.equal(rows[1].color, "var(--pin-1)");
  assert.equal(rows[1].dash, "6 3");
  assert.equal(rows[0].digits, 2);
});

test("a pin or overlay without the tenor gives null (shown —); nothing interpolated", () => {
  const rows = hoverRows(series, 0.333);
  const by = Object.fromEntries(rows.map((r) => [r.label, r.value]));
  assert.equal(by["2026-11-20"], 3.8);
  assert.equal(by["2026-08-20"], 3.9);
  assert.equal(by["2025-11-20"], null);                                         // the older pin lacks 4 months
  assert.equal(by["real (par, TIPS) 2026-11-20"], null);
  assert.equal(by["2026-10-20 (1M earlier)"], null);
  const mainless = hoverRows([{ kind: "main", label: "m", color: "x", points: pts([[1, 1]]) }], 2);
  assert.deepEqual(mainless.map((r) => [r.group, r.value]), [["main", null]]);  // 86(1): a main curve without it: "—"
});

test("comparison pins: one row per country and date, labelled by both, native kept for main curves", () => {
  const cmp = [
    { kind: "compare", label: "US", color: "var(--cv-us)", digits: 3, points: pts([[10, 4.1]], { native: 4.05 }) },
    { kind: "compare", label: "DE", color: "var(--cv-de)", digits: 3, points: pts([[10, 2.7]], { native: 2.7 }) },
    { kind: "pin", hoverLabel: "US · 2026-05-20", pinDate: "2026-05-20", country: "us", color: "var(--cv-us)", dash: "5 4", digits: 3, points: pts([[10, 4.3]]) },
    { kind: "pin", hoverLabel: "DE · 2026-05-20", pinDate: "2026-05-20", country: "de", color: "var(--cv-de)", dash: "5 4", digits: 3, points: pts([[9.5, 2.5]]) },
  ];
  const rows = hoverRows(cmp, 10);
  assert.deepEqual(rows.map((r) => [r.label, r.value, r.native]), [
    ["US", 4.1, 4.05], ["DE", 2.7, 2.7], ["US · 2026-05-20", 4.3, null], ["DE · 2026-05-20", null, null],
  ]);
  assert.equal(rows[2].dash, "5 4");
  assert.equal(rows[2].digits, 3);
});
