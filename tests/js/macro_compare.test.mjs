// Decision 94(5): the Macro comparison's pure logic (static/js/macro_compare_core.js) and its address items
// (chart_core encodeState / decodeState). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { compareRows, sideOf, policySide, difference, diffSeries, coreClass, measureOf, choices, parseMc, periodDate,
  chartIndicators, MC_DEFAULT } from "../../static/js/macro_compare_core.js";
import { encodeState, decodeState, isLinkState } from "../../static/js/chart_core.js";

const fresh = { as_known: false, revised: false };
const row = (key, name, ak, rv, period, extra = {}) => ({
  key, name, definition: extra.definition || `${name} definition`, reference_period: period,
  ...(extra.family ? { measure_family: extra.family } : {}),
  as_known: ak === null ? null : { value: ak, reference_period: extra.akPeriod || period, ...(extra.ak || {}) },
  revised: { value: rv }, stale: extra.stale || fresh, ...(extra.row || {}),
});
const usPanel = { rows: [
  row("cpi", "CPI", 3.7, 3.7, "2026-09", { family: "national", ak: { measure_family: "national" } }),
  row("core_cpi", "Core CPI", 2.5, 2.5, "2026-09", { family: "national", ak: { measure_family: "national" },
    definition: "CPI less food and energy (CPILFESL)." }),
  row("gdp", "Real GDP growth", 3.4, 3.4, "2026-Q3"),
  row("unemployment", "Unemployment rate", 4.1, 4.1, "2026-10"),
] };
const eaPanel = { rows: [
  row("cpi", "HICP", 4.0, 4.0, "2026-10", { family: "harmonised", ak: { measure_family: "harmonised" } }),
  row("core_cpi", "Core HICP", 2.6, 2.6, "2026-10", { family: "harmonised", ak: { measure_family: "harmonised" },
    definition: "HICP excluding energy, food, alcohol and tobacco." }),
  row("services_cpi", "Services HICP", 3.3, 3.3, "2026-10", { family: "harmonised", ak: { measure_family: "harmonised" } }),
  row("gdp", "Real GDP growth", 1.6, 1.7, "2026-Q3"),
  row("unemployment", "Unemployment rate", 6.5, 6.5, "2026-09"),
] };
const fed = { kind: "range", lower: 3.75, upper: 4.0, bank: "fed", changed_on: "2026-09-17", label: "Fed funds target range" };
const ecb = { kind: "single", value: 2.5, bank: "ecb", changed_on: "2026-09-16", label: "Deposit facility rate" };
const byKey = (rows) => Object.fromEntries(rows.map((r) => [r.key, r]));

test("difference A − B and its sign; a swap flips the sign", () => {
  const ab = byKey(compareRows({ us: usPanel, ea: eaPanel }, { us: fed, ea: ecb }, "us", "ea"));
  const ba = byKey(compareRows({ us: usPanel, ea: eaPanel }, { us: fed, ea: ecb }, "ea", "us"));
  assert.ok(Math.abs(ab.headline.diff - (3.7 - 4.0)) < 1e-12);
  for (const k of ["headline", "core", "gdp", "unemployment", "policy"]) assert.ok(Math.abs(ab[k].diff + ba[k].diff) < 1e-12, k);
  assert.equal(difference(null, 1), null);
  assert.deepEqual(diffSeries([1, null, 3], [0.5, 2, null]), [0.5, null, null]);
});

test("(a) national CPI vs HICP-type, (b) core definitions differ, (c) different months / quarters", () => {
  const r = byKey(compareRows({ us: usPanel, ea: eaPanel }, { us: fed, ea: ecb }, "us", "ea"));
  assert.ok(r.headline.notes.includes("national CPI vs HICP-type") && r.headline.diff !== null);
  assert.ok(r.core.notes.includes("core definitions differ"));
  assert.ok(r.core.title.includes("CPI less food and energy") && r.core.title.includes("alcohol and tobacco"));
  assert.ok(r.headline.notes.includes("different months"));
  assert.ok(!r.gdp.notes.includes("different quarters"));
  const late = { rows: usPanel.rows.map((x) => (x.key === "gdp" ? row("gdp", "Real GDP growth", 3.0, 3.0, "2026-Q2") : x)) };
  assert.ok(byKey(compareRows({ us: late, ea: eaPanel }, {}, "us", "ea")).gdp.notes.includes("different quarters"));
  assert.equal(coreClass("CPI 12-month rate excluding energy, food, alcoholic beverages and tobacco"), "x-efat");
  assert.equal(coreClass("CPI less food and energy"), "x-fe");
  // decision 95(2): by the server's field, never the name; an as-known OECD national CPI in a HICP row is national
  const deRow = { name: "HICP", measure_family: "harmonised", as_known: { measure_family: "national" } };
  assert.equal(measureOf(deRow, true), "national");
  assert.equal(measureOf(deRow, false), "harmonised");
  assert.equal(measureOf({ name: "HICP" }, false), "unknown");
  // the UK CPI is harmonised: UK vs EA / DE / FR / IT has no measure note; US vs UK has one
  const ukPanel = { rows: [row("cpi", "CPI", 3.6, 3.6, "2026-10", { family: "harmonised", ak: { measure_family: "harmonised" } })] };
  for (const other of ["ea", "de", "fr", "it"]) {
    const x = byKey(compareRows({ uk: ukPanel, [other]: eaPanel }, {}, "uk", other));
    assert.ok(!x.headline.notes.some((n) => /HICP|measure/.test(n)), other);
  }
  assert.ok(byKey(compareRows({ us: usPanel, uk: ukPanel }, {}, "us", "uk")).headline.notes.includes("national CPI vs HICP-type"));
  const jpPanel = { rows: [row("cpi", "CPI", 1.0, 1.0, "2026-09", { family: "national", ak: { measure_family: "national" } })] };
  assert.ok(byKey(compareRows({ jp: jpPanel, de: eaPanel }, {}, "jp", "de")).headline.notes.includes("national CPI vs HICP-type"));
  const unk = { rows: [row("cpi", "HICP", 1.0, 1.0, "2026-10", { family: "harmonised", ak: { measure_family: "unknown" } })] };
  assert.ok(byKey(compareRows({ de: unk, us: usPanel }, {}, "de", "us")).headline.notes.includes("measure unclear"));
});

