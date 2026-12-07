// Decision 91: links reproduce the sender's view (91(1)) and the side panel's builders (91(6), L2-8 step 9)
// (static/js/chart_core.js, static/js/panel_core.js). Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import { initialSettings, isLinkState } from "../../static/js/chart_core.js";
import { upcomingEvents, readingFromRow, readingRows, fmtReading, weekStart, POLICY_PATHS, PANEL_EVENT_CAP } from "../../static/js/panel_core.js";

const saved = { policy: true, cpi: true, real: false, cpiMode: "revised", hide: ["jp"], basis: "comparison" };

test("91(1): a link with date only ignores this browser's saved settings", () => {
  const s = initialSettings("?date=2026-11-20", saved);
  assert.deepEqual(s, { policy: false, cpi: false, real: false, cpiMode: "as-known", hide: [], basis: "native" });
  assert.equal(isLinkState("?date=2026-11-20"), true);
});

test("91(1): an empty query uses the saved settings; a link applies its own values", () => {
  assert.deepEqual(initialSettings("", saved), { policy: true, cpi: true, real: false, cpiMode: "revised", hide: ["jp"], basis: "comparison" });
  assert.equal(isLinkState(""), false);
  assert.equal(isLinkState("?junk=1"), false);                      // nothing MacroLab names: still a bare page
  assert.deepEqual(initialSettings("?ov=real&hide=us&basis=comparison", saved),
    { policy: false, cpi: false, real: true, cpiMode: "as-known", hide: ["us"], basis: "comparison" });
  assert.equal(initialSettings("?pins=2025-11-20", saved).policy, false);   // any named setting makes it a link
});

const ev = (t, impact, date, title, ccy = "USD") => ({ time_utc: t, impact, date_ny: date, time_ny: t.slice(11, 16), currency: ccy, title, uid: title });

test("91(6): upcoming events: high impact, from now on, in time order, at most 8, grouped by day", () => {
  const events = [
    ev("2026-11-23T13:30:00Z", "High", "2026-11-23", "past"),
    ev("2026-11-25T13:30:00Z", "High", "2026-11-25", "GDP"),
    ev("2026-11-24T00:30:00Z", "High", "2026-11-23", "AUD CPI", "AUD"),
    ev("2026-11-24T15:00:00Z", "Medium", "2026-11-24", "medium"),
    ...Array.from({ length: 9 }, (_, i) => ev(`2026-11-26T1${i}:00:00Z`, "High", "2026-11-26", `x${i}`)),
  ];
  const g = upcomingEvents(events, Date.parse("2026-11-23T20:00:00Z"));
  assert.deepEqual(g.map((d) => d.date), ["2026-11-23", "2026-11-25", "2026-11-26"]);
  assert.equal(g.reduce((n, d) => n + d.events.length, 0), PANEL_EVENT_CAP);
  assert.equal(g[0].events[0].title, "AUD CPI");
  assert.ok(!g.flatMap((d) => d.events).some((e) => e.title === "past" || e.title === "medium"));
  assert.equal(weekStart("2026-11-26"), "2026-11-22");
  assert.equal(weekStart("2026-11-22"), "2026-11-22");
});

test("91(6): readings use the macro panel's as-known rule, with the stale mark", () => {
  const usCpi = { key: "cpi", name: "CPI", reference_period: "2026-09", as_known: { value: 3.7172508442689933, reference_period: "2026-09" }, revised: { value: 3.7172508442689933 } };
  assert.deepEqual(readingFromRow(usCpi), { value: 3.7172508442689933, period: "2026-09", stale: false, note: "", basis: "as known" });
  assert.equal(fmtReading(readingFromRow(usCpi).value), "3.72");
  const jpCpi = { key: "cpi", name: "CPI", reference_period: "2021-06", as_known: { value: -0.4031, reference_period: "2021-06", stale: true }, revised: { value: -0.5 } };
  assert.deepEqual(readingFromRow(jpCpi), { value: -0.4031, period: "2021-06", stale: true, note: "stale, last 2021-06", basis: "as known" });
  assert.equal(fmtReading(-0.4031), "−0.40");
  const moved = { key: "gdp", reference_period: "2008-Q2", as_known: null, stale_as_known: { value: 1.1, reference_period: "2007-Q4" }, revised: { value: 0.4 } };
  assert.deepEqual(readingFromRow(moved), { value: 1.1, period: "2007-Q4", stale: true, note: "stale, last 2007-Q4", basis: "as known" });
  const revOnly = { key: "core_cpi", reference_period: "2023-04", as_known: null, revised: { value: 5.6 }, status: "revised only: x" };
  assert.deepEqual(readingFromRow(revOnly), { value: 5.6, period: "2023-04", stale: false, note: "revised only", basis: "revised" });
});

test("91(6): rows per country, the policy rate last, labels for what is shown", () => {
  const panel = { rows: [
    { key: "cpi", name: "HICP", reference_period: "2023-03", as_known: { value: 7.4, reference_period: "2023-03", measure: "OECD national CPI" }, revised: { value: 7.7 } },
    { key: "services_cpi", name: "Services HICP", reference_period: "2023-04", as_known: null, revised: { value: 4.8 } },
    { key: "unemployment", name: "Unemployment rate", reference_period: "2023-04", as_known: { value: 2.9, reference_period: "2023-04" }, revised: { value: 2.9 } },
  ] };
  const rows = readingRows(panel, { kind: "single", value: 3.25, changed_on: "2023-05-10", overlay_label: "ECB deposit facility rate (euro area)" });
  assert.deepEqual(rows.map((r) => r.label), ["CPI y/y (national)", "Unemployment", "Policy rate"]);   // no bank given here
  assert.deepEqual(rows[2].value, 3.25);
  assert.equal(rows[2].period, "since 2023-05-10");
  const fed = readingRows({ rows: [] }, { kind: "range", lower: 3.75, upper: 4, changed_on: "2026-09-17" });
  assert.equal(fmtReading(fed[0].value), "3.75–4.00");
  assert.deepEqual(POLICY_PATHS, ["us", "uk", "de", "jp"]);          // one request per central bank
});

test("92(3): the euro-area blocks label their row \"ECB deposit rate\"; others \"Policy rate\"", () => {
  const ecb = readingRows({ rows: [] }, { bank: "ecb", kind: "single", value: 2.5, changed_on: "2026-09-16" });
  assert.equal(ecb[0].label, "ECB deposit rate");
  for (const bank of ["fed", "boe", "boj"]) assert.equal(readingRows({ rows: [] }, { bank, kind: "single", value: 1 })[0].label, "Policy rate");
});
