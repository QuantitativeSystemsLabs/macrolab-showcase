// Decision 186 (brief research-tools): the rolling window menu and title, the ETF preset's buttons and factor list, and
// the stocks' picker group.
import { test } from "node:test";
import assert from "node:assert/strict";
import { rollOptions, rollValue, customRoll, rollTitle, CUSTOM } from "../../static/js/fund_roll.js";
import { modelButtons, etfUnavailable, etfFactors, usesEtf, ETF_MODEL } from "../../static/js/trend_lab1.js";
import { stockGroupHtml, STOCK_GROUP, STOCK_RULE } from "../../static/js/benchmarks.js";

const RO = { roll_choices: [21, 30, 60, 63, 126, 252], roll_custom: [10, 504], default_window: 63 };

test("the rolling menu selects the window shown, custom when it is not in the menu", () => {
  const a = rollOptions({ ...RO, window: 63 });
  assert.equal(a.custom, false);
  assert.deepEqual(a.options.filter((o) => o.selected).map((o) => o.value), ["63"]);
  assert.match(a.options.find((o) => o.value === "63").label, /default/);
  const b = rollOptions({ ...RO, window: 90 });
  assert.equal(b.custom, true);
  assert.equal(b.options.at(-1).value, CUSTOM);
  assert.equal(b.options.at(-1).selected, true);
});

test("menu values and custom bounds", () => {
  assert.equal(rollValue("126"), 126);
  assert.equal(rollValue(CUSTOM), null);
  assert.equal(customRoll("10"), 10);
  assert.equal(customRoll("504"), 504);
  for (const bad of ["9", "505", "30.5", "x", ""]) assert.equal(customRoll(bad), null);
});

test("the rolling title names its window and factor set", () => {
  const t = rollTitle({ view: "daily", factor_set: "Factor set: ETF factor proxies (Yahoo adjusted closes; last day 4 December 2026)",
    rolling: { label: "beta of S&P 500 (SPY)", window: 126 } });
  assert.equal(t, "Rolling beta of S&P 500 (SPY), 126-day windows · Factor set: ETF factor proxies (Yahoo adjusted closes; last day 4 December 2026)");
});

test("the ETF preset button: disabled with its sentence when not downloaded or not daily", () => {
  const cat = [{ id: "etf_presets", available: true, daily_text: "The ETF factor proxies are daily only: switch to the Daily view" }];
  assert.equal(etfUnavailable(cat, "daily"), "");
  assert.match(etfUnavailable(cat, "monthly"), /daily only/);
  assert.match(etfUnavailable([{ id: "etf_presets", available: false, unavailable: "not downloaded" }], "daily"), /not downloaded/);
  const html = modelButtons(cat, { model: "one" }, "monthly");
  assert.match(html, /data-model="etf" aria-pressed="false" disabled title="The ETF factor proxies are daily only/);
  assert.equal(usesEtf({ model: ETF_MODEL }), true);
  assert.deepEqual(etfFactors({ etfSemis: true }), ["etf_semis"]);
  assert.deepEqual(etfFactors({}), []);
});

test("the stocks' picker group carries the house rule", () => {
  const html = stockGroupHtml([{ slug: "stock-googl", name: "Alphabet Inc. Class A" }, { slug: "stock-brk-b", name: "BRK-B" }]);
  assert.ok(html.includes(`label="${STOCK_GROUP} (${STOCK_RULE})"`));
  assert.ok(html.includes(">GOOGL · Alphabet Inc. Class A<") && html.includes(">BRK-B<"));
});