test("(d) a stale side gives no difference; (e) as-known missing falls back to revised", () => {
  const jp = { rows: [row("cpi", "CPI", -0.4, -0.5, "2021-06", { ak: { stale: true }, stale: { as_known: true, revised: true } })] };
  const r = byKey(compareRows({ jp, us: usPanel }, {}, "jp", "us"));
  assert.equal(r.headline.diff, null);
  assert.ok(r.headline.notes.includes("stale: JP 2021-06"));
  assert.deepEqual(r.core.notes, ["JP: not in MacroLab"]);
  const noAk = { rows: [row("cpi", "HICP", null, 2.9, "2026-09")] };
  const f = byKey(compareRows({ de: noAk, us: usPanel }, {}, "de", "us"));
  assert.ok(f.headline.notes.includes("DE revised (as-known unavailable)"));
  assert.ok(Math.abs(f.headline.diff - (2.9 - 3.7)) < 1e-12);
  const moved = row("cpi", "CPI", null, 3.0, "2026-09", { family: "national",
    row: { stale_as_known: { value: 1.0, reference_period: "2025-12", measure_family: "national" } } });
  assert.deepEqual(sideOf(moved, "as-known"), { value: 1.0, period: "2025-12", stale: true, measure: "national", basis: "as known" });
  assert.equal(sideOf(moved, "revised").value, 3.0);
});

test("(f) a policy range counts as its midpoint; services only when both sides have it", () => {
  const r = byKey(compareRows({ us: usPanel, ea: eaPanel }, { us: fed, ea: ecb }, "us", "ea"));
  assert.ok(Math.abs(r.policy.diff - (3.875 - 2.5)) < 1e-12);
  assert.deepEqual(r.policy.notes, ["Fed: midpoint of the target range"]);
  assert.equal(policySide(fed).value, 3.875);
  assert.equal(r.services, undefined);
  const same = byKey(compareRows({ fr: eaPanel, it: eaPanel }, { fr: ecb, it: ecb }, "fr", "it"));
  assert.equal(same.policy.diff, 0);
  assert.ok(same.services && same.services.diff === 0);
  assert.deepEqual(chartIndicators(compareRows({ us: usPanel, ea: eaPanel }, { us: fed, ea: ecb }, "us", "ea")).map((x) => x.key),
    ["headline", "core", "gdp", "unemployment", "policy"]);
});

test("A = B is refused; each chooser skips the other's country", () => {
  assert.throws(() => compareRows({}, {}, "us", "us"));
  assert.ok(!choices("ea").some(([c]) => c === "ea") && choices("ea").length === 6);
  assert.equal(parseMc("us,us"), null);
  assert.deepEqual(parseMc("uk,de"), ["uk", "de"]);
  assert.deepEqual(MC_DEFAULT, ["us", "ea"]);
});

test("URL round trip: mc and mcv, defaults left out", () => {
  assert.equal(encodeState({ mc: ["us", "ea"], mcv: "as-known" }), "");
  assert.equal(encodeState({ mc: ["jp", "us"], mcv: "revised" }), "?mc=jp,us&mcv=revised");
  assert.deepEqual(decodeState("?mc=jp,us&mcv=revised"), { mc: ["jp", "us"], mcv: "revised" });
  assert.deepEqual(decodeState("?mc=us,us&mcv=bogus"), {});
  assert.deepEqual(decodeState("?mc=xx,us"), {});
  assert.ok(isLinkState("?mc=uk,de"));
});

test("period labels to chart dates", () => {
  assert.equal(periodDate("2026-10"), "2026-10-01");
  assert.equal(periodDate("2026-Q3"), "2026-07-01");
});
