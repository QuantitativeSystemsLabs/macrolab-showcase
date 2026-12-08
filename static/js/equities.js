// Decision 191 (brief equity-lab): Lab 6, the Equity Lab. The library (search, sort, tags, two ways in) and a stock's
// analysis, which is the Fund Lab's regression section on the stock: the same renderers (regression.js), the same
// engine (/api/equities/<t>/analysis calls regression.run), plus the single-name extras the server computes (the variance
// split, the largest stock-specific days, the adjusted beta, the liquidity line). The page computes nothing itself.

import { renderControls, renderResults, renderScatter, renderAddedVariable, renderRolling, howParts } from "./regression.js";
import { rollValue, customRoll } from "./fund_roll.js";
import { formulaBlock, startTypesetting } from "./math.js";
import { renderTex } from "./popup.js";
import { escapeHtml } from "./format.js";
import { createPicker } from "./picker.js";                                                    // decision 210(1)
import {
  filterRows, sortRows, allTags, tableHtml, stockModels, splitRows, largestRows, dollars, tickerFromHash, esc,
} from "./equities_core.js";
import { toggleList, nextOff, keepOff, encodeModel, decodeModel } from "./factor_toggles.js";   // decision 192

const $ = (id) => document.getElementById(id);
let library = { rows: [], industries: [] };
let ui = { search: "", tag: "", sortKey: "ticker", dir: 1, selected: new Set() };
let catalog = [];
let current = null;                         // the open stock's ticker
let models = null;                          // decision 192: each multi-factor model's toggles, from the server
let reg = { model: "one", factors: [], off: [], dimson: false, dimsonAuto: true, av: null, roll: null, etfSemis: false,
  squares: "none", month: null, avSquares: "none", avMonth: null, view: "daily", from: "", to: "", moreOpen: false };
let result = null;
let seq = 0;

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  let body = null;
  try { body = await r.json(); } catch { /* no body */ }
  if (!r.ok) throw new Error((body && body.detail) || r.statusText);
  return body;
}

