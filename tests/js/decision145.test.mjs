// Decision 145, Part D: the long-history labels and maturities (1), the page default model (2), the labelled equation
// (3), Book exposure's holdings and gross exposure (4), Raw | Standardised betas and the quadrant lines (5), and the
// top bar's labelled groups (6).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { PERIOD_LABELS, ZOOMS, historyMaturityButtons, historyGapNote } from "../../static/js/chart_core.js";
import { l32Defaults, sanitizeL32, encodeL32, decodeL32, exposureQuery, stressQuery, bookExposureQuery, PAGE_FS,
  modelLine, L32_KEYS, localRefusal } from "../../static/js/factors_l32_core.js";
import { labelledTex, labelTex, PART_LABELS } from "../../static/js/factors_fit.js";
import { scaledPoints, axisLabel, quadrantLines, RAW_NOTE } from "../../static/js/factors_geometry.js";
import { holdingsRows, accountLine, scopeLine, grossLine } from "../../static/js/factors_read.js";

const ALL = ["equity", "real_yield", "breakeven", "slope", "dollar", "oil", "gold"];

test("145(1): period buttons in words, maturities from the stored history, gaps stated", () => {
  assert.deepEqual(ZOOMS.map((z) => PERIOD_LABELS[z]), ["YTD", "1 year", "5 years", "10 years", "20 years", "All"]);
  assert.deepEqual(historyMaturityButtons(null), [{ tenor: "10", label: "10Y" }]);
  const us = [1, 2, 5, 10, 20, 30].map((years) => ({ years }));
  assert.deepEqual(historyMaturityButtons(us).map((b) => b.label), ["1Y", "2Y", "5Y", "10Y", "20Y", "30Y"]);
  assert.deepEqual(historyMaturityButtons([{ years: 30 }, { years: 10 }, { years: 7 }]).map((b) => b.tenor), ["10", "30"]);
  assert.equal(historyGapNote([], "20Y"), "");
  assert.equal(historyGapNote([{ from: "1986-12-31", to: "1993-10-01" }], "20Y"),
    "Gaps in the 20Y history (more than a month without a value), drawn as breaks and never interpolated: 1986-12-31 to 1993-10-01.");
});

test("145(2): the page default is Equity; an address without fs means Equity; fs= keeps working; fs always sent", () => {
  const d = l32Defaults();
  assert.deepEqual(d.fs, ["equity"]);
  assert.deepEqual([...PAGE_FS], ["equity"]);
  assert.equal(encodeL32(d).get("fs"), null);
  assert.deepEqual(decodeL32("?ex=NQ").fs, ["equity"]);
  assert.deepEqual(decodeL32("?fs=equity,dollar").fs, ["equity", "dollar"]);
  assert.equal(encodeL32({ ...d, fs: ALL }).get("fs"), ALL.join(","));
  for (const q of [exposureQuery("", d), stressQuery("", d), bookExposureQuery("", d)]) {
    assert.equal(new URLSearchParams(q).get("fs"), "equity", q);
  }
  // a factor set saved under the old all-seven default is not carried over; one saved under 145 is
  assert.deepEqual(sanitizeL32({ fs: ALL }).fs, ["equity"]);
  assert.deepEqual(sanitizeL32({ fs: ALL, fsv: 145 }).fs, ALL);
  assert.deepEqual(modelLine(["equity", "dollar"]), { text: "Model: 2 of 7 factors", link: "change" });
  assert.ok(L32_KEYS.includes("gb"));
  const meta = { equity: { name: "Equity", series: "ES" }, oil: { name: "Oil", series: "CL" }, dollar: { name: "Dollar", series: "DXY" } };
  assert.equal(localRefusal("ES", ["equity"], meta),
    "ES: no factors left after leaving out its own factor (Equity); choose at least one other factor; tick another factor to fit ES");
  assert.equal(localRefusal("ES", ["equity", "dollar"], meta), null);    // another factor: fitted on the server
  assert.equal(localRefusal("ES", ["dollar"], meta), null);              // own factor not chosen: regressed like any other
  assert.equal(localRefusal("NQ", ["equity"], meta), null);
});

