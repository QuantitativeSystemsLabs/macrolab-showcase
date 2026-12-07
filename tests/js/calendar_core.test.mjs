// Release calendar (static/js/calendar_core.js): filters, "Today and tomorrow" ordering and the week grouping, on
// synthetic events. Run by pytest through tests/test_parity.py.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  defaultFilters, sanitizeFilters, toStored, passes, dayList, weekGroups, weekOf, DEFAULT_CURRENCIES, TYPES,
} from "../../static/js/calendar_core.js";

const E = (title, currency, impact, date_ny, time_utc, type = "other", country_from_title = "") =>
  ({ title, currency, impact, date_ny, time_utc, type, country_from_title });

const events = [
  E("Low early", "USD", "Low", "2026-11-16", "2026-11-16T12:00:00Z"),
  E("High late", "USD", "High", "2026-11-16", "2026-11-16T19:00:00Z", "inflation"),
  E("Medium mid", "GBP", "Medium", "2026-11-16", "2026-11-16T15:00:00Z", "labour"),
  E("High early", "EUR", "High", "2026-11-16", "2026-11-16T10:00:00Z", "surveys", "DE"),
  E("Holiday", "JPY", "Holiday", "2026-11-16", "2026-11-16T05:00:00Z"),
  E("Loonie", "CAD", "High", "2026-11-16", "2026-11-16T13:30:00Z"),
  E("EA plain", "EUR", "Low", "2026-11-17", "2026-11-17T10:00:00Z"),
  E("French", "EUR", "Medium", "2026-11-17", "2026-11-17T08:00:00Z", "growth", "FR"),
];

test("defaults: USD, EUR, GBP, JPY; every impact, type and EUR country", () => {
  const f = defaultFilters();
  assert.deepEqual(f.currency, DEFAULT_CURRENCIES);
  assert.deepEqual(f.currency, ["USD", "EUR", "GBP", "JPY"]);
  assert.equal(f.impact.length, 4);
  assert.equal(f.type.length, 9);          // decision 96: + "auction"; decision 109(4c): + "unlisted"
  assert.ok(f.type.includes("housing"));
  assert.deepEqual(f.country, ["DE", "FR", "IT", "ES", ""]);
});

test("today: High first, then Medium, Low, Holiday; time order within", () => {
  const got = dayList(events, "2026-11-16", defaultFilters()).map((e) => e.title);
  assert.deepEqual(got, ["High early", "High late", "Medium mid", "Low early", "Holiday"]);   // CAD off by default
});

test("filters: currency, impact, type, EUR country", () => {
  const f = defaultFilters();
  f.currency = [...f.currency, "CAD"];
  assert.ok(passes(events[5], f));
  f.impact = ["High"];
  assert.deepEqual(dayList(events, "2026-11-16", f).map((e) => e.title), ["High early", "Loonie", "High late"]);
  const g = defaultFilters();
  g.type = ["inflation"];
  assert.deepEqual(dayList(events, "2026-11-16", g).map((e) => e.title), ["High late"]);
  const h = defaultFilters();
  h.country = ["FR"];
  assert.deepEqual(dayList(events, "2026-11-17", h).map((e) => e.title), ["French"]);
  assert.deepEqual(dayList(events, "2026-11-16", h).map((e) => e.title),
    ["High late", "Medium mid", "Low early", "Holiday"]);                      // non-EUR events unaffected
  h.country = [""];
  assert.deepEqual(dayList(events, "2026-11-17", h).map((e) => e.title), ["EA plain"]);
});

test("week grouping: seven days Sunday to Saturday, time order", () => {
  const groups = weekGroups(events, "2026-11-15", defaultFilters());
  assert.deepEqual(groups.map(([d]) => d),
    ["2026-11-15", "2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-21"]);
  assert.deepEqual(groups[1][1].map((e) => e.title), ["Holiday", "High early", "Low early", "Medium mid", "High late"]);
  assert.deepEqual(groups[2][1].map((e) => e.title), ["French", "EA plain"]);
  assert.equal(groups[0][1].length, 0);
});

test("weekOf: the Sunday starting the week", () => {
  assert.equal(weekOf("2026-11-21"), "2026-11-15");
  assert.equal(weekOf("2026-11-22"), "2026-11-22");
  assert.equal(weekOf("2026-03-09"), "2026-03-08");
});

test("stored filters: known values kept, anything else falls back per group", () => {
  assert.deepEqual(sanitizeFilters(null), defaultFilters());
  assert.deepEqual(sanitizeFilters("junk"), defaultFilters());
  const s = sanitizeFilters({ currency: ["CAD"], impact: ["Extreme"], type: "inflation", country: [""] });
  assert.deepEqual(s.currency, ["CAD"]);
  assert.deepEqual(s.impact, defaultFilters().impact);
  assert.deepEqual(s.type, defaultFilters().type);
  assert.deepEqual(s.country, [""]);
});

test("a type added after the filters were saved starts ticked (housing, decision 60(2))", () => {
  // Saved in C-1 (no known_types): inflation only. Housing did not exist then, so it is added, ticked.
  const old = sanitizeFilters({ currency: ["USD"], impact: ["High"], type: ["inflation"], country: ["DE"] });
  assert.deepEqual(old.type, ["inflation", "housing", "auction", "unlisted"]);   // decision 96: auction; 109(4c): unlisted
  // Saved now with housing unticked: it stays unticked.
  const now = sanitizeFilters(toStored({ ...defaultFilters(), type: ["inflation"] }));
  assert.deepEqual(now.type, ["inflation"]);
  assert.deepEqual(toStored(defaultFilters()).known_types, TYPES);
  const h = defaultFilters();
  h.type = ["housing"];
  assert.ok(passes(E("Starts", "USD", "Medium", "2026-11-18", "2026-11-18T13:30:00Z", "housing"), h));
});
