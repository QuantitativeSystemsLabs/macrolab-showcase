// Decision 192: the factor toggles' pure helpers, the address items and the AQR sentence (192(8)).
import { test } from "node:test";
import assert from "node:assert/strict";
import { toggleList, togglesHtml, nextOff, keepOff, encodeModel, decodeModel, industryId } from "../../static/js/factor_toggles.js";
import { encodeFundHash, decodeFundHash } from "../../static/js/period_core.js";
import { aqrNote, AQR_DAILY } from "../../static/js/trend_lab1.js";

const MODELS = {
  ff3: [{ id: "ff3_mktrf", name: "Mkt-RF", market: true }, { id: "ff3_smb", name: "SMB", market: false },
    { id: "ff3_hml", name: "HML", market: false }],
  etf: [{ id: "spy", name: "Market (SPY)", market: true }, { id: "etf_size", name: "Size", market: false }],
  trend: [{ id: "tsmom", name: "TSMOM", market: false }, { id: "spy", name: "Market (SPY)", market: true }],
};

test("192(1): the toggle list in the model's order, the industry leg added for Fama–French and ETF models only", () => {
  assert.deepEqual(toggleList(MODELS, "ff3").map((f) => f.id), ["ff3_mktrf", "ff3_smb", "ff3_hml"]);
  assert.deepEqual(toggleList(MODELS, "ff3", "XLK").map((f) => f.id), ["ff3_mktrf", "ff3_smb", "ff3_hml", "ind_xlk"]);
  assert.equal(toggleList(MODELS, "ff3", "XLK").at(-1).name, "XLK − SPY");
  assert.deepEqual(toggleList(MODELS, "trend", "XLK").map((f) => f.id), ["tsmom", "spy"]);
  assert.deepEqual(toggleList(MODELS, "one"), []);
  assert.deepEqual(toggleList(MODELS, "macro"), []);         // the macro model keeps its own boxes (decision 11)
  assert.equal(industryId("XLC"), "ind_xlc");
});

test("192(1)-(2): boxes ticked unless unticked; the market marked; at least one stays", () => {
  const html = togglesHtml(MODELS, { model: "ff3", off: ["ff3_smb"] });
  assert.match(html, /data-toggle="ff3_mktrf" checked/);
  assert.match(html, /data-toggle="ff3_smb">/);
  assert.match(html, /Mkt-RF <span class="rg-unit">market<\/span>/);
  const ids = ["ff3_mktrf", "ff3_smb", "ff3_hml"];
  assert.deepEqual(nextOff([], "ff3_mktrf", false, ids), ["ff3_mktrf"]);
  assert.deepEqual(nextOff(["ff3_hml", "ff3_mktrf"], "ff3_smb", false, ids), null);
  assert.deepEqual(nextOff(["ff3_hml", "ff3_mktrf"], "ff3_hml", true, ids), ["ff3_mktrf"]);
  assert.deepEqual(keepOff(["ff3_smb", "spy"], MODELS, "ff3"), ["ff3_smb"]);
  assert.deepEqual(keepOff(["ff3_smb"], MODELS, "etf"), []);
});

test("192(7): the model and its subset in the address, read back; unknown items ignored", () => {
  const p = encodeModel(new URLSearchParams(), { model: "ff5mom", off: ["ff5_mktrf", "ff5_smb"] });
  assert.equal(p.toString().replace(/%2C/g, ","), "model=ff5mom&off=ff5_mktrf,ff5_smb");
  assert.deepEqual(decodeModel(p), { model: "ff5mom", off: ["ff5_mktrf", "ff5_smb"] });
  assert.equal(encodeModel(new URLSearchParams(), { model: "one", off: [] }).toString(), "");
  const mac = encodeModel(new URLSearchParams(), { model: "macro", factors: ["spy", "uup"] }, ["spy", "dfii10"]);
  assert.deepEqual(decodeModel(mac), { model: "macro", factors: ["spy", "uup"] });
  assert.equal(encodeModel(new URLSearchParams(), { model: "macro", factors: ["spy"] }, ["spy"]).toString(), "model=macro");
  assert.deepEqual(decodeModel(new URLSearchParams("off=<x>,ff3_smb")), { off: ["ff3_smb"] });
  const h = encodeFundHash({ slug: "aqmix", view: "monthly", window: "full", reg: { model: "ff3", off: ["ff3_mktrf"] } });
  assert.equal(h, "#fund=aqmix&view=monthly&window=full&model=ff3&off=ff3_mktrf");
  assert.deepEqual(decodeFundHash(h).reg, { model: "ff3", off: ["ff3_mktrf"] });
  assert.equal(decodeFundHash("#fund=aqmix&view=monthly").reg, undefined);   // an old link: no model items
});

test("192(8): AQR's monthly-only sentence only under the AQR model", () => {
  const catalog = [{ id: "aqr_tsmom", available: true, daily_text: AQR_DAILY }];
  for (const model of ["one", "macro", "ff3", "etf", "trend"]) assert.equal(aqrNote(catalog, { model }, "daily"), "");
  assert.equal(aqrNote(catalog, { model: "trend_aqr" }, "daily"), AQR_DAILY);
  assert.equal(aqrNote(catalog, { model: "trend_aqr" }, "monthly"), "");
  const missing = [{ id: "aqr_tsmom", available: false, unavailable: "AQR TSMOM not imported" }];
  assert.equal(aqrNote(missing, { model: "one" }, "daily"), "AQR TSMOM not imported");
});