test("145(3): the stated model names its parts with underbraces; narrow stacks one a line", () => {
  const coefs = [{ symbol: "EQ_t" }, { symbol: "USD_t" }];
  const wide = labelledTex(coefs, "6B");
  assert.ok(wide.startsWith("\\underbrace{r_t}_{\\text{6B's return, \\% (excess)}} = \\underbrace{\\alpha}_{\\text{intercept: the average return no factor explains}}"), wide);
  assert.equal((wide.match(/exposure × factor move/g) || []).length, 2);
  assert.ok(wide.endsWith("+ \\underbrace{\\varepsilon_t}_{\\text{residual: what the factors leave unexplained that day}}"), wide);
  assert.ok(wide.includes("\\underbrace{\\beta_{\\mathrm{EQ}}\\,\\mathrm{EQ}_{t}}"));
  const narrow = labelledTex(coefs, "6B", true);
  assert.ok(narrow.startsWith("\\begin{aligned}") && narrow.endsWith("\\end{aligned}"));
  assert.equal(narrow.split("\\\\[4pt]").length, 4);                    // r = α, two terms, ε: one a line
  assert.ok(narrow.includes("\\substack{"));                             // long labels wrapped
  assert.equal(labelTex("a % b"), "\\text{a \\% b}");
  assert.equal(PART_LABELS.r("ES"), "ES's return, % (excess)");
});

test("145(4): holdings rows, the account line with its source, the scope line and gross exposure", () => {
  const rows = holdingsRows({ rows: [
    { code: "MES", side: "long", contracts: 2, price: "7217.5", price_date: "2026-11-24", notional_usd: 72175 },
    { code: "ZN", side: "short", contracts: 1, price: "106.859375", price_date: "2026-11-24", notional_usd: -106859.38 },
    { code: "DXY", side: "long", notional_usd: 50000 }] });
  assert.deepEqual(rows[0].cells, ["MES", "long", "2 contracts", "7217.5 (2026-11-24)", "$72,175"]);
  assert.deepEqual(rows[1].cells, ["ZN", "short", "1 contract", "106.859375 (2026-11-24)", "−$106,859"]);
  assert.deepEqual(rows[2].cells, ["DXY", "long", "$50,000 (USD)", "—", "$50,000"]);
  assert.equal(accountLine({ usd: 100000, source: "hypothetical" }), "Account value used: $100,000, the hypothetical account.");
  assert.equal(accountLine({ usd: 2.5e6, source: "entered" }), "Account value used: $2,500,000, the account value entered above.");
  assert.ok(accountLine(null).startsWith("No account value"));
  assert.equal(scopeLine({ usd: 1e6 }), "USD figures are the whole book's gain or loss for a +1% (or +1 bp) factor move; the bars are % of the $1,000,000 account per one standard deviation of the factor.");
  assert.equal(grossLine({ rows: [{ family: "Equity", gross_usd: 7217500, multiple: 7.2175 }], total_usd: 7217500, total_multiple: 7.2175 }),
    "Gross exposure (USD notional ÷ account): Equity $7,217,500 (7.22×); total $7,217,500 (7.22×).");
  assert.equal(grossLine(null), "");
});

