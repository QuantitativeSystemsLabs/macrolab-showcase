// Decision 197: the import page's pure helpers.
import { test } from "node:test";
import assert from "node:assert/strict";
import { formFields, suggestId, chartPoints, openLinks, twoStep } from "../../static/js/import_core.js";

const preview = {
  header: ["date", "close", "volume"], numeric_columns: ["close", "volume"],
  settings: { delimiter: ",", date_column: "date", date_format: "ymd", value_column: "close", input: "price", frequency: "daily", currency: "USD" },
  meta: { type: "stock", basis: "total", name: "Acme", id: "acme", close_tz: "America/New_York" },
  delimiters: { ",": "comma", ";": "semicolon" }, date_formats: { ymd: "YYYY-MM-DD", mdy: "MM/DD/YYYY", dmy: "DD/MM/YYYY" },
  types: { stock: "Stock", manager: "Manager or fund" }, bases: { total: "Total", price: "Price only" }, needs: [],
};

test("every guess is a field with the guess selected; returns add the unit", () => {
  const f = formFields(preview);
  const by = Object.fromEntries(f.map((x) => [x.key, x]));
  assert.equal(by.value_column.value, "close");
  assert.deepEqual(by.value_column.options.map((o) => o.value), ["close", "volume"]);
  assert.equal(by.unit, undefined);
  assert.equal(by.id.value, "acme");
  const r = formFields({ ...preview, settings: { ...preview.settings, input: "return", unit: "percent" } });
  assert.equal(r.find((x) => x.key === "unit").value, "percent");
});

test("an ambiguous date format asks for a choice", () => {
  const p = { ...preview, settings: { ...preview.settings, date_format: null }, needs: [{ setting: "date_format", choices: ["mdy", "dmy"] }] };
  const df = formFields(p).find((x) => x.key === "date_format");
  assert.equal(df.attention, true);
  assert.equal(df.options[0].value, "");
});

test("suggestId follows the server's rule", () => {
  assert.equal(suggestId("My Fund (Class A) 2024!"), "my-fund-class-a-2024");
  assert.equal(suggestId(""), "series");
});

test("chart points span the box; fewer than two values give none", () => {
  assert.equal(chartPoints([100], 100, 50), "");
  const pts = chartPoints([100, 110, 105], 100, 50, 0).split(" ");
  assert.equal(pts[0], "0.0,50.0");
  assert.equal(pts[1], "50.0,0.0");
});

test("open links follow where an import is used", () => {
  const l = openLinks({ slug: "im-acme", id: "acme", frequency: "daily", used_in: ["Manager Attribution", "Portfolio Risk", "Equity Lab"] });
  assert.deepEqual(l.map((x) => x.href), ["/fund#fund=im-acme&view=daily", "/factors?ex=im-acme#exposures", "/research/equities#eq=ACME"]);
  assert.deepEqual(openLinks({ slug: "im-w", id: "w", frequency: "weekly", used_in: [] }), []);
});

test("a two-step button acts on the second press only", () => {
  let s = { armedAt: null };
  let t = twoStep(s, 1000);
  assert.equal(t.act, false);
  t = twoStep(t.state, 2000);
  assert.equal(t.act, true);
  assert.equal(twoStep({ armedAt: 0 }, 10000).act, false);       // too late: it arms again
});