function postJson(path, body) {
  return api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

function showError(text) {
  const e = $("eq-error");
  e.textContent = text || "";
  e.hidden = !text;
}

function commitLine(c) {
  const el = $("eq-commit");
  el.hidden = !(c && c.changed);
  if (c && c.changed) el.innerHTML = `${escapeHtml(c.line)}: <code>${escapeHtml(c.command)}</code>`;
}

// ---------------------------------------------------------------------------
// The library
// ---------------------------------------------------------------------------

async function loadLibrary() {
  const t0 = performance.now();
  library = await api("/api/equities/library");
  commitLine(library.commit);
  $("eq-industry-value").innerHTML = `<option value="">none</option>` +
    library.industries.map((i) => `<option value="${esc(i.id)}">${esc(i.id)} · ${esc(i.name)}</option>`).join("");
  renderLibrary();
  renderOpenPicker();
  window.__eqRenderMs = performance.now() - t0;
}

// 210(1): "Open a stock": the shared picker over the library (ticker, name, tags and industry searched).
let openPicker = null;
function renderOpenPicker() {
  const items = library.rows.map((r) => ({ key: r.ticker, label: r.ticker, name: r.name || r.ticker,
    type: "stock", sector: (library.industries.find((i) => i.id === r.industry) || {}).name || "" }));
  if (!openPicker) {
    openPicker = createPicker($("eq-open-picker"), { mode: "single", label: "Search the library to open a stock",
      placeholder: "Type a ticker, name or sector", items, importHref: false,
      get: () => (current ? [current] : []), set: (keys) => { if (keys[0]) openStock(keys[0]); } });
  } else openPicker.update(items);
}

function renderLibrary() {
  const tags = allTags(library.rows);
  const tagSel = $("eq-tag");
  tagSel.innerHTML = `<option value="">every tag</option>` + tags.map((t) =>
    `<option value="${esc(t)}"${t === ui.tag ? " selected" : ""}>${esc(t)}</option>`).join("");
  const rows = sortRows(filterRows(library.rows, ui), ui.sortKey, ui.dir);
  $("eq-table").innerHTML = tableHtml(rows, ui);
  $("eq-count").textContent = `${rows.length} of ${library.rows.length} stocks`;
  $("eq-selected").textContent = `${ui.selected.size} selected`;
}

async function bulk(action) {
  const tickers = [...ui.selected];
  if (!tickers.length) { showError("select one stock or more first"); return; }
  const value = action === "industry" ? $("eq-industry-value").value : $("eq-tag-value").value;
  if (action === "delete" && !confirm(`Delete ${tickers.join(", ")} from the library and the store? The raw files are kept.`)) return;
  try {
    const r = await postJson("/api/equities/edit", { tickers, action, value });
    showError("");
    commitLine(r.commit);
    if (action === "delete") ui.selected = new Set();
    await loadLibrary();
    if (current && tickers.includes(current)) runAnalysis();
  } catch (e) { showError(e.message); }
}

// ---------------------------------------------------------------------------
// Two ways in
// ---------------------------------------------------------------------------

async function previewTickers() {
  showError("");
  const box = $("eq-pending");
  try {
    const r = await postJson("/api/equities/tickers", { tickers: $("eq-tickers").value });
    box.innerHTML = r.previews.map((p) => p.ok
      ? `<p class="eq-preview"><label class="check"><input type="checkbox" data-add="${esc(p.ticker)}" ${p.exists ? "" : "checked"}>
        <b>${esc(p.ticker)}</b> · ${esc(p.name)} · ${esc(p.exchange || "exchange not reported")} · ${p.rows} rows, ${esc(p.first)} to ${esc(p.last)}</label>
        ${p.exists ? `<br><span class="note">${esc(p.replace_text)}</span>` : ""}</p>`
      : `<p class="error">${esc(p.reason)}</p>`).join("") +
      (r.previews.some((p) => p.ok) ? `<label class="check"><input type="checkbox" id="eq-replace"> Replace a ticker already in the library</label>
        <button type="button" class="pin-btn" id="eq-add-confirm">Add the ticked stocks</button>` : "");
  } catch (e) { showError(e.message); }
}

async function confirmTickers() {
  const tickers = [...document.querySelectorAll("[data-add]:checked")].map((b) => b.dataset.add);
  try {
    const r = await postJson("/api/equities/tickers/confirm", { tickers, replace: $("eq-replace")?.checked || false });
    $("eq-pending").innerHTML = r.added.map((a) => `<p class="note">Added ${esc(a.ticker)}: ${a.rows} rows, ${esc(a.first)} to ${esc(a.last)}.</p>`).join("") +
      r.refused.map((x) => `<p class="error">${esc(x.reason)}</p>`).join("");
    commitLine(r.commit);
    await loadLibrary();
  } catch (e) { showError(e.message); }
}

let pendingFile = null;

async function uploadFile(file) {
  showError("");
  if (!file) return;
  try {
    const preview = await api(`/api/equities/upload?name=${encodeURIComponent(file.name)}`,
      { method: "POST", headers: { "Content-Type": "text/csv" }, body: file });
    pendingFile = preview;
    $("eq-pending").innerHTML = `<div class="eq-preview">
      <p><b>${esc(preview.file)}</b>: ${preview.rows} rows, ${esc(preview.first)} to ${esc(preview.last)} (${esc(preview.house_rule)}).</p>
      <label class="control"><span class="control-label">Exchange</span><input id="eq-up-exchange" value="${esc(preview.exchange || "")}"></label>
      <label class="control"><span class="control-label">Ticker</span><input id="eq-up-ticker" value="${esc(preview.ticker || "")}"></label>
      <label class="control"><span class="control-label">Name</span><input id="eq-up-name" value="${esc(preview.ticker || "")}"></label>
      <label class="control"><span class="control-label">Basis</span><select id="eq-up-basis">
        <option value="total" selected>total (dividend adjustment on)</option><option value="price">price (dividends excluded)</option></select></label>
      ${preview.exists ? `<p class="note">${esc(preview.replace_text)}</p><label class="check"><input type="checkbox" id="eq-up-replace"> Replace it</label>` : ""}
      <button type="button" class="pin-btn" id="eq-up-confirm">Import</button></div>`;
  } catch (e) { showError(e.message); }
}

async function confirmUpload() {
  if (!pendingFile) return;
  try {
    const r = await postJson("/api/equities/upload/confirm", {
      sha256: pendingFile.sha256, exchange: $("eq-up-exchange").value, ticker: $("eq-up-ticker").value,
      name: $("eq-up-name").value, basis: $("eq-up-basis").value, replace: $("eq-up-replace")?.checked || false,
    });
    pendingFile = null;
    $("eq-pending").innerHTML = `<p class="note">Imported ${esc(r.ticker)}: ${r.rows} rows, ${esc(r.first)} to ${esc(r.last)}. ` +
      `Drive: ${esc(r.drive_copy.copied ? `copied as ${r.drive_copy.name}` : r.drive_copy.reason)}.</p>`;
    commitLine(r.commit);
    await loadLibrary();
  } catch (e) { showError(e.message); }
}

// ---------------------------------------------------------------------------
// A stock's analysis
// ---------------------------------------------------------------------------

/** The stock's industry ETF from the library (null for none). */
function industryOf(ticker) {
  const r = (library.rows || []).find((x) => x.ticker === ticker);
  return r && r.industry ? r.industry : null;
}

/** Decision 192: #eq=<ticker>, then the model and its subset (model, off; fac for the macro set). */
function eqHash() {
  const p = encodeModel(new URLSearchParams(), reg, (catalog || []).filter((f) => f.default).map((f) => f.id));
  const rest = p.toString().replace(/%2C/g, ",");
  return `#eq=${encodeURIComponent(current)}${rest ? `&${rest}` : ""}`;
}

function writeEqHash() {
  if (current && location.hash !== eqHash()) history.replaceState(null, "", eqHash());
}

function openStock(ticker, fromHash = null) {
  current = ticker;
  reg = { ...reg, model: reg.model, av: null, roll: null, dimsonAuto: true, squares: "none", month: null };
  if (fromHash) {                                   // decision 192: a link names the model and its subset
    if (fromHash.model) reg.model = fromHash.model;
    reg.off = fromHash.off || [];
    if (fromHash.factors) reg.factors = fromHash.factors;
  }
  $("mod-reg").hidden = false;
  writeEqHash();
  runAnalysis();
}

function controls() {
  const root = $("mod-reg");
  reg.off = models ? keepOff(reg.off, models, reg.model, industryOf(current)) : [];   // 192: the shown model's only
  renderControls(root, catalog, reg, reg.view, models, industryOf(current));
  $("rg-model").innerHTML = stockModels($("rg-model").innerHTML, reg.moreOpen || ["trend", "trend_aqr"].includes(reg.model));
  $("eq-timing-note").hidden = !["hm", "tm"].includes(reg.model);
  for (const b of document.querySelectorAll("#eq-view [data-view]")) b.setAttribute("aria-pressed", String(b.dataset.view === reg.view));
}

async function runAnalysis() {
  if (!current) return;
  controls();
  writeEqHash();                                      // decision 192: the model and its subset in the address
  const s = ++seq;
  const p = new URLSearchParams({ view: reg.view, window: "full", model: reg.model });
  const list = reg.model === "etf" ? (reg.etfSemis ? ["etf_semis"] : []) : reg.model === "macro" ? reg.factors : [];
  if (list.length) p.set("factors", list.join(","));
  if (!reg.dimsonAuto) p.set("dimson", String(reg.dimson));
  if (reg.roll) p.set("roll", String(reg.roll));
  if (reg.av) p.set("av", reg.av);
  if (reg.off && reg.off.length) p.set("off", reg.off.join(","));   // decision 192: the unticked factors
  if (reg.from) p.set("from", reg.from);
  if (reg.to) p.set("to", reg.to);
  const err = $("rg-error");
  try {
    const res = await api(`/api/equities/${encodeURIComponent(current)}/analysis?${p}`);
    if (s !== seq) return;
    result = res;
    err.hidden = true;
    if (reg.dimsonAuto) { reg.dimson = res.dimson; $("rg-dimson").checked = res.dimson; }
    head(res);
    const root = $("mod-reg");
    renderResults(root, res);
    renderScatter(root, res, reg);
    renderAddedVariable(root, res, reg);
    renderRolling(root, res);
    const how = $("rg-how");
    const parts = howParts(res);
    how.innerHTML = parts.map((x, i) => `<div class="tex" data-how="${i}"></div><p>${escapeHtml(x.text)}</p>`).join("");
    parts.forEach((x, i) => renderTex(how.querySelector(`[data-how="${i}"]`), x.tex));
    $("eq-extras").innerHTML = extrasHtml(res);
  } catch (e) {
    if (s !== seq) return;
    result = null;
    err.textContent = `Analysis not available: ${e.message}`;
    err.hidden = false;
    for (const id of ["rg-summary", "rg-table", "rg-fit", "rg-diag", "rg-timing", "rg-dimson-sums", "rg-warnings", "rg-method", "rg-trend-corr", "eq-extras", "rg-decomp"]) {
      const el = $(id);
      if (el) el.innerHTML = "";
    }
    for (const id of ["rg-scatter-wrap", "rg-av-wrap", "rg-rolling-wrap"]) { const el = $(id); if (el) el.hidden = true; }
  }
}

function head(res) {
  const l = res.library || {};
  const liq = res.liquidity;
  $("eq-head").innerHTML = `<b>${esc(l.ticker || current)}</b> · ${esc(res.name)} · ${esc(l.exchange || "exchange not recorded")} · ` +
    `${esc(l.source === "yahoo" ? "Stock (Yahoo adjusted close)" : l.source === "imported" ? "Stock (imported on the Import data page)" : "Stock (TradingView export)")} · basis ${esc(l.basis || "total")} · ` +
    `industry ETF ${esc(l.industry || "none")}` +
    (liq ? `<br>${esc(liq.text)}: <b>${esc(dollars(liq.median_dollar_volume))}</b> (${esc(liq.first)} to ${esc(liq.last)})` +
      (liq.note ? `; ${esc(liq.note)}` : "") : "<br>No liquidity line: no close and volume stored for this stock.");
}

const SPLIT_FORMULA = {
  tex: String.raw`s_k = \frac{\hat\beta_k\,\operatorname{Cov}(f_k,\hat y)}{\operatorname{Var}(y)},\qquad \sum_k s_k + \frac{\text{SSE}}{\text{SST}} = 1`,
  where: [
    { tex: "s_k", meaning: "factor k's share of the variance of the stock's excess return (its Dimson lag folded in)", unit: "a fraction, shown in %" },
    { tex: String.raw`\hat\beta_k`, meaning: "factor k's estimated loading in the fitted model", unit: "% per % (or per bp)" },
    { tex: "f_k", meaning: "factor k's values on the regression's rows", unit: "the factor's unit" },
    { tex: String.raw`\hat y`, meaning: "the fitted excess return", unit: "decimal per period" },
    { tex: "y", meaning: "the stock's excess return", unit: "decimal per period" },
    { tex: String.raw`\operatorname{Cov}`, meaning: "the sample covariance over the regression's rows", unit: "the product of the two units" },
    { tex: String.raw`\operatorname{Var}`, meaning: "the sample variance over the same rows", unit: "decimal squared" },
    { tex: "k", meaning: "the index of a factor in the model", unit: "a count" },
    { tex: String.raw`\text{SSE}`, meaning: "the sum of squared residuals", unit: "decimal squared" },
    { tex: String.raw`\text{SST}`, meaning: "the total sum of squares about the mean", unit: "decimal squared" },
  ],
};
const VOL_FORMULA = {
  tex: String.raw`\sigma_{\varepsilon} = s_e\sqrt{P},\qquad s_e = \sqrt{\frac{\text{SSE}}{n-k-1}}`,
  where: [
    { tex: String.raw`\sigma_{\varepsilon}`, meaning: "the annualised stock-specific volatility", unit: "a fraction a year, shown in %" },
    { tex: "s_e", meaning: "the residual standard error of the fitted model", unit: "decimal per period" },
    { tex: "P", meaning: "periods per year (252 daily, 12 monthly)", unit: "a count" },
    { tex: "n", meaning: "the rows used", unit: "a count" },
    { tex: "k", meaning: "the factor columns", unit: "a count" },
    { tex: String.raw`\text{SSE}`, meaning: "the sum of squared residuals", unit: "decimal squared" },
  ],
};
const ADJ_FORMULA = {
  tex: String.raw`\hat\beta_{\text{adj}} = 0.67\,\hat\beta + 0.33`,
  where: [
    { tex: String.raw`\hat\beta_{\text{adj}}`, meaning: "the adjusted market beta", unit: "% per %" },
    { tex: String.raw`\hat\beta`, meaning: "the one-factor market beta (the summed b0 + b1 when the Dimson lag is on)", unit: "% per %" },
  ],
};

function extrasHtml(res) {
  const s = res.stock;
  if (!s) return "";
  const adj = s.adjusted_beta;
  return `<h3 class="rg-h3">Where the variance comes from</h3>
    <div class="matrix-scroll"><table class="rg-table small"><thead><tr><th>Part</th><th class="num">Share of the variance</th></tr></thead>
    <tbody>${splitRows(s.split)}</tbody></table></div>
    <p class="caption">${esc(s.split.note)}</p>
    <details class="how"><summary>How the split is built</summary>${formulaBlock(SPLIT_FORMULA)}</details>
    <p>Stock-specific volatility: <b>${(s.specific_vol_annual * 100).toFixed(1)}%</b> a year.</p>
    <details class="how"><summary>How the stock-specific volatility is built</summary>${formulaBlock(VOL_FORMULA)}
      <p class="caption">The rolling line refits the model on each window of ${s.rolling_specific.window} rows (the rolling chart's fits) and uses that window's own residual standard deviation, so a drifting beta is not counted as stock-specific risk.</p></details>
    <p class="caption">Rolling stock-specific volatility (${s.rolling_specific.window} rows): latest
      ${s.rolling_specific.vol.length ? (s.rolling_specific.vol.at(-1) * 100).toFixed(1) + "% a year (" + esc(s.rolling_specific.dates.at(-1)) + ")" : "—"},
      range ${s.rolling_specific.vol.length ? (Math.min(...s.rolling_specific.vol) * 100).toFixed(1) + "% to " + (Math.max(...s.rolling_specific.vol) * 100).toFixed(1) + "%" : "—"}.</p>
    <h3 class="rg-h3">The largest stock-specific days</h3>
    <div class="matrix-scroll"><table class="rg-table small"><thead><tr><th>Date</th><th class="num">Residual</th>
      <th class="num">In residual standard deviations</th></tr></thead><tbody>${largestRows(s.largest_days)}</tbody></table></div>
    <p class="caption">The 10 largest absolute residuals of this fit; no earnings calendar is joined, the dates are as they are.</p>
    ${adj ? `<h3 class="rg-h3">Adjusted beta</h3><p>Market beta ${adj.beta.toFixed(3)} (${esc(adj.basis)}); adjusted <b>${adj.adjusted.toFixed(3)}</b>,
      ${esc(adj.label)}. Applied to the one-factor market beta only, never to a multi-factor loading.</p>
      <details class="how"><summary>How the adjusted beta is built</summary>${formulaBlock(ADJ_FORMULA)}</details>` : ""}`;
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------

async function init() {
  startTypesetting(document.body);
  try { catalog = await api("/api/returns/factors"); } catch { catalog = []; }
  try { models = (await api("/api/returns/model-factors")).models; } catch { models = null; }   // decision 192
  reg.factors = catalog.filter((f) => f.default).map((f) => f.id);
  await loadLibrary();
  $("eq-search").addEventListener("input", (e) => { ui.search = e.target.value; renderLibrary(); });
  $("eq-tag").addEventListener("change", (e) => { ui.tag = e.target.value; renderLibrary(); });
  $("eq-table").addEventListener("click", (e) => {
    const s = e.target.closest("[data-sort]");
    if (s) { ui.dir = ui.sortKey === s.dataset.sort ? -ui.dir : 1; ui.sortKey = s.dataset.sort; renderLibrary(); return; }
    const o = e.target.closest("[data-open]");
    if (o) { e.preventDefault(); openStock(o.dataset.open); }
  });
  $("eq-table").addEventListener("change", (e) => {
    const t = e.target.dataset.select;
    if (!t) return;
    if (e.target.checked) ui.selected.add(t); else ui.selected.delete(t);
    $("eq-selected").textContent = `${ui.selected.size} selected`;
  });
  $("eq-bulk").addEventListener("click", (e) => { const b = e.target.closest("[data-bulk]"); if (b) bulk(b.dataset.bulk); });
  $("eq-preview").addEventListener("click", previewTickers);
  $("eq-tickers").addEventListener("keydown", (e) => { if (e.key === "Enter") previewTickers(); });
  $("eq-pending").addEventListener("click", (e) => {
    if (e.target.id === "eq-add-confirm") confirmTickers();
    if (e.target.id === "eq-up-confirm") confirmUpload();
  });
  $("eq-import").addEventListener("click", () => $("eq-file").click());
  $("eq-file").addEventListener("change", (e) => { uploadFile(e.target.files[0]); e.target.value = ""; });
  const drop = $("eq-drop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); uploadFile(e.dataTransfer.files[0]); });

  $("eq-view").addEventListener("click", (e) => {
    const b = e.target.closest("[data-view]");
    if (!b || b.dataset.view === reg.view) return;
    reg.view = b.dataset.view; reg.av = null; runAnalysis();
  });
  $("eq-from").addEventListener("change", (e) => { reg.from = e.target.value; runAnalysis(); });
  $("eq-to").addEventListener("change", (e) => { reg.to = e.target.value; runAnalysis(); });
  $("rg-model").addEventListener("toggle", (e) => { if (e.target.matches("details")) reg.moreOpen = e.target.open; }, true);
  $("rg-model").addEventListener("click", (e) => {
    const b = e.target.closest("[data-model]");
    if (!b || b.disabled || b.dataset.model === reg.model) return;
    reg.model = b.dataset.model; reg.av = null; reg.off = []; runAnalysis();   // 192(1): every factor ticked
  });
  $("rg-toggles").addEventListener("change", (e) => {          // decision 192: a factor of the model ticked or not
    const id = e.target.dataset.toggle;
    if (!id || !models) return;
    const next = nextOff(reg.off, id, e.target.checked, toggleList(models, reg.model, industryOf(current)).map((f) => f.id));
    if (next === null) { e.target.checked = true; return; }   // keep at least one
    reg.off = next; reg.av = null; runAnalysis();
  });
  $("rg-dimson").addEventListener("change", (e) => { reg.dimson = e.target.checked; reg.dimsonAuto = false; runAnalysis(); });
  $("rg-etf").addEventListener("change", (e) => { if (e.target.dataset.etf) { reg.etfSemis = e.target.checked; runAnalysis(); } });
  $("rg-roll").addEventListener("change", (e) => {
    const v = rollValue(e.target.value);
    $("rg-roll-custom-wrap").hidden = v !== null;
    if (v === null) { $("rg-roll-custom").focus(); return; }
    reg.roll = v; runAnalysis();
  });
  $("rg-roll-custom").addEventListener("change", (e) => { const v = customRoll(e.target.value); if (v !== null) { reg.roll = v; runAnalysis(); } });
  $("rg-factors").addEventListener("change", (e) => {
    const id = e.target.dataset.factor;
    if (!id) return;
    reg.factors = e.target.checked ? [...reg.factors, id] : reg.factors.filter((f) => f !== id);
    if (!reg.factors.length) { e.target.checked = true; reg.factors = [id]; return; }
    runAnalysis();
  });
  $("rg-squares").addEventListener("click", (e) => {
    const b = e.target.closest("[data-squares]");
    if (!b || !result) return;
    reg.squares = b.dataset.squares; renderScatter($("mod-reg"), result, reg);
  });
  $("rg-month").addEventListener("change", (e) => { reg.month = e.target.value; renderScatter($("mod-reg"), result, reg); });
  $("rg-av").addEventListener("change", (e) => { reg.av = e.target.value; runAnalysis(); });
  $("rg-av-squares").addEventListener("click", (e) => {
    const b = e.target.closest("[data-squares]");
    if (!b || !result) return;
    reg.avSquares = b.dataset.squares; renderAddedVariable($("mod-reg"), result, reg);
  });
  $("rg-av-month").addEventListener("change", (e) => { reg.avMonth = e.target.value; renderAddedVariable($("mod-reg"), result, reg); });
  const hashReg = (h) => decodeModel(new URLSearchParams((h || "").replace(/^#/, "")));
  window.addEventListener("hashchange", () => {
    const t = tickerFromHash(location.hash);
    if (t && location.hash !== eqHash()) openStock(t, hashReg(location.hash));
  });
  const t = tickerFromHash(location.hash);
  if (t) openStock(t, hashReg(location.hash));
}

if (typeof document !== "undefined") init();