test("145(5): Raw | Standardised points and axis labels; the quadrant lines keep their separator", () => {
  const pts = [{ key: "ZN", x: -0.23, se_x: 0.007, y: 0.01, se_y: 0.02, x_raw: -0.0619, se_x_raw: 0.0018, y_raw: 0.0172, se_y_raw: 0.021 },
    { key: "DXY", x: 0, y: 0.38, x_raw: 0, y_raw: 1, se_x_raw: 0, se_y_raw: 0, exact: true }];
  assert.strictEqual(scaledPoints(pts, "std"), pts);
  const raw = scaledPoints(pts, "raw");
  assert.deepEqual([raw[0].x, raw[0].y, raw[0].se_x], [-0.0619, 0.0172, 0.0018]);
  assert.deepEqual([raw[1].x, raw[1].y], [0, 1]);                         // exact: 1 on its own axis in Raw
  const axis = { label: "Δ Real yield, % per one standard deviation", raw_label: "Δ Real yield, β (% per bp)" };
  assert.equal(axisLabel(axis, "std"), axis.label);
  assert.equal(axisLabel(axis, "raw"), "Δ Real yield, β (% per bp)");
  assert.ok(RAW_NOTE.startsWith("Raw axes carry different units"));
  const lines = quadrantLines({ x: "falls when Δ Real yield rises", y: "rises with Gold", text: "falls when Δ Real yield rises · rises with Gold" });
  assert.deepEqual(lines, ["falls when Δ Real yield rises ·", "rises with Gold"]);
  assert.equal(lines.join(""), "falls when Δ Real yield rises ·rises with Gold");   // joined, the words never run together
  assert.ok(!lines.join("").includes("risesrises"));
  const d = l32Defaults();
  assert.equal(d.gb, "std");
  assert.equal(encodeL32({ ...d, gb: "raw" }).get("gb"), "raw");
  assert.equal(decodeL32("?gb=raw").gb, "raw");
  assert.equal(decodeL32("?gb=bad").gb, "std");
});

test("145(6): the top bar's groups in order, the regime controls and the factor set moved out", () => {
  const html = readFileSync(fileURLToPath(new URL("../../static/factors.html", import.meta.url)), "utf8");
  // 209(4), (6) supersede the placement: the sample and link groups sit behind "More settings"; the account value for %
  // figures moved into the Book group of the settings.
  const bar = html.slice(html.indexOf('id="fx-controls"'), html.indexOf("</section>", html.indexOf('id="fx-controls"')));
  const groups = [...bar.matchAll(/data-group="([a-z]+)"/g)].map((m) => m[1]);
  assert.deepEqual(groups, ["sample", "link"]);
  assert.ok(html.indexOf('id="fx-more"') < html.indexOf('id="fx-controls"'));
  const pos = (id) => bar.indexOf(`id="${id}"`);
  for (const id of ["fx-cl", "fx-excl"]) assert.ok(pos(id) > pos("fx-g-sample") && pos(id) < pos("fx-g-link"), id);
  assert.equal(pos("fx-window"), -1);
  for (const id of ["fx-copy", "fx-reset-all"]) assert.ok(pos(id) > pos("fx-g-link"), id);
  const top = html.slice(html.indexOf('id="fx-modelbar"'), html.indexOf('id="fx-more"'));
  for (const id of ["fx-acct", "fx-acct-reset", "fx-acct-scope", "fx-book-pick", "fx-mb-acct"]) {
    assert.ok(top.indexOf(`id="${id}"`) > top.indexOf('data-group="book"') && top.indexOf(`id="${id}"`) < top.indexOf('data-group="model"'), id);
  }
  for (const id of ["fx-lookback", "fx-rank", "fx-fs-boxes", "fx-fs-rows"]) assert.equal(pos(id), -1, `${id} left the top bar`);
  assert.ok(html.indexOf('id="fx-toc"') < html.indexOf('id="fx-controls"'));          // section links first
  const regime = html.slice(html.indexOf('id="regime"'));
  assert.ok(regime.indexOf('id="fx-lookback"') > 0 && regime.indexOf('id="fx-rank"') > 0);
  // 151(3) (supersedes 145(2)'s placement): the factor set and the instrument sit in the sticky model bar, and every
  // dependent section names the model as plain text.
  const mb = html.slice(html.indexOf('id="fx-modelbar"'), html.indexOf('id="fx-controls"'));
  assert.ok(mb.indexOf('id="fx-fs-boxes"') > 0 && mb.indexOf('id="fx-fs-rows"') > 0);
  for (const sec of ["exposures", "book-exposure", "stress", "geometry"]) {
    const part = html.slice(html.indexOf(`id="${sec}"`));
    assert.ok(/data-model-line><span data-model-text><\/span> \(set in the bar above\)/.test(part.slice(0, 1400)), sec);
  }
});
